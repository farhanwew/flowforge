"""End-to-end trigger tests against the real FastAPI app + real Postgres.
Covers the three edge cases pinned in Prompts/05-triggers.md: double-fire
(scheduler claims exactly once under concurrency), webhook replay/forgery
rejection, and (via test_triggers_cron.py) cron tz/DST correctness."""

import asyncio
import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.main import app
from app.models import Role, Run, Schedule, TriggerType, User, Workflow
from app.models.tenant import Tenant
from app.worker.scheduler import claim_and_fire_due_schedules

PASSWORD = "correct horse battery staple"
VALID_DAG = {
    "name": "test-dag",
    "steps": [{"id": "a", "type": "delay", "config": {"duration_ms": 1}}],
}


@pytest_asyncio.fixture
async def tenant_with_editor_and_viewer(admin_session: AsyncSession):
    tenant = Tenant(name="Tenant A", slug=f"tenant-a-{uuid.uuid4().hex[:8]}")
    admin_session.add(tenant)
    await admin_session.flush()

    password_hash = hash_password(PASSWORD)
    editor = User(
        tenant_id=tenant.id, email="editor@a.test", password_hash=password_hash, role=Role.EDITOR
    )
    viewer = User(
        tenant_id=tenant.id, email="viewer@a.test", password_hash=password_hash, role=Role.VIEWER
    )
    admin_session.add_all([editor, viewer])
    await admin_session.commit()
    return {"tenant": tenant, "editor": editor, "viewer": viewer}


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


