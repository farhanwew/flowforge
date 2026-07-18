"""End-to-end tests for the new /runs surface (branch 06 -- realtime
dashboard backend). Covers the endpoints the dashboard consumes (detail,
steps, logs, tenant-wide history, health aggregate) and the two edge cases
pinned in Prompts/06-realtime-dashboard.md that apply at the API layer:
cross-tenant access (-> 404, never 403) and the SSE snapshot-then-delta
contract (snapshot arrives on connect; a NOTIFY'd delta arrives after it).

The SSE test drives httpx's streaming client with a bounded read (a fixed
number of events, wrapped in asyncio.wait_for) specifically so a stream that
never reaches a terminal run_status can't hang the test suite -- the #1 way
SSE tests eat an afternoon, per the branch review."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.main import app
from app.models import (
    ExecutionLog,
    Role,
    Run,
    RunStatus,
    RunStep,
    StepStatus,
    StepType,
    TriggerType,
    User,
)
from app.models.execution_log import LogLevel
from app.models.tenant import Tenant
from app.runs.sse import stream_run_events, stream_tenant_activity, tenant_activity_channel

PASSWORD = "correct horse battery staple"
VALID_DAG = {
    "name": "test-dag",
    "steps": [{"id": "a", "type": "delay", "config": {"duration_ms": 1}}],
}


@pytest_asyncio.fixture
async def tenants_and_users(admin_session: AsyncSession):
    tenant_a = Tenant(name="Tenant A", slug=f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(name="Tenant B", slug=f"tenant-b-{uuid.uuid4().hex[:8]}")
    admin_session.add_all([tenant_a, tenant_b])
    await admin_session.flush()

    password_hash = hash_password(PASSWORD)
    editor_a = User(
        tenant_id=tenant_a.id, email="editor@a.test", password_hash=password_hash, role=Role.EDITOR
    )
    editor_b = User(
        tenant_id=tenant_b.id, email="editor@b.test", password_hash=password_hash, role=Role.EDITOR
    )
    admin_session.add_all([editor_a, editor_b])
    await admin_session.commit()
    return {"tenant_a": tenant_a, "tenant_b": tenant_b}


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _login_headers(
    client: httpx.AsyncClient, *, tenant_slug: str, email: str
) -> dict[str, str]:
    resp = await client.post(
        "/api/auth/login",
        json={"tenant_slug": tenant_slug, "email": email, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _create_workflow(client: httpx.AsyncClient, headers: dict) -> dict:
    resp = await client.post(
        "/api/workflows", headers=headers, json={"name": "WF", "dag_definition": VALID_DAG}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _make_run(
    admin_session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workflow_id: uuid.UUID,
    version_id: uuid.UUID,
    status: RunStatus = RunStatus.SUCCEEDED,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> Run:
    run = Run(
        tenant_id=tenant_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        status=status,
        trigger_type=TriggerType.MANUAL,
        started_at=started_at,
        finished_at=finished_at,
    )
    admin_session.add(run)
    await admin_session.flush()
    await admin_session.commit()
    return run


async def test_get_run_detail_includes_dag_definition(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)

        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
        )

        resp = await client.get(f"/api/runs/{run.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == str(run.id)
    assert body["dag_definition"] == VALID_DAG


async def test_run_steps_endpoint_returns_ordered_steps(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
            status=RunStatus.RUNNING,
        )

        step = RunStep(
            tenant_id=fx["tenant_a"].id,
            run_id=run.id,
            step_key="a",
            type=StepType.DELAY,
            status=StepStatus.SUCCEEDED,
        )
        admin_session.add(step)
        await admin_session.commit()

        resp = await client.get(f"/api/runs/{run.id}/steps", headers=headers)
    assert resp.status_code == 200, resp.text
    steps = resp.json()
    assert len(steps) == 1
    assert steps[0]["step_key"] == "a"
    assert steps[0]["status"] == "succeeded"


async def test_run_logs_endpoint_paginates(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
        )

        base_ts = datetime.now(UTC) - timedelta(minutes=5)
        for i in range(3):
            admin_session.add(
                ExecutionLog(
                    ts=base_ts + timedelta(seconds=i),
                    tenant_id=fx["tenant_a"].id,
                    run_id=run.id,
                    step_key="a",
                    level=LogLevel.INFO,
                    message=f"line {i}",
                )
            )
        await admin_session.commit()

        resp = await client.get(
            f"/api/runs/{run.id}/logs", headers=headers, params={"limit": 2}
        )
    assert resp.status_code == 200, resp.text
    page = resp.json()
    assert len(page["items"]) == 2
    assert page["next_cursor"] is not None
    # Newest first.
    assert page["items"][0]["message"] == "line 2"


async def test_tenant_wide_run_list_spans_workflows(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        wf1 = await _create_workflow(client, headers)
        wf2 = await _create_workflow(client, headers)

        run1 = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(wf1["id"]),
            version_id=uuid.UUID(wf1["current_version_id"]),
        )
        run2 = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(wf2["id"]),
            version_id=uuid.UUID(wf2["current_version_id"]),
        )

        resp = await client.get("/api/runs", headers=headers)
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert {str(run1.id), str(run2.id)} <= ids


async def test_health_summary_counts_active_and_24h_outcomes(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)
        wf_id = uuid.UUID(workflow["id"])
        v_id = uuid.UUID(workflow["current_version_id"])
        now = datetime.now(UTC)

        await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.RUNNING, started_at=now,
        )
        await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.SUCCEEDED, started_at=now - timedelta(minutes=10), finished_at=now,
        )
        await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.FAILED, started_at=now - timedelta(minutes=5), finished_at=now,
        )
        # Outside the 24h window -- must not be counted.
        await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.SUCCEEDED,
            started_at=now - timedelta(days=2), finished_at=now - timedelta(days=2),
        )

        resp = await client.get("/api/runs/health/summary", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["active_runs"] == 1
    assert body["succeeded_24h"] == 1
    assert body["failed_24h"] == 1
    assert body["success_rate_24h"] == 0.5
    assert body["avg_duration_seconds_24h"] is not None


async def test_cross_tenant_run_access_returns_404_not_403(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """Edge case: a run id from another tenant is invisible under RLS, so
    detail/steps/logs/events all fall through the normal not-found path --
    404, never 403 (a 403 would leak that the row exists somewhere)."""
    fx = tenants_and_users
    async with await _client() as client:
        headers_a = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers_a)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
        )

        headers_b = await _login_headers(
            client, tenant_slug=fx["tenant_b"].slug, email="editor@b.test"
        )
        detail_resp = await client.get(f"/api/runs/{run.id}", headers=headers_b)
        steps_resp = await client.get(f"/api/runs/{run.id}/steps", headers=headers_b)
        logs_resp = await client.get(f"/api/runs/{run.id}/logs", headers=headers_b)
        events_resp = await client.get(f"/api/runs/{run.id}/events", headers=headers_b)
    assert detail_resp.status_code == 404
    assert steps_resp.status_code == 404
    assert logs_resp.status_code == 404
    assert events_resp.status_code == 404


async def test_delete_run_guards_and_cascades(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """A running/pending run can't be deleted (409 -- the worker may still
    be writing to it); a terminal-status run can, and its steps/logs are
    gone afterward via ondelete="CASCADE" on runs.id, not manual cleanup."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)
        wf_id = uuid.UUID(workflow["id"])
        v_id = uuid.UUID(workflow["current_version_id"])

        running_run = await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.RUNNING,
        )
        in_progress_resp = await client.delete(f"/api/runs/{running_run.id}", headers=headers)
        assert in_progress_resp.status_code == 409

        done_run = await _make_run(
            admin_session, tenant_id=fx["tenant_a"].id, workflow_id=wf_id, version_id=v_id,
            status=RunStatus.SUCCEEDED,
        )
        admin_session.add(
            RunStep(
                tenant_id=fx["tenant_a"].id,
                run_id=done_run.id,
                step_key="a",
                type=StepType.DELAY,
                status=StepStatus.SUCCEEDED,
            )
        )
        admin_session.add(
            ExecutionLog(
                ts=datetime.now(UTC),
                tenant_id=fx["tenant_a"].id,
                run_id=done_run.id,
                step_key="a",
                level=LogLevel.INFO,
                message="line",
            )
        )
        await admin_session.commit()

        delete_resp = await client.delete(f"/api/runs/{done_run.id}", headers=headers)
        assert delete_resp.status_code == 204

        get_resp = await client.get(f"/api/runs/{done_run.id}", headers=headers)
        assert get_resp.status_code == 404

    remaining_steps = await admin_session.scalar(
        text("select count(*) from run_steps where run_id = :rid"), {"rid": done_run.id}
    )
    remaining_logs = await admin_session.scalar(
        text("select count(*) from execution_logs where run_id = :rid"), {"rid": done_run.id}
    )
    assert remaining_steps == 0
    assert remaining_logs == 0


