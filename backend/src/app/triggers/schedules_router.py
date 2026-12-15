"""Schedule CRUD — Editor+ manages their own tenant's schedules."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.db import TenantDB, format_dt, utc_now
from app.models import Schedule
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


async def _get_schedule_or_404(db: TenantDB, schedule_id: uuid.UUID) -> Schedule:
    row = await db.fetch_one(
        "SELECT * FROM schedules WHERE id = ? AND tenant_id = ?",
        (str(schedule_id), db.tenant_id_str),
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="schedule not found")
    return Schedule.from_row(row)


@router.post(
    "/workflows/{workflow_id}/schedules",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_schedule(
    workflow_id: uuid.UUID,
    body: ScheduleCreate,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> ScheduleOut:
    await get_active_workflow_or_404(db, workflow_id)
    schedule_id = uuid.uuid4()
    now = utc_now()
    await db.execute(
        """
        INSERT INTO schedules (id, tenant_id, workflow_id, cron_expr, timezone, active, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(schedule_id),
            db.tenant_id_str,
            str(workflow_id),
            body.cron_expr,
            body.timezone,
            1 if body.active else 0,
            format_dt(now),
        ),
    )
    schedule = Schedule(
        id=schedule_id,
        tenant_id=principal.tenant_id,
        workflow_id=workflow_id,
        cron_expr=body.cron_expr,
        timezone=body.timezone,
        active=body.active,
        last_fired_at=None,
        created_at=now,
    )
    return _schedule_out(schedule)


@router.get("/workflows/{workflow_id}/schedules", response_model=list[ScheduleOut])
async def list_schedules(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> list[ScheduleOut]:
    await get_active_workflow_or_404(db, workflow_id)
    rows = await db.fetch_all(
        "SELECT * FROM schedules WHERE tenant_id = ? AND workflow_id = ?",
        (db.tenant_id_str, str(workflow_id)),
    )
    return [_schedule_out(Schedule.from_row(r)) for r in rows]


@router.get("/workflows/{workflow_id}/schedules/next", response_model=NextFireOut)
async def next_schedule_fire(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> NextFireOut:
    await get_active_workflow_or_404(db, workflow_id)
    raw_rows = await db.fetch_all(
        "SELECT * FROM schedules WHERE tenant_id = ? AND workflow_id = ? AND active = 1",
        (db.tenant_id_str, str(workflow_id)),
    )
    rows = [Schedule.from_row(r) for r in raw_rows]
    if not rows:
        return NextFireOut()
    now = utc_now()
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
    db: TenantDB = Depends(get_tenant_db),
) -> list[UpcomingScheduleOut]:
    raw_rows = await db.fetch_all(
        """
        SELECT s.*, w.name AS _workflow_name
        FROM schedules s
        JOIN workflows w ON s.workflow_id = w.id
        WHERE s.tenant_id = ? AND s.active = 1 AND w.deleted_at IS NULL
        """,
        (db.tenant_id_str,),
    )
    now = utc_now()
    computed = []
    for r in raw_rows:
        schedule = Schedule.from_row(r)
        fire_at = next_fire_time(schedule.cron_expr, schedule.timezone, now)
        computed.append(
            UpcomingScheduleOut(
                schedule_id=str(schedule.id),
                workflow_id=str(schedule.workflow_id),
                workflow_name=r["_workflow_name"],
                cron_expr=schedule.cron_expr,
                timezone=schedule.timezone,
                next_fire_at=fire_at,
                in_seconds=int((fire_at - now).total_seconds()),
                last_fired_at=schedule.last_fired_at,
            )
        )
    computed.sort(key=lambda u: u.next_fire_at)
    return computed[:limit]


@router.patch("/schedules/{schedule_id}", response_model=ScheduleOut)
async def patch_schedule(
    schedule_id: uuid.UUID,
    body: SchedulePatch,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> ScheduleOut:
    schedule = await _get_schedule_or_404(db, schedule_id)
    cron_expr = body.cron_expr if body.cron_expr is not None else schedule.cron_expr
    timezone = body.timezone if body.timezone is not None else schedule.timezone
    active = body.active if body.active is not None else schedule.active
    await db.execute(
        """
        UPDATE schedules
        SET cron_expr = ?, timezone = ?, active = ?
        WHERE id = ? AND tenant_id = ?
        """,
        (cron_expr, timezone, 1 if active else 0, str(schedule_id), db.tenant_id_str),
    )
    updated = await _get_schedule_or_404(db, schedule_id)
    return _schedule_out(updated)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    schedule_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> None:
    await _get_schedule_or_404(db, schedule_id)
    await db.execute(
        "DELETE FROM schedules WHERE id = ? AND tenant_id = ?",
        (str(schedule_id), db.tenant_id_str),
    )
