"""Run claiming — deliberately runs on the ADMIN connection, not the
restricted `flowforge_app` role.

The worker has no per-request tenant context: it must find pending runs
ACROSS all tenants. If this query ran as flowforge_app with no
app.tenant_id set, RLS's fail-closed policy (branch 01) means it would see
zero rows and silently never claim anything. Only once a specific run's
tenant_id is known (after claiming) does execution drop into a
tenant-scoped, RLS-respecting session — see runner.py.

Claiming is a short transaction (FOR UPDATE SKIP LOCKED, flip to running,
commit immediately) — it does NOT stay open for the run's duration, so a
multi-minute workflow doesn't pin a DB connection/transaction the whole
time. A periodic sweep recovers runs whose worker died mid-execution by
checking for a stale heartbeat.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.db import AdminSessionLocal
from app.runs.sse import tenant_activity_channel

HEARTBEAT_STALE_AFTER = timedelta(seconds=60)


async def claim_pending_run() -> uuid.UUID | None:
    async with AdminSessionLocal() as session:
        async with session.begin():
            result = await session.execute(
                text(
                    """
                    SELECT id FROM runs
                    WHERE status = 'pending'
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
            )
            row = result.first()
            if row is None:
                return None
            run_id = row[0]
            update_result = await session.execute(
                text(
                    """
                    UPDATE runs
                    SET status = 'running', started_at = now(),
                        locked_at = now(), heartbeat_at = now()
                    WHERE id = :run_id
                    RETURNING tenant_id
                    """
                ),
                {"run_id": str(run_id)},
            )
            tenant_id = update_result.scalar_one()
            await session.execute(
                text("SELECT pg_notify(:channel, '')"),
                {"channel": tenant_activity_channel(tenant_id)},
            )
            return run_id


async def refresh_heartbeat(run_id: uuid.UUID) -> None:
    async with AdminSessionLocal() as session:
        async with session.begin():
            await session.execute(
                text("UPDATE runs SET heartbeat_at = now() WHERE id = :run_id"),
                {"run_id": str(run_id)},
            )


async def sweep_stale_runs(stale_after: timedelta = HEARTBEAT_STALE_AFTER) -> list[uuid.UUID]:
    """Marks 'running' runs whose heartbeat hasn't updated recently as
    'interrupted' — visible to the dashboard as distinct from a fresh
    'pending' run, and re-claimable (a future scheduling improvement could
    re-enqueue interrupted runs as pending; for the MVP, this branch's scope
    is detecting + marking them, not automatic mid-DAG resume)."""
    cutoff = datetime.now(UTC) - stale_after
    async with AdminSessionLocal() as session:
        async with session.begin():
            result = await session.execute(
                text(
                    """
                    UPDATE runs
                    SET status = 'interrupted'
                    WHERE status = 'running' AND heartbeat_at < :cutoff
                    RETURNING id
                    """
                ),
                {"cutoff": cutoff},
            )
            return [row[0] for row in result.fetchall()]
