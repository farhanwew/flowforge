"""Shared lookup helper -- used by the workflow router and the schedules
router (app/triggers/schedules_router.py), which needs to confirm a
workflow exists/is active before managing its schedules."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Schedule, User, Workflow


async def get_active_workflow_or_404(db: AsyncSession, workflow_id: uuid.UUID) -> Workflow:
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None or workflow.deleted_at is not None:
        # Same 404 whether the row doesn't exist, belongs to another tenant
        # (invisible under RLS), or was soft-deleted -- never distinguish,
        # or a cross-tenant probe could learn which ids exist elsewhere.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="workflow not found")
    return workflow


async def get_user_emails(db: AsyncSession, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Batched user_id -> email lookup for created_by_email fields (see
    Prompts/08-workflow-completeness.md item 9) -- one query for a whole
    list response, not one per row (N+1)."""
    if not user_ids:
        return {}
    rows = await db.execute(select(User.id, User.email).where(User.id.in_(user_ids)))
    return {row.id: row.email for row in rows}


async def get_active_schedule_flags(
    db: AsyncSession, workflow_ids: set[uuid.UUID]
) -> dict[uuid.UUID, bool]:
    """Batched workflow_id -> "has at least one active schedule" lookup, for
    the list page's derived Scheduled/Webhook/Manual-only badge (see
    Prompts/10-trigger-ux.md) -- one query for a whole list response, same
    N+1-avoidance shape as get_user_emails. Absence in the returned dict
    means false, not unknown -- callers should default-missing to False."""
    flags, _ = await get_schedule_status_flags(db, workflow_ids)
    return flags


async def get_schedule_status_flags(
    db: AsyncSession, workflow_ids: set[uuid.UUID]
) -> tuple[dict[uuid.UUID, bool], dict[uuid.UUID, bool]]:
    """Batched (has_active_schedule, has_paused_schedule) lookup in one
    query -- the paused flag exists so the list page's badge can
    distinguish "paused" from "never had a schedule" (both otherwise
    collapse into "Manual only", which reads as if pausing silently erased
    the trigger rather than just suspending it). A workflow is
    has_paused_schedule only if it has schedule rows and NONE are active
    (any-active already wins the "Scheduled" label)."""
    if not workflow_ids:
        return {}, {}
    rows = await db.execute(
        select(Schedule.workflow_id, Schedule.active).where(
            Schedule.workflow_id.in_(workflow_ids)
        )
    )
    any_schedule: set[uuid.UUID] = set()
    any_active: set[uuid.UUID] = set()
    for wid, active in rows:
        any_schedule.add(wid)
        if active:
            any_active.add(wid)
    paused_only = any_schedule - any_active
    active_flags = {wid: wid in any_active for wid in workflow_ids}
    paused_flags = {wid: wid in paused_only for wid in workflow_ids}
    return active_flags, paused_flags
