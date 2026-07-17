"""Shared lookup helper -- used by the workflow router and the schedules
router (app/triggers/schedules_router.py), which needs to confirm a
workflow exists/is active before managing its schedules."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, Workflow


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
