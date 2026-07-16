"""Schedule CRUD -- Editor+ manages their own tenant's schedules under
tenant_scoped_session (RLS-scoped, migration 0006). The scheduler's poll
loop that actually fires them runs separately, on the admin connection --
see app/worker/scheduler.py."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.models import Schedule
from app.triggers.schemas import ScheduleCreate, ScheduleOut, SchedulePatch
from app.workflows.lookups import get_active_workflow_or_404

router = APIRouter(tags=["schedules"])


def _schedule_out(s: Schedule) -> ScheduleOut:
    return ScheduleOut(
        id=str(s.id),
        workflow_id=str(s.workflow_id),
        cron_expr=s.cron_expr,
        timezone=s.timezone,
        active=s.active,
        last_fired_at=s.last_fired_at,
        created_at=s.created_at,
    )


async def _get_schedule_or_404(db: AsyncSession, schedule_id: uuid.UUID) -> Schedule:
    schedule = await db.get(Schedule, schedule_id)
    if schedule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="schedule not found")
    return schedule


@router.post(
    "/workflows/{workflow_id}/schedules",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_schedule(
    workflow_id: uuid.UUID,
    body: ScheduleCreate,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> ScheduleOut:
    await get_active_workflow_or_404(db, workflow_id)
    schedule = Schedule(
        tenant_id=principal.tenant_id,
        workflow_id=workflow_id,
        cron_expr=body.cron_expr,
        timezone=body.timezone,
        active=body.active,
    )
    db.add(schedule)
    await db.flush()
    await db.refresh(schedule)
    return _schedule_out(schedule)


@router.get("/workflows/{workflow_id}/schedules", response_model=list[ScheduleOut])
async def list_schedules(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[ScheduleOut]:
    await get_active_workflow_or_404(db, workflow_id)
    rows = (
        (await db.execute(select(Schedule).where(Schedule.workflow_id == workflow_id)))
        .scalars()
        .all()
    )
    return [_schedule_out(s) for s in rows]


@router.patch("/schedules/{schedule_id}", response_model=ScheduleOut)
async def patch_schedule(
    schedule_id: uuid.UUID,
    body: SchedulePatch,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> ScheduleOut:
    schedule = await _get_schedule_or_404(db, schedule_id)
    if body.cron_expr is not None:
        schedule.cron_expr = body.cron_expr
    if body.timezone is not None:
        schedule.timezone = body.timezone
    if body.active is not None:
        schedule.active = body.active
    await db.flush()
    await db.refresh(schedule)
    return _schedule_out(schedule)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    schedule_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    schedule = await _get_schedule_or_404(db, schedule_id)
    await db.delete(schedule)
    await db.flush()