async def _create_workflow(client: httpx.AsyncClient, headers: dict[str, str]) -> dict:
    resp = await client.post(
        "/api/workflows", headers=headers, json={"name": "wf", "dag_definition": VALID_DAG}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_manual_trigger_enqueues_run(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        resp = await client.post(f"/api/workflows/{workflow['id']}/runs", headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["trigger_type"] == "manual"
    assert body["status"] == "pending"
    assert body["workflow_id"] == workflow["id"]


async def test_viewer_cannot_trigger_manual_run(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        editor_headers = await _login_headers(
            client, tenant_slug=fx["tenant"].slug, email="editor@a.test"
        )
        workflow = await _create_workflow(client, editor_headers)

        viewer_headers = await _login_headers(
            client, tenant_slug=fx["tenant"].slug, email="viewer@a.test"
        )
        resp = await client.post(f"/api/workflows/{workflow['id']}/runs", headers=viewer_headers)
    assert resp.status_code == 403


async def test_soft_deleted_workflow_not_triggerable(
    tenant_with_editor_and_viewer, admin_session: AsyncSession
) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)

        wf_row = await admin_session.get(Workflow, uuid.UUID(workflow["id"]))
        wf_row.deleted_at = datetime.now(UTC)
        await admin_session.commit()

        resp = await client.post(f"/api/workflows/{workflow['id']}/runs", headers=headers)
    assert resp.status_code == 404


async def test_inactive_workflow_rejected_with_409(
    tenant_with_editor_and_viewer, admin_session: AsyncSession
) -> None:
    """Soft-delete and is_active are two different eligibility checks --
    get_active_workflow_or_404 only checks deleted_at, so an inactive (but
    not deleted) workflow reaches enqueue_run, which rejects it with 409."""
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)

        wf_row = await admin_session.get(Workflow, uuid.UUID(workflow["id"]))
        wf_row.is_active = False
        await admin_session.commit()

        resp = await client.post(f"/api/workflows/{workflow['id']}/runs", headers=headers)
    assert resp.status_code == 409


async def test_schedule_crud_happy_path(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)

        create_resp = await client.post(
            f"/api/workflows/{workflow['id']}/schedules",
            headers=headers,
            json={"cron_expr": "0 12 * * *", "timezone": "America/New_York"},
        )
        assert create_resp.status_code == 201, create_resp.text
        schedule = create_resp.json()
        assert schedule["active"] is True

        list_resp = await client.get(
            f"/api/workflows/{workflow['id']}/schedules", headers=headers
        )
        assert len(list_resp.json()) == 1

        patch_resp = await client.patch(
            f"/api/schedules/{schedule['id']}", headers=headers, json={"active": False}
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["active"] is False

        delete_resp = await client.delete(f"/api/schedules/{schedule['id']}", headers=headers)
        assert delete_resp.status_code == 204

        list_after_delete = await client.get(
            f"/api/workflows/{workflow['id']}/schedules", headers=headers
        )
    assert list_after_delete.json() == []


async def test_next_fire_endpoint_returns_null_with_no_active_schedule(
    tenant_with_editor_and_viewer,
) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        resp = await client.get(
            f"/api/workflows/{workflow['id']}/schedules/next", headers=headers
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {"schedule_id": None, "next_fire_at": None, "in_seconds": None}


async def test_next_fire_endpoint_returns_soonest_active_schedule(
    tenant_with_editor_and_viewer,
) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)

        # Every-minute schedule is always "sooner" than a once-daily one.
        daily = await client.post(
            f"/api/workflows/{workflow['id']}/schedules",
            headers=headers,
            json={"cron_expr": "0 0 * * *"},
        )
        assert daily.status_code == 201, daily.text
        every_minute = await client.post(
            f"/api/workflows/{workflow['id']}/schedules",
            headers=headers,
            json={"cron_expr": "* * * * *"},
        )
        assert every_minute.status_code == 201, every_minute.text

        resp = await client.get(
            f"/api/workflows/{workflow['id']}/schedules/next", headers=headers
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["schedule_id"] == every_minute.json()["id"]
    assert body["next_fire_at"] is not None
    assert body["in_seconds"] is not None


async def test_upcoming_schedules_endpoint_is_tenant_wide_and_sorted(
    tenant_with_editor_and_viewer,
) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow_a = await _create_workflow(client, headers)
        workflow_b = await _create_workflow(client, headers)

        await client.post(
            f"/api/workflows/{workflow_a['id']}/schedules",
            headers=headers,
            json={"cron_expr": "0 0 * * *"},
        )
        await client.post(
            f"/api/workflows/{workflow_b['id']}/schedules",
            headers=headers,
            json={"cron_expr": "* * * * *"},
        )
        # An inactive schedule must never appear in the upcoming list.
        inactive = await client.post(
            f"/api/workflows/{workflow_a['id']}/schedules",
            headers=headers,
            json={"cron_expr": "* * * * *", "active": False},
        )
        assert inactive.status_code == 201, inactive.text

        resp = await client.get("/api/schedules/upcoming", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 2
    # Sorted soonest-first: the every-minute schedule (workflow_b) beats the
    # once-daily one (workflow_a).
    assert body[0]["workflow_id"] == workflow_b["id"]
    assert body[0]["next_fire_at"] < body[1]["next_fire_at"]


async def test_invalid_cron_expression_rejected_with_422(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        resp = await client.post(
            f"/api/workflows/{workflow['id']}/schedules",
            headers=headers,
            json={"cron_expr": "not a cron expression"},
        )
    assert resp.status_code == 422


async def test_cross_tenant_schedule_access_returns_404(admin_session: AsyncSession) -> None:
    tenant_a = Tenant(name="A", slug=f"a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(name="B", slug=f"b-{uuid.uuid4().hex[:8]}")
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

    async with await _client() as client:
        headers_a = await _login_headers(client, tenant_slug=tenant_a.slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers_a)
        create_resp = await client.post(
            f"/api/workflows/{workflow['id']}/schedules",
            headers=headers_a,
            json={"cron_expr": "0 12 * * *"},
        )
        schedule_id = create_resp.json()["id"]

        headers_b = await _login_headers(client, tenant_slug=tenant_b.slug, email="editor@b.test")
        resp = await client.patch(
            f"/api/schedules/{schedule_id}", headers=headers_b, json={"active": False}
        )
    assert resp.status_code == 404

    # The 404 above proves tenant B's PATCH correctly never reaches the row,
    # so it's left active=True by design -- clean it up via the admin
    # connection so this test doesn't leak a permanently-active schedule
    # into the shared dev DB on every run.
    await admin_session.execute(delete(Schedule).where(Schedule.id == uuid.UUID(schedule_id)))
    await admin_session.commit()


async def test_scheduler_fires_due_schedule_exactly_once_under_concurrency(
    tenant_with_editor_and_viewer, admin_session: AsyncSession
) -> None:
    """Edge case 1: two concurrent scheduler ticks race on the same due
    schedule. FOR UPDATE SKIP LOCKED + the same-transaction last_fired_at
    update must let exactly one of them fire it."""
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)

    # admin_session has no per-test rollback (it commits against the real DB
    # -- see conftest.py's admin_session fixture), so a schedule this test
    # created on a prior run (if a prior run crashed/failed before its own
    # cleanup) would still be active and due, inflating claim_and_fire_due_
    # schedules()'s tenant-wide fired count. Clear those first so the "fires
    # exactly once" assertion below is actually scoped to this run.
    await admin_session.execute(delete(Schedule).where(Schedule.cron_expr == "* * * * *"))
    await admin_session.commit()

    schedule = Schedule(
        tenant_id=fx["tenant"].id,
        workflow_id=uuid.UUID(workflow["id"]),
        cron_expr="* * * * *",  # every minute -- always due against a far-past baseline
        timezone="UTC",
        active=True,
        created_at=datetime(2020, 1, 1, tzinfo=UTC),
    )
    admin_session.add(schedule)
    await admin_session.commit()

    try:
        fired_counts = await asyncio.gather(
            claim_and_fire_due_schedules(), claim_and_fire_due_schedules()
        )
        # claim_and_fire_due_schedules() fires ALL due schedules tenant-wide
        # in one tick, not just this test's -- a schedule left active by
        # some other process (a live dev-server tick, another test) would
        # inflate this sum without it meaning THIS schedule double-fired.
        # The assertions that actually pin "exactly once" for this schedule
        # are the run count and last_fired_at checks below, which are scoped
        # to this workflow/schedule specifically.
        assert sum(fired_counts) >= 1

        runs = (
            await admin_session.execute(
                select(Run).where(
                    Run.workflow_id == uuid.UUID(workflow["id"]),
                    Run.trigger_type == TriggerType.SCHEDULE,
                )
            )
        ).scalars().all()
        assert len(runs) == 1

        await admin_session.refresh(schedule)
        assert schedule.last_fired_at is not None
    finally:
        # Leave the shared DB clean for the next run of this test.
        await admin_session.delete(schedule)
        await admin_session.commit()


async def _rotate_webhook_secret(
    client: httpx.AsyncClient, headers: dict, workflow_id: str
) -> dict:
    resp = await client.post(
        f"/api/workflows/{workflow_id}/webhook-secret/rotate", headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _sign(secret: str, timestamp: str, body: bytes) -> str:
    payload = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


async def test_webhook_valid_signature_triggers_run(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        creds = await _rotate_webhook_secret(client, headers, workflow["id"])

        body = b'{"event": "push"}'
        ts = str(int(datetime.now(UTC).timestamp()))
        sig = _sign(creds["webhook_secret"], ts, body)

        resp = await client.post(
            f"/api/webhooks/{creds['webhook_token']}",
            content=body,
            headers={"X-FlowForge-Signature": sig, "X-FlowForge-Timestamp": ts},
        )
    assert resp.status_code == 201, resp.text
    assert resp.json()["trigger_type"] == "webhook"


async def test_webhook_forged_body_rejected(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        creds = await _rotate_webhook_secret(client, headers, workflow["id"])

        ts = str(int(datetime.now(UTC).timestamp()))
        sig = _sign(creds["webhook_secret"], ts, b'{"amount": 10}')

        resp = await client.post(
            f"/api/webhooks/{creds['webhook_token']}",
            content=b'{"amount": 999999}',
            headers={"X-FlowForge-Signature": sig, "X-FlowForge-Timestamp": ts},
        )
    assert resp.status_code == 401


async def test_webhook_replay_with_fresh_timestamp_rejected(tenant_with_editor_and_viewer) -> None:
    """The core replay defense: a captured (body, sig) pair from 10 minutes
    ago can't be replayed by just slapping a fresh timestamp on the
    request -- the timestamp is inside the signed payload."""
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        creds = await _rotate_webhook_secret(client, headers, workflow["id"])

        body = b'{"event": "push"}'
        original_ts = str(int((datetime.now(UTC) - timedelta(minutes=10)).timestamp()))
        original_sig = _sign(creds["webhook_secret"], original_ts, body)

        fresh_ts = str(int(datetime.now(UTC).timestamp()))
        resp = await client.post(
            f"/api/webhooks/{creds['webhook_token']}",
            content=body,
            headers={"X-FlowForge-Signature": original_sig, "X-FlowForge-Timestamp": fresh_ts},
        )
    assert resp.status_code == 401


async def test_webhook_stale_timestamp_rejected(tenant_with_editor_and_viewer) -> None:
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        creds = await _rotate_webhook_secret(client, headers, workflow["id"])

        body = b'{"event": "push"}'
        old_ts = str(int((datetime.now(UTC) - timedelta(minutes=10)).timestamp()))
        sig = _sign(creds["webhook_secret"], old_ts, body)

        resp = await client.post(
            f"/api/webhooks/{creds['webhook_token']}",
            content=body,
            headers={"X-FlowForge-Signature": sig, "X-FlowForge-Timestamp": old_ts},
        )
    assert resp.status_code == 401


async def test_webhook_unknown_token_rejected(tenant_with_editor_and_viewer) -> None:
    body = b"payload"
    ts = str(int(datetime.now(UTC).timestamp()))
    sig = _sign("any-secret", ts, body)
    async with await _client() as client:
        resp = await client.post(
            f"/api/webhooks/{uuid.uuid4()}",
            content=body,
            headers={"X-FlowForge-Signature": sig, "X-FlowForge-Timestamp": ts},
        )
    assert resp.status_code == 401


async def test_webhook_missing_headers_accepted_as_passthrough(
    tenant_with_editor_and_viewer,
) -> None:
    """No X-Hub-Signature-256 and no X-FlowForge-Signature/-Timestamp at all
    -- deliberately NOT rejected. webhooks_router.py's "universal mode"
    accepts an unsigned call as long as the workflow_token itself (already
    a random UUID, unguessable) is correct, so a webhook caller that can't
    do HMAC signing still works. This is different from a *wrong* header
    (test_webhook_forged_body_rejected et al.), which is always rejected --
    only the total absence of any verification header is passthrough."""
    fx = tenant_with_editor_and_viewer
    async with await _client() as client:
        headers = await _login_headers(client, tenant_slug=fx["tenant"].slug, email="editor@a.test")
        workflow = await _create_workflow(client, headers)
        creds = await _rotate_webhook_secret(client, headers, workflow["id"])

        resp = await client.post(
            f"/api/webhooks/{creds['webhook_token']}", content=b"payload"
        )
    assert resp.status_code == 201, resp.text
    assert resp.json()["trigger_type"] == "webhook"