async def test_cross_tenant_delete_run_returns_404(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    async with await _client() as client:
        headers_a = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers_a)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
            status=RunStatus.SUCCEEDED,
        )

        headers_b = await _login_headers(
            client, tenant_slug=fx["tenant_b"].slug, email="editor@b.test"
        )
        resp = await client.delete(f"/api/runs/{run.id}", headers=headers_b)
    assert resp.status_code == 404


async def test_viewer_role_cannot_delete_run(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    fx = tenants_and_users
    viewer = User(
        tenant_id=fx["tenant_a"].id,
        email="viewer@a.test",
        password_hash=hash_password(PASSWORD),
        role=Role.VIEWER,
    )
    admin_session.add(viewer)
    await admin_session.commit()

    async with await _client() as client:
        editor_headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, editor_headers)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
            status=RunStatus.SUCCEEDED,
        )

        viewer_headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="viewer@a.test"
        )
        resp = await client.delete(f"/api/runs/{run.id}", headers=viewer_headers)
    assert resp.status_code == 403


class _FakeRequest:
    """Minimal stand-in for FastAPI's Request -- stream_run_events only
    calls is_disconnected(), never anything else on it."""

    async def is_disconnected(self) -> bool:
        return False


def _parse_sse_event(raw: str) -> dict:
    data_line = next(line for line in raw.splitlines() if line.startswith("data: "))
    return json.loads(data_line[len("data: ") :])


