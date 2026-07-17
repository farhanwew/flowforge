"""Integration tests against a real Postgres: the worker/DB shell — claim,
the RLS role distinction, execution + notify, and the heartbeat sweep.
Complements the pure-core and fake-step executor tests (test_engine_*.py).
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Role, RunStatus, TriggerType, User, Workflow, WorkflowVersion
from app.models.run import Run
from app.models.tenant import Tenant
from app.worker.claim import claim_pending_run, sweep_stale_runs
from app.worker.runner import execute_claimed_run

SIMPLE_DAG = {
    "name": "test-dag",
    "timeout_ms": 10000,
    "steps": [
        {"id": "a", "type": "delay", "depends_on": [], "config": {"duration_ms": 10}},
        {"id": "b", "type": "delay", "depends_on": ["a"], "config": {"duration_ms": 10}},
    ],
}


@pytest_asyncio.fixture(autouse=True)
async def _clean_runs_before_each_test(admin_session: AsyncSession):
    """claim_pending_run() grabs the globally oldest pending run — a leftover
    pending run from an earlier test would silently get claimed instead of
    the one this test just created. Truncate before each test in this file
    so the pending queue starts empty."""
    await admin_session.execute(text("TRUNCATE runs CASCADE"))
    await admin_session.commit()
    yield


async def _make_pending_run(admin_session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    """Returns (tenant_id, run_id) for a fresh pending run with a valid
    two-step DAG, created via the admin (RLS-bypassing) connection — the
    correct way to arrange cross-cutting fixture data, same pattern as
    branch 01's conftest."""
    tenant = Tenant(name="Worker Test Co", slug=f"worker-{uuid.uuid4().hex[:8]}")
    admin_session.add(tenant)
    await admin_session.flush()

    user = User(tenant_id=tenant.id, email="w@x.test", password_hash="x", role=Role.ADMIN)
    admin_session.add(user)
    await admin_session.flush()

    workflow = Workflow(tenant_id=tenant.id, name="WF", created_by=user.id)
    admin_session.add(workflow)
    await admin_session.flush()

    version = WorkflowVersion(
        tenant_id=tenant.id,
        workflow_id=workflow.id,
        version_number=1,
        dag_definition=SIMPLE_DAG,
        created_by=user.id,
    )
    admin_session.add(version)
    await admin_session.flush()

    run = Run(
        tenant_id=tenant.id,
        workflow_id=workflow.id,
        workflow_version_id=version.id,
        status=RunStatus.PENDING,
        trigger_type=TriggerType.MANUAL,
    )
    admin_session.add(run)
    await admin_session.commit()

    return tenant.id, run.id


async def test_app_role_sees_zero_pending_runs_with_no_tenant_set(
    app_engine: AsyncEngine, admin_session: AsyncSession
) -> None:
    """The RLS-collision catch from Prompts/02-dag-engine.md: a
    flowforge_app connection with no app.tenant_id set must see NOTHING in
    `runs`, proving the claim query cannot run under that role — it must be
    privileged (admin), which is exactly what claim.py does."""
    await _make_pending_run(admin_session)

    async with app_engine.connect() as conn:
        async with conn.begin():
            rows = (await conn.execute(text("SELECT id FROM runs"))).fetchall()

    assert rows == [], (
        "flowforge_app with no tenant set must see zero runs — if this fails, "
        "either RLS regressed or something is querying runs as the wrong role"
    )


async def test_claim_pending_run_finds_and_locks_it(admin_session: AsyncSession) -> None:
    tenant_id, run_id = await _make_pending_run(admin_session)

    claimed_id = await claim_pending_run()

    assert claimed_id == run_id
    await admin_session.refresh(await admin_session.get(Run, run_id))
    run = await admin_session.get(Run, run_id)
    assert run.status == RunStatus.RUNNING
    assert run.locked_at is not None
    assert run.heartbeat_at is not None


async def test_claim_pending_run_skips_already_locked(admin_session: AsyncSession) -> None:
    await _make_pending_run(admin_session)  # first run, will be claimed
    second_tenant_id, second_run_id = await _make_pending_run(admin_session)

    first = await claim_pending_run()
    second = await claim_pending_run()

    assert {first, second} == {first, second_run_id} or second == second_run_id
    # both claims succeeded and found DIFFERENT runs (SKIP LOCKED correctness)
    assert first != second


