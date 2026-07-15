"""Worker entrypoint: poll for claimable runs, execute them, sweep stale
heartbeats periodically. Single worker for the MVP — see
Prompts/02-dag-engine.md's "stub with comment" for multi-worker fairness.

Each claimed run executes as its own asyncio.Task (not serially) so the
worker can process multiple runs concurrently — bounded by nothing for the
MVP; a semaphore-based cap is the natural next step if this needs to scale.
"""

import asyncio
import logging
import uuid

from app.worker.claim import claim_pending_run, refresh_heartbeat, sweep_stale_runs
from app.worker.runner import execute_claimed_run
from app.worker.scheduler import claim_and_fire_due_schedules

logger = logging.getLogger("flowforge.worker")

POLL_INTERVAL_SECONDS = 1.0
SWEEP_INTERVAL_SECONDS = 30.0
HEARTBEAT_INTERVAL_SECONDS = 15.0
SCHEDULER_INTERVAL_SECONDS = 60.0


async def _run_with_heartbeat(run_id: uuid.UUID) -> None:
    async def heartbeat_loop() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
            await refresh_heartbeat(run_id)

    hb_task = asyncio.create_task(heartbeat_loop())
    try:
        await execute_claimed_run(run_id)
    except Exception:
        logger.exception("run %s failed with an unhandled exception", run_id)
    finally:
        hb_task.cancel()


async def _sweep_loop() -> None:
    while True:
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
        interrupted = await sweep_stale_runs()
        if interrupted:
            logger.warning("swept %d run(s) to interrupted: %s", len(interrupted), interrupted)


async def _poll_loop() -> None:
    while True:
        run_id = await claim_pending_run()
        if run_id is None:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
            continue
        logger.info("claimed run %s", run_id)
        asyncio.create_task(_run_with_heartbeat(run_id))


async def _scheduler_loop() -> None:
    while True:
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)
        fired = await claim_and_fire_due_schedules()
        if fired:
            logger.info("scheduler fired %d run(s)", fired)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("worker starting")
    async with asyncio.TaskGroup() as tg:
        tg.create_task(_poll_loop())
        tg.create_task(_sweep_loop())
        tg.create_task(_scheduler_loop())


if __name__ == "__main__":
    asyncio.run(main())
