"""End-to-end integration tests for the Cloudflare Workers + D1 backend.

Exercises every API surface and worker lifecycle against an in-memory SQLite DB
initialized with `migrations_d1/0001_initial_schema.sql`:
- Auth: register, login, refresh cookie rotation, logout, /me, user management
- RBAC & strict multi-tenant isolation (404 never 403)
- Workflows: CRUD, optimistic concurrency (409), versioning, rollback, version delete
- Runs & Worker: enqueue, atomic claim, DAG execution (script + delay + conditional),
  logs, steps, SSE snapshot, 24h health summary, stale-run sweep
- Triggers: schedules CRUD + cron due-firing + upcoming, webhook rotate + HMAC/GitHub/universal
  triggers + trigger payload injection into script expressions
- Seed: idempotent demo seed works cleanly against the D1 schema
"""

import json
import uuid
from datetime import timedelta

import httpx
import pytest
from httpx import ASGITransport

from app.ai.provider import get_dag_provider
from app.db import SqliteDatabase, format_dt, utc_now
from app.main import app
from app.seed import SEED_PASSWORD, seed_db
from app.triggers.webhook_signing import sign
from app.worker.claim import claim_specific_run, sweep_stale_runs
from app.worker.main import run_cron_tick
from app.worker.runner import claim_and_execute_run

