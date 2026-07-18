"""Schedule CRUD -- Editor+ manages their own tenant's schedules under
tenant_scoped_session (RLS-scoped, migration 0006). The scheduler's poll
loop that actually fires them runs separately, on the admin connection --
see app/worker/scheduler.py."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.models import Schedule, Workflow
from app.triggers.cron import next_fire_time
from app.triggers.schemas import (
    NextFireOut,
    ScheduleCreate,
    ScheduleOut,
    SchedulePatch,
    UpcomingScheduleOut,
)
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


@router.get("/workflows/{workflow_id}/schedules/next", response_model=NextFireOut)
async def next_schedule_fire(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> NextFireOut:
    """Soonest upcoming fire across the workflow's active schedules -- a
    workflow can (rarely) have more than one active schedule row (no DB
    uniqueness constraint), so this picks the earliest, not "the" schedule."""
    await get_active_workflow_or_404(db, workflow_id)
    rows = (
        (
            await db.execute(
                select(Schedule).where(
                    Schedule.workflow_id == workflow_id, Schedule.active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return NextFireOut()
    now = datetime.now(UTC)
    soonest = min(rows, key=lambda s: next_fire_time(s.cron_expr, s.timezone, now))
    fire_at = next_fire_time(soonest.cron_expr, soonest.timezone, now)
    return NextFireOut(
        schedule_id=str(soonest.id),
        next_fire_at=fire_at,
        in_seconds=int((fire_at - now).total_seconds()),
    )


@router.get("/schedules/upcoming", response_model=list[UpcomingScheduleOut])
async def upcoming_schedules(
    limit: int = Query(default=10, ge=1, le=50),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[UpcomingScheduleOut]:
    """Tenant-wide, soonest-first -- powers the health panel's "Upcoming
    schedules" section. Computed in Python (not SQL) since croniter's
    next-fire math has no SQL equivalent; the active-schedule count per
    tenant is small enough (dev-scale MVP) that scanning all of them and
    sorting in-memory is fine -- a materialized "next_fire_at" column
    recomputed by the scheduler tick would be the scale-path fix."""
    rows = (
        (
            await db.execute(
                select(Schedule, Workflow.name)
                .join(Workflow, Schedule.workflow_id == Workflow.id)
                .where(Schedule.active.is_(True))
            )
        )
        .all()
    )
    now = datetime.now(UTC)
    computed = [
        UpcomingScheduleOut(
            schedule_id=str(schedule.id),
            workflow_id=str(schedule.workflow_id),
            workflow_name=workflow_name,
            cron_expr=schedule.cron_expr,
            timezone=schedule.timezone,
            next_fire_at=(fire_at := next_fire_time(schedule.cron_expr, schedule.timezone, now)),
            in_seconds=int((fire_at - now).total_seconds()),
            last_fired_at=schedule.last_fired_at,
        )
        for schedule, workflow_name in rows
    ]
    computed.sort(key=lambda u: u.next_fire_at)
    return computed[:limit]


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
