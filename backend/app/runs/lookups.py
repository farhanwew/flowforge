"""Shared lookup helper, mirroring app/workflows/lookups.py's
get_active_workflow_or_404 -- same 404-never-403 rule: a run belonging to
another tenant is invisible under RLS, so it falls through the identical
404 path as a genuinely missing run. Never distinguish the two, or a
cross-tenant probe could learn which run ids exist elsewhere."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Run


async def get_visible_run_or_404(db: AsyncSession, run_id: uuid.UUID) -> Run:
    run = await db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return run
