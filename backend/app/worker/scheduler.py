"""Cron scheduler poll loop -- the worker's claim problem again (4th
instance of this pattern in the codebase, see docs/engine.md and
docs/auth.md): it has no per-request tenant context, so finding due
schedules runs on the ADMIN connection (flowforge_app with no
app.tenant_id set would fail RLS closed and never see any schedule).

No double-fire: `SELECT ... FOR UPDATE SKIP LOCKED` locks active schedules;
`last_fired_at` is updated in the SAME transaction that holds the lock,
before it releases, so a second concurrent scheduler tick either (a) skips
the row entirely (still locked) or (b) sees the already-updated
`last_fired_at` and computes `is_due() == False`. Either way, exactly one
tick fires a given due window.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.db import AdminSessionLocal, tenant_scoped_session
from app.models import Schedule, TriggerType, Workflow
from app.triggers.cron import is_due
from app.workflows.enqueue import WorkflowNotTriggerableError, enqueue_run

logger = logging.getLogger("flowforge.worker.scheduler")


async def claim_and_fire_due_schedules() -> int:
    """Returns the number of schedules fired this tick."""
    now = datetime.now(UTC)
    to_enqueue: list[tuple] = []

    async with AdminSessionLocal() as session:
        async with session.begin():
            result = await session.execute(
                select(Schedule)
                .where(Schedule.active.is_(True))
                .with_for_update(skip_locked=True)
            )
            for schedule in result.scalars().all():
                baseline = schedule.last_fired_at or schedule.created_at
                if not is_due(schedule.cron_expr, schedule.timezone, baseline, now):
                    continue
                schedule.last_fired_at = now
                to_enqueue.append((schedule.id, schedule.tenant_id, schedule.workflow_id))
            # `last_fired_at` updates commit here, before the lock releases.

    fired = 0
    for schedule_id, tenant_id, workflow_id in to_enqueue:
        async with tenant_scoped_session(tenant_id) as session:
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                continue
            try:
                await enqueue_run(session, workflow, TriggerType.SCHEDULE)
                fired += 1
            except WorkflowNotTriggerableError:
                logger.warning(
                    "schedule %s is due but workflow %s is not triggerable",
                    schedule_id,
                    workflow_id,
                )
    return fired