async def test_execute_claimed_run_completes_and_notifies(admin_session: AsyncSession) -> None:
    tenant_id, run_id = await _make_pending_run(admin_session)
    claimed = await claim_pending_run()
    assert claimed == run_id

    notifications: list[dict] = []

    async def listener() -> None:
        import asyncpg

        from app.config import settings

        raw_url = settings.admin_database_url.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(raw_url)
        channel = f"run_{run_id.hex}"

        def on_notify(*args):
            notifications.append(json.loads(args[-1]))

        await conn.add_listener(channel, on_notify)
        try:
            await asyncio.sleep(2)  # window to receive notifications
        finally:
            await conn.remove_listener(channel, on_notify)
            await conn.close()

    await asyncio.gather(execute_claimed_run(run_id), listener())

    await admin_session.commit()  # drop stale snapshot before re-reading
    run = await admin_session.get(Run, run_id)
    assert run.status == RunStatus.SUCCEEDED

    step_statuses = (
        (
            await admin_session.execute(
                text(
                    "SELECT step_key, status, started_at FROM run_steps WHERE run_id = :run_id"
                ),
                {"run_id": str(run_id)},
            )
        )
        .mappings()
        .all()
    )
    statuses = {row["step_key"]: row["status"] for row in step_statuses}
    assert statuses == {"a": "succeeded", "b": "succeeded"}
    # Prompts/08-workflow-completeness.md item 3: started_at used to never
    # be set by anything, so per-step duration had no data to compute from.
    assert all(row["started_at"] is not None for row in step_statuses)

    # At least one per-step notification and the final run-status notification
    # arrived — proves pg_notify (not bare NOTIFY, which would have errored
    # on bind params) actually fired. A step also passes through a 'running'
    # delta before its final one, not just invisible-then-done.
    assert any(n.get("step_key") == "a" and n.get("status") == "running" for n in notifications)
    assert any(n.get("step_key") == "a" for n in notifications)
    assert any(n.get("run_status") == "succeeded" for n in notifications)


async def test_execute_claimed_run_writes_execution_logs(admin_session: AsyncSession) -> None:
    """Prompts/08-workflow-completeness.md item 1: execution_logs was never
    actually written by anything despite the table/API/UI existing since
    branch 01/06 -- this pins the fix (one row per step completion)."""
    tenant_id, run_id = await _make_pending_run(admin_session)
    await claim_pending_run()
    await execute_claimed_run(run_id)
    await admin_session.commit()

    rows = (
        (
            await admin_session.execute(
                text(
                    "SELECT step_key, level, message FROM execution_logs "
                    "WHERE run_id = :run_id ORDER BY step_key"
                ),
                {"run_id": str(run_id)},
            )
        )
        .mappings()
        .all()
    )
    by_step = {row["step_key"]: row for row in rows}
    # "" holds the run-level start/finish bookend logs (step_key=None ->
    # written as "") added alongside the per-step rows this test pins.
    assert set(by_step) == {"", "a", "b"}
    assert by_step["a"]["level"] == "info"
    assert "waited" in by_step["a"]["message"]


async def test_sweep_marks_stale_heartbeat_as_interrupted(admin_session: AsyncSession) -> None:
    tenant_id, run_id = await _make_pending_run(admin_session)
    await claim_pending_run()

    # Simulate a worker that died: back-date the heartbeat past the staleness
    # window directly (bypassing the normal refresh_heartbeat path).
    stale_time = datetime.now(UTC) - timedelta(minutes=5)
    await admin_session.execute(
        text("UPDATE runs SET heartbeat_at = :t WHERE id = :run_id"),
        {"t": stale_time, "run_id": str(run_id)},
    )
    await admin_session.commit()

    interrupted = await sweep_stale_runs(stale_after=timedelta(seconds=1))

    assert run_id in interrupted
    run = await admin_session.get(Run, run_id)
    await admin_session.refresh(run)
    assert run.status == RunStatus.INTERRUPTED
