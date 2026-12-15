"""Cron tick entrypoint invoked by Cloudflare Workers `scheduled()` handler."""

import asyncio
import logging

from app.db import Database
from app.worker.claim import claim_pending_run, sweep_stale_runs
from app.worker.runner import execute_claimed_run
from app.worker.scheduler import claim_and_fire_due_schedules

logger = logging.getLogger("flowforge.worker")


async def run_cron_tick(db: Database, *, max_runs: int = 10) -> dict[str, int]:
    """Single bounded tick suitable for a Cloudflare Worker Cron Trigger:
    1. Mark any runs whose heartbeat went stale as interrupted.
    2. Enqueue runs for any active schedules that are due.
    3. Claim and execute up to `max_runs` pending runs concurrently.
    """
    stale = await sweep_stale_runs(db)
    if stale:
        logger.warning("marked %d stale run(s) as interrupted", len(stale))

    fired = await claim_and_fire_due_schedules(db)
    if fired:
        logger.info("fired %d scheduled run(s)", fired)

    claimed_ids = []
    for _ in range(max_runs):
        run_id = await claim_pending_run(db)
        if run_id is None:
            break
        claimed_ids.append(run_id)

    if claimed_ids:
        await asyncio.gather(
            *(execute_claimed_run(db, rid) for rid in claimed_ids),
            return_exceptions=True,
        )

    return {
        "stale_interrupted": len(stale),
        "schedules_fired": fired,
        "runs_executed": len(claimed_ids),
    }