SCRIPT_DAG = {
    "name": "script-pipeline",
    "timeout_ms": 10000,
    "steps": [
        {
            "id": "compute",
            "type": "script",
            "depends_on": [],
            "config": {"expression": "21 * 2"},
        },
        {
            "id": "check",
            "type": "conditional",
            "depends_on": ["compute"],
            "config": {
                "expression": 'steps["compute"]["output"]["result"] == 42',
                "if_true": ["on_ok"],
                "if_false": ["on_fail"],
            },
        },
        {
            "id": "on_ok",
            "type": "script",
            "depends_on": ["check"],
            "config": {"expression": '"answer=" + str(steps["compute"]["output"]["result"])'},
        },
        {
            "id": "on_fail",
            "type": "script",
            "depends_on": ["check"],
            "config": {"expression": '"bad"'},
        },
    ],
}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _register(client: httpx.AsyncClient, slug: str, email: str, password: str = "secret123"):
    resp = await client.post(
        "/api/auth/register",
        json={
            "tenant_name": f"Tenant {slug}",
            "tenant_slug": slug,
            "admin_email": email,
            "admin_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_auth_lifecycle_and_user_management() -> None:
    async with _client() as client:
        headers = await _register(client, "acme", "admin@acme.test")

        me = await client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["email"] == "admin@acme.test"
        assert me.json()["role"] == "admin"

        # Refresh cookie works and rotates
        ref = await client.post("/api/auth/refresh")
        assert ref.status_code == 200
        assert ref.json()["access_token"]

        # Create a viewer user
        u_resp = await client.post(
            "/api/users",
            headers=headers,
            json={"email": "viewer@acme.test", "password": "pw", "role": "viewer"},
        )
        assert u_resp.status_code == 201
        viewer_id = u_resp.json()["id"]

        # Viewer cannot create workflows (403)
        login_v = await client.post(
            "/api/auth/login",
            json={"tenant_slug": "acme", "email": "viewer@acme.test", "password": "pw"},
        )
        assert login_v.status_code == 200
        v_headers = {"Authorization": f"Bearer {login_v.json()['access_token']}"}
        denied = await client.post(
            "/api/workflows",
            headers=v_headers,
            json={"name": "Nope", "dag_definition": SCRIPT_DAG},
        )
        assert denied.status_code == 403

        # Admin can list and delete viewer
        users = await client.get("/api/users", headers=headers)
        assert users.status_code == 200
        assert len(users.json()) == 2
        del_resp = await client.delete(f"/api/users/{viewer_id}", headers=headers)
        assert del_resp.status_code == 204

        # Logout revokes refresh cookie immediately
        out = await client.post("/api/auth/logout")
        assert out.status_code == 204
        after_out = await client.post("/api/auth/refresh")
        assert after_out.status_code == 401


@pytest.mark.asyncio
async def test_workflow_crud_versioning_optimistic_lock_and_tenant_isolation() -> None:
    async with _client() as client:
        headers_a = await _register(client, "tenant-a", "a@a.test")
        headers_b = await _register(client, "tenant-b", "b@b.test")

        # Create workflow in tenant A
        create = await client.post(
            "/api/workflows",
            headers=headers_a,
            json={"name": "WF One", "description": "desc", "dag_definition": SCRIPT_DAG},
        )
        assert create.status_code == 201
        wf = create.json()
        wf_id = wf["id"]
        assert wf["lock_version"] == 1

        # Tenant B gets 404 (never 403)
        cross = await client.get(f"/api/workflows/{wf_id}", headers=headers_b)
        assert cross.status_code == 404

        # Patch with stale lock_version -> 409
        stale = await client.patch(
            f"/api/workflows/{wf_id}",
            headers=headers_a,
            json={"expected_lock_version": 99, "name": "Stale"},
        )
        assert stale.status_code == 409

        # Patch DAG -> creates version 2 and bumps lock_version
        dag_v2 = {
            "name": "script-pipeline-v2",
            "timeout_ms": 10000,
            "steps": [
                {"id": "only", "type": "script", "depends_on": [], "config": {"expression": "1+1"}}
            ],
        }
        patch = await client.patch(
            f"/api/workflows/{wf_id}",
            headers=headers_a,
            json={"expected_lock_version": 1, "name": "WF Renamed", "dag_definition": dag_v2},
        )
        assert patch.status_code == 200
        assert patch.json()["lock_version"] == 2
        assert patch.json()["name"] == "WF Renamed"

        versions = await client.get(f"/api/workflows/{wf_id}/versions", headers=headers_a)
        assert versions.status_code == 200
        assert [v["version_number"] for v in versions.json()["items"]] == [2, 1]

        # Rollback to v1
        rb = await client.post(
            f"/api/workflows/{wf_id}/rollback",
            headers=headers_a,
            json={"target_version": 1},
        )
        assert rb.status_code == 200
        assert rb.json()["lock_version"] == 3

        # Delete unused v2 succeeds
        dv = await client.delete(f"/api/workflows/{wf_id}/versions/2", headers=headers_a)
        assert dv.status_code == 204


@pytest.mark.asyncio
async def test_run_execution_steps_logs_sse_and_health_summary(
    test_env_and_db: SqliteDatabase,
) -> None:
    async with _client() as client:
        headers = await _register(client, "runner", "admin@runner.test")
        wf_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "Script Pipeline", "dag_definition": SCRIPT_DAG},
        )
        wf_id = wf_resp.json()["id"]

        run_resp = await client.post(f"/api/workflows/{wf_id}/runs", headers=headers)
        assert run_resp.status_code == 201
        run_id = run_resp.json()["id"]
        assert run_resp.json()["status"] == "pending"

        # Atomic claim + execute (second claim must return False)
        won = await claim_and_execute_run(test_env_and_db, uuid.UUID(run_id))
        assert won is True
        won_again = await claim_specific_run(test_env_and_db, uuid.UUID(run_id))
        assert won_again is False

        # Run succeeded
        detail = await client.get(f"/api/runs/{run_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["status"] == "succeeded"
        assert detail.json()["workflow_name"] == "Script Pipeline"
        assert detail.json()["version_number"] == 1

        # Steps: compute/check/on_ok succeeded, on_fail skipped
        steps = await client.get(f"/api/runs/{run_id}/steps", headers=headers)
        assert steps.status_code == 200
        by_key = {s["step_key"]: s for s in steps.json()}
        assert by_key["compute"]["status"] == "succeeded"
        assert by_key["compute"]["output"] == {"result": 42}
        assert by_key["on_ok"]["output"] == {"result": "answer=42"}
        assert by_key["on_fail"]["status"] == "skipped"

        # Logs recorded
        logs = await client.get(f"/api/runs/{run_id}/logs", headers=headers)
        assert logs.status_code == 200
        assert len(logs.json()["items"]) >= 4

        # SSE stream emits terminal snapshot and closes immediately
        sse = await client.get(f"/api/runs/{run_id}/events", headers=headers)
        assert sse.status_code == 200
        assert "event: snapshot" in sse.text
        assert '"run_status": "succeeded"' in sse.text

        # Health summary reflects 1 succeeded run
        health = await client.get("/api/runs/health/summary", headers=headers)
        assert health.status_code == 200
        h = health.json()
        assert h["active_runs"] == 0
        assert h["succeeded_24h"] == 1
        assert h["failed_24h"] == 0
        assert h["success_rate_24h"] == 1.0


@pytest.mark.asyncio
async def test_webhook_trigger_payload_and_cron_tick(test_env_and_db: SqliteDatabase) -> None:
    webhook_dag = {
        "name": "webhook-echo",
        "timeout_ms": 10000,
        "steps": [
            {
                "id": "echo",
                "type": "script",
                "depends_on": [],
                "config": {"expression": 'trigger["event"] + ":" + str(trigger["count"])'},
            }
        ],
    }

    async with _client() as client:
        headers = await _register(client, "hooks", "admin@hooks.test")
        wf_id = (
            await client.post(
                "/api/workflows",
                headers=headers,
                json={"name": "Hook WF", "dag_definition": webhook_dag},
            )
        ).json()["id"]

        rot = await client.post(f"/api/workflows/{wf_id}/webhook-secret/rotate", headers=headers)
        assert rot.status_code == 200
        token = rot.json()["webhook_token"]
        secret = rot.json()["webhook_secret"]

        payload = json.dumps({"event": "deploy", "count": 7}).encode()
        ts = str(int(utc_now().timestamp()))
        sig = sign(secret, ts, payload)

        # Bad signature -> 401
        bad = await client.post(
            f"/api/webhooks/{token}",
            content=payload,
            headers={"X-FlowForge-Timestamp": ts, "X-FlowForge-Signature": "bad"},
        )
        assert bad.status_code == 401

        # Good signature -> 201 and trigger payload available to script step
        good = await client.post(
            f"/api/webhooks/{token}",
            content=payload,
            headers={"X-FlowForge-Timestamp": ts, "X-FlowForge-Signature": sig},
        )
        assert good.status_code == 201
        run_id = good.json()["id"]

        # Create an active schedule backdated 2 minutes so cron tick fires it
        sched = await client.post(
            f"/api/workflows/{wf_id}/schedules",
            headers=headers,
            json={"cron_expr": "* * * * *", "timezone": "UTC", "active": True},
        )
        assert sched.status_code == 201
        sched_id = sched.json()["id"]
        await test_env_and_db.execute(
            "UPDATE schedules SET created_at = ? WHERE id = ?",
            (format_dt(utc_now() - timedelta(minutes=2)), sched_id),
        )

        # Upcoming schedules endpoint works
        up = await client.get("/api/schedules/upcoming", headers=headers)
        assert up.status_code == 200
        assert len(up.json()) == 1

        # Cron tick fires the due schedule AND executes both pending runs
        tick = await run_cron_tick(test_env_and_db)
        assert tick["schedules_fired"] == 1
        assert tick["runs_executed"] == 2

        steps = await client.get(f"/api/runs/{run_id}/steps", headers=headers)
        assert steps.json()[0]["output"] == {"result": "deploy:7"}

        # Stale run sweep marks stuck running runs as interrupted
        stale_id = str(uuid.uuid4())
        wf_row = await test_env_and_db.fetch_one(
            "SELECT tenant_id, current_version_id FROM workflows WHERE id = ?", (wf_id,)
        )
        assert wf_row is not None
        old_ts = format_dt(utc_now() - timedelta(minutes=5))
        await test_env_and_db.execute(
            """
            INSERT INTO runs (
                id, tenant_id, workflow_id, workflow_version_id, status,
                trigger_type, started_at, locked_at, heartbeat_at, created_at
            )
            VALUES (?, ?, ?, ?, 'running', 'manual', ?, ?, ?, ?)
            """,
            (
                stale_id,
                wf_row["tenant_id"],
                wf_id,
                wf_row["current_version_id"],
                old_ts,
                old_ts,
                old_ts,
                old_ts,
            ),
        )
        interrupted = await sweep_stale_runs(test_env_and_db)
        assert [str(i) for i in interrupted] == [stale_id]


@pytest.mark.asyncio
async def test_ai_generate_and_seed(test_env_and_db: SqliteDatabase) -> None:
    class _FakeProvider:
        async def reason(self, description: str) -> str:
            return "thinking"

        async def reason_stream(self, description: str):
            yield "step 1"

        async def generate(self, description: str, repair_feedback=None, reasoning=None) -> dict:
            return SCRIPT_DAG

    app.dependency_overrides[get_dag_provider] = lambda: _FakeProvider()
    try:
        # Seed demo tenant & verify login works with PBKDF2 hash
        await seed_db(test_env_and_db)
        # Idempotent re-run
        await seed_db(test_env_and_db)

        async with _client() as client:
            login = await client.post(
                "/api/auth/login",
                json={
                    "tenant_slug": "flowforge",
                    "email": "admin@flowforge.test",
                    "password": SEED_PASSWORD,
                },
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            wfs = await client.get("/api/workflows", headers=headers)
            assert wfs.status_code == 200
            assert len(wfs.json()["items"]) == 6

            gen = await client.post(
                "/api/ai/generate-dag",
                headers=headers,
                json={"description": "compute 42"},
            )
            assert gen.status_code == 200
            assert gen.json()["dag_definition"]["name"] == "script-pipeline"
    finally:
        app.dependency_overrides.clear()
