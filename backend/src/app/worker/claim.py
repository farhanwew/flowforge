"""D1 atomic run claiming and stale-run recovery.

Replaces Postgres `SELECT ... FOR UPDATE SKIP LOCKED` with atomic compare-and-swap
`UPDATE runs SET status = 'running', ... WHERE id = ? AND status = 'pending'`
and checking `changes == 1`. Because SQLite/D1 serializes single-statement
writes atomically, at most one caller can claim any given run.
"""

import uuid
from datetime import timedelta

from app.db import Database, format_dt, utc_now

HEARTBEAT_STALE_AFTER = timedelta(seconds=60)


async def claim_specific_run(db: Database, run_id: uuid.UUID) -> bool:
    """Atomically claim a specific pending run (used by immediate ctx.waitUntil
    dispatch right after enqueue_run). Returns True if this caller won the claim."""
    now_str = format_dt(utc_now())
    changed = await db.execute(
        """
        UPDATE runs
        SET status = 'running', started_at = ?, locked_at = ?, heartbeat_at = ?
        WHERE id = ? AND status = 'pending'
        """,
        (now_str, now_str, now_str, str(run_id)),
    )
    return changed == 1


async def claim_pending_run(db: Database) -> uuid.UUID | None:
    """Pick the oldest pending run and atomically claim it."""
    candidates = await db.fetch_all(
        "SELECT id FROM runs WHERE status = 'pending' ORDER BY created_at ASC LIMIT 5"
    )
    for row in candidates:
        run_id = uuid.UUID(row["id"])
        if await claim_specific_run(db, run_id):
            return run_id
    return None


async def refresh_heartbeat(db: Database, run_id: uuid.UUID) -> None:
    await db.execute(
        "UPDATE runs SET heartbeat_at = ? WHERE id = ?",
        (format_dt(utc_now()), str(run_id)),
    )


async def sweep_stale_runs(
    db: Database, stale_after: timedelta = HEARTBEAT_STALE_AFTER
) -> list[uuid.UUID]:
    cutoff = format_dt(utc_now() - stale_after)
    stale_rows = await db.fetch_all(
        "SELECT id FROM runs WHERE status = 'running' AND heartbeat_at < ?",
        (cutoff,),
    )
    if not stale_rows:
        return []
    interrupted: list[uuid.UUID] = []
    for row in stale_rows:
        changed = await db.execute(
            """
            UPDATE runs
            SET status = 'interrupted'
            WHERE id = ? AND status = 'running' AND heartbeat_at < ?
            """,
            (row["id"], cutoff),
        )
        if changed == 1:
            interrupted.append(uuid.UUID(row["id"]))
    return interrupted
