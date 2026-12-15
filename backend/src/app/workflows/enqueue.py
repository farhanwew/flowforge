"""Single run-creation path every trigger (manual, cron, webhook) calls."""

import uuid

from app.db import TenantDB, dump_json, format_dt, utc_now
from app.models import Run, RunStatus, TriggerType, Workflow


class WorkflowNotTriggerableError(Exception):
    """Raised for a soft-deleted or inactive workflow."""


async def enqueue_run(
    db: TenantDB,
    workflow: Workflow,
    trigger_type: TriggerType,
    trigger_payload: dict | None = None,
) -> Run:
    if workflow.deleted_at is not None or not workflow.is_active:
        raise WorkflowNotTriggerableError(f"workflow {workflow.id} is not triggerable")
    if workflow.current_version_id is None:
        raise WorkflowNotTriggerableError(f"workflow {workflow.id} has no version to run")

    run_id = uuid.uuid4()
    now = utc_now()
    await db.execute(
        """
        INSERT INTO runs (
            id, tenant_id, workflow_id, workflow_version_id, status,
            trigger_type, trigger_payload, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(run_id),
            str(workflow.tenant_id),
            str(workflow.id),
            str(workflow.current_version_id),
            RunStatus.PENDING.value,
            trigger_type.value,
            dump_json(trigger_payload),
            format_dt(now),
        ),
    )
    return Run(
        id=run_id,
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        workflow_version_id=workflow.current_version_id,
        status=RunStatus.PENDING,
        trigger_type=trigger_type,
        trigger_payload=trigger_payload,
        started_at=None,
        finished_at=None,
        error=None,
        locked_at=None,
        heartbeat_at=None,
        created_at=now,
    )
