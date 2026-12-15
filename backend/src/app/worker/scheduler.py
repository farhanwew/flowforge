"""Cron scheduler tick driven by Cloudflare Workers Cron Triggers (`* * * * *`).

Replaces Postgres `SELECT ... FOR UPDATE SKIP LOCKED` with atomic compare-and-swap
on `schedules.last_fired_at`: only one tick can advance `last_fired_at` from its
observed baseline (`changes == 1`), guaranteeing no double-fire per due window.
"""

import logging

from app.db import Database, TenantDB, format_dt, utc_now
from app.models import Schedule, TriggerType, Workflow
from app.triggers.cron import is_due
from app.workflows.enqueue import WorkflowNotTriggerableError, enqueue_run

logger = logging.getLogger("flowforge.worker.scheduler")


async def claim_and_fire_due_schedules(db: Database) -> int:
    """Returns the number of schedules fired during this tick."""
    now = utc_now()
    now_str = format_dt(now)
    raw_rows = await db.fetch_all("SELECT * FROM schedules WHERE active = 1")
    fired = 0

    for r in raw_rows:
        schedule = Schedule.from_row(r)
        baseline = schedule.last_fired_at or schedule.created_at
        if not is_due(schedule.cron_expr, schedule.timezone, baseline, now):
            continue

        # Atomic compare-and-swap on last_fired_at so concurrent ticks cannot
        # double-fire the same due window.
        if schedule.last_fired_at is None:
            changed = await db.execute(
                """
                UPDATE schedules
                SET last_fired_at = ?
                WHERE id = ? AND active = 1 AND last_fired_at IS NULL
                """,
                (now_str, str(schedule.id)),
            )
        else:
            changed = await db.execute(
                """
                UPDATE schedules
                SET last_fired_at = ?
                WHERE id = ? AND active = 1 AND last_fired_at = ?
                """,
                (now_str, str(schedule.id), format_dt(schedule.last_fired_at)),
            )
        if changed != 1:
            continue

        wf_row = await db.fetch_one(
            "SELECT * FROM workflows WHERE id = ? AND tenant_id = ?",
            (str(schedule.workflow_id), str(schedule.tenant_id)),
        )
        if wf_row is None:
            continue
        workflow = Workflow.from_row(wf_row)
        tenant_db = TenantDB(db=db, tenant_id=schedule.tenant_id)
        try:
            await enqueue_run(tenant_db, workflow, TriggerType.SCHEDULE)
            fired += 1
        except WorkflowNotTriggerableError:
            logger.warning(
                "schedule %s is due but workflow %s is not triggerable",
                schedule.id,
                schedule.workflow_id,
            )

    return fired