async def test_sse_snapshot_on_connect_then_one_delta(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """The SSE contract: connect -> snapshot event first, then a NOTIFY'd
    delta arrives after it.

    Drives app.runs.sse.stream_run_events() directly rather than through the
    HTTP client: httpx's ASGITransport fully drains the ASGI app to
    completion before returning any response (it isn't a true streaming
    transport -- see ASGIResponseStream in httpx's source), so a request
    against a generator that runs indefinitely (as this one legitimately
    does, waiting for the run to reach a terminal state) hangs forever
    through that path. Calling the generator directly is both what avoids
    the hang and what actually exercises the LISTEN-then-snapshot-then-flush
    logic under test -- the HTTP/auth/tenant-scoping layer around it is
    covered separately by the cross-tenant 404 test above, which never
    reaches the generator at all."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)
        run = await _make_run(
            admin_session,
            tenant_id=fx["tenant_a"].id,
            workflow_id=uuid.UUID(workflow["id"]),
            version_id=uuid.UUID(workflow["current_version_id"]),
            status=RunStatus.RUNNING,
        )

    agen = stream_run_events(_FakeRequest(), fx["tenant_a"].id, run.id)
    try:
        snapshot_raw = await asyncio.wait_for(agen.__anext__(), timeout=5.0)
        snapshot = _parse_sse_event(snapshot_raw)
        assert snapshot["run_status"] == "running"
        assert snapshot["steps"] == []

        await admin_session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {
                "channel": f"run_{run.id.hex}",
                "payload": json.dumps(
                    {"run_id": str(run.id), "step_key": "a", "status": "running"}
                ),
            },
        )
        await admin_session.commit()

        delta_raw = await asyncio.wait_for(agen.__anext__(), timeout=5.0)
        delta = _parse_sse_event(delta_raw)
        assert delta == {"run_id": str(run.id), "step_key": "a", "status": "running"}
    finally:
        await agen.aclose()


async def test_tenant_activity_stream_signals_on_notify(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """The tenant-wide stream is signal-only -- no snapshot step (nothing to
    snapshot), and the notify payload is empty (never parsed as JSON). One
    NOTIFY on the tenant channel produces exactly one `event: activity`."""
    fx = tenants_and_users

    agen = stream_tenant_activity(_FakeRequest(), fx["tenant_a"].id)
    try:
        # Unlike stream_run_events, this generator has no snapshot step to
        # synchronize on before the LISTEN is guaranteed registered -- start
        # __anext__() as a task and give it a moment to reach add_listener()
        # before firing the notify, or it fires into the void (no replay).
        next_task = asyncio.ensure_future(agen.__anext__())
        await asyncio.sleep(0.2)

        await admin_session.execute(
            text("SELECT pg_notify(:channel, '')"),
            {"channel": tenant_activity_channel(fx["tenant_a"].id)},
        )
        await admin_session.commit()

        event_raw = await asyncio.wait_for(next_task, timeout=5.0)
        assert event_raw.startswith("event: activity")
    finally:
        await agen.aclose()


async def test_triggering_a_run_fires_tenant_activity_notify(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """End-to-end through the real trigger path (not a manually-fired
    pg_notify like the test above) -- proves enqueue_run's notify actually
    fires from the REST endpoint a user would hit."""
    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, headers)

        agen = stream_tenant_activity(_FakeRequest(), fx["tenant_a"].id)
        try:
            # Same ordering requirement as test_tenant_activity_stream_
            # signals_on_notify above: start __anext__() as a task and give
            # it a moment to reach add_listener() *before* anything that
            # could pg_notify -- triggering the run concurrently with no
            # head start races the listener's own asyncpg connect against
            # the trigger request's full stack (auth, DB writes, enqueue),
            # and under CI's DB latency the notify can fire before the
            # LISTEN is registered, silently dropping it (fire-and-forget,
            # no replay) and hanging until the timeout. Passed locally by
            # accident, not by design -- flaked in CI.
            next_task = asyncio.ensure_future(agen.__anext__())
            await asyncio.sleep(0.2)

            trigger_resp = await client.post(
                f"/api/workflows/{workflow['id']}/runs", headers=headers
            )
            assert trigger_resp.status_code == 201, trigger_resp.text

            event_raw = await asyncio.wait_for(next_task, timeout=5.0)
            assert event_raw.startswith("event: activity")
        finally:
            await agen.aclose()

    # Nothing claims/finishes this run during the test process (no worker
    # loop running) -- left as 'pending' it would pollute
    # test_worker_integration.py's claim-ordering tests, which share this
    # same dev database across the whole suite run.
    await admin_session.execute(
        text("DELETE FROM runs WHERE id = :run_id"), {"run_id": trigger_resp.json()["id"]}
    )
    await admin_session.commit()


async def test_full_workflow_run_trigger_to_verified_outcome(
    tenants_and_users, admin_session: AsyncSession
) -> None:
    """The literal spec F requirement -- "at least one end-to-end test for a
    full workflow run" -- as a single test spanning every layer: HTTP
    trigger (the same endpoint a real user hits) -> the real worker claim +
    execute_claimed_run (the actual engine, not a fake StepRunner) -> HTTP
    read-back of the final run and per-step outcomes. Complements (does not
    replace) test_execute_claimed_run_completes_and_notifies above, which
    exercises the engine/worker layer in isolation with a DB-seeded run
    rather than through the API, and test_triggering_a_run_fires_
    tenant_activity_notify, which exercises the HTTP trigger path in
    isolation without running the DAG to completion."""
    from app.worker.claim import claim_pending_run
    from app.worker.runner import execute_claimed_run

    two_step_dag = {
        "name": "e2e-full-run",
        "timeout_ms": 10000,
        "steps": [
            {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 1}},
            {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 1}},
        ],
    }

    fx = tenants_and_users
    async with await _client() as client:
        headers = await _login_headers(
            client, tenant_slug=fx["tenant_a"].slug, email="editor@a.test"
        )
        create_resp = await client.post(
            "/api/workflows",
            headers=headers,
            json={"name": "e2e-full-run-wf", "dag_definition": two_step_dag},
        )
        assert create_resp.status_code == 201, create_resp.text
        workflow = create_resp.json()

        # 1. Trigger through the real REST endpoint -- exactly what
        #    LiveRunPage's "Run" button hits.
        trigger_resp = await client.post(
            f"/api/workflows/{workflow['id']}/runs", headers=headers
        )
        assert trigger_resp.status_code == 201, trigger_resp.text
        run_id = uuid.UUID(trigger_resp.json()["id"])
        assert trigger_resp.json()["status"] == "pending"

        # 2. The real worker: claim the pending run, then run the real DAG
        #    engine against it (dependency wait, retry/timeout machinery,
        #    per-step + final persistence, pg_notify) -- not a mocked
        #    StepRunner. Runs synchronously in-process here since there's no
        #    background worker loop in the test process.
        claimed = await claim_pending_run()
        assert claimed == run_id
        await execute_claimed_run(run_id)

        # 3. Verify the outcome through the same HTTP surface the dashboard
        #    reads -- not by inspecting the DB directly -- proving the whole
        #    chain (trigger -> execute -> persist -> serve) actually works
        #    end to end, not just each half in isolation.
        detail_resp = await client.get(f"/api/runs/{run_id}", headers=headers)
        assert detail_resp.status_code == 200, detail_resp.text
        assert detail_resp.json()["status"] == "succeeded"

        steps_resp = await client.get(f"/api/runs/{run_id}/steps", headers=headers)
        assert steps_resp.status_code == 200, steps_resp.text
        steps_by_key = {s["step_key"]: s["status"] for s in steps_resp.json()}
        assert steps_by_key == {"a": "succeeded", "b": "succeeded"}
