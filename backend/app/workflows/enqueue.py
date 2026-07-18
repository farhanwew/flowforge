"""The single run-creation path every trigger (manual, cron, webhook) calls
-- "don't fork the enqueue path" per Prompts/05-triggers.md. Centralizes the
one eligibility rule (soft-deleted / inactive workflows can't be triggered)
so it can't be forgotten at one of three call sites."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Run, RunStatus, TriggerType, Workflow
from app.runs.sse import tenant_activity_channel


class WorkflowNotTriggerableError(Exception):
    """Raised for a soft-deleted or inactive workflow -- RLS doesn't enforce
    this (it only scopes by tenant), so every trigger path must check it."""


async def enqueue_run(
    db: AsyncSession,
    workflow: Workflow,
    trigger_type: TriggerType,
    trigger_payload: dict | None = None,
) -> Run:
    if workflow.deleted_at is not None or not workflow.is_active:
        raise WorkflowNotTriggerableError(f"workflow {workflow.id} is not triggerable")
    if workflow.current_version_id is None:
        raise WorkflowNotTriggerableError(f"workflow {workflow.id} has no version to run")

    run = Run(
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        workflow_version_id=workflow.current_version_id,
        status=RunStatus.PENDING,
        trigger_type=trigger_type,
        trigger_payload=trigger_payload,
    )
    db.add(run)
    await db.flush()
    # Single choke point for every trigger path (manual/webhook/scheduled)
    # -- see Prompts/19-tenant-activity-sse.md. Empty payload: this is a
    # pure "something changed" signal, not a data channel.
    await db.execute(
        text("SELECT pg_notify(:channel, '')"),
        {"channel": tenant_activity_channel(workflow.tenant_id)},
    )
    return run
