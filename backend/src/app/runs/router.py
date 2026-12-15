"""Top-level /runs surface for the realtime dashboard: run detail, per-step
status, execution logs, tenant-wide run history, SSE live streams, and the
24h health aggregate."""

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.db import TenantDB, format_dt, utc_now
from app.models import ExecutionLog, Run, RunStatus, RunStep, TriggerType, Workflow, WorkflowVersion
from app.runs.lookups import get_visible_run_or_404
from app.runs.schemas import ExecutionLogOut, HealthSummaryOut, RunDetailOut, RunStepOut
from app.runs.serializers import execution_log_out, run_step_out
from app.runs.sse import (
    TooManyStreamsError,
    check_stream_capacity,
    stream_run_events,
    stream_tenant_activity,
)
from app.workflows.cursor import InvalidCursorError, decode_cursor, encode_cursor
from app.workflows.schemas import Page, RunOut
from app.workflows.serializers import run_out

router = APIRouter(tags=["runs"])


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    trigger_type: TriggerType | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> Page[RunOut]:
    clauses = ["r.tenant_id = ?"]
    params: list[object] = [db.tenant_id_str]

    if status_filter is not None:
        clauses.append("r.status = ?")
        params.append(status_filter.value)
    if trigger_type is not None:
        clauses.append("r.trigger_type = ?")
        params.append(trigger_type.value)
    if since is not None:
        clauses.append("r.created_at >= ?")
        params.append(format_dt(since))
    if until is not None:
        clauses.append("r.created_at <= ?")
        params.append(format_dt(until))
    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        cursor_ts = format_dt(cursor_created_at)
        clauses.append("(r.created_at < ? OR (r.created_at = ? AND r.id < ?))")
        params.extend([cursor_ts, cursor_ts, str(cursor_id)])

    sql = f"""
        SELECT r.*, w.name AS _workflow_name, wv.version_number AS _version_number
        FROM runs r
        JOIN workflows w ON r.workflow_id = w.id
        LEFT JOIN workflow_versions wv ON r.workflow_version_id = wv.id
        WHERE {' AND '.join(clauses)}
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT ?
    """
    params.append(limit + 1)

    raw_rows = await db.fetch_all(sql, params)
    has_more = len(raw_rows) > limit
    raw_rows = raw_rows[:limit]
    items = [
        run_out(
            Run.from_row(row),
            row.get("_workflow_name") or "",
            int(row["_version_number"]) if row.get("_version_number") is not None else 0,
        )
        for row in raw_rows
    ]
    if raw_rows and has_more:
        last_run = Run.from_row(raw_rows[-1])
        next_cursor = encode_cursor(last_run.created_at, last_run.id)
    else:
        next_cursor = None
    return Page(items=items, next_cursor=next_cursor)


@router.get("/runs/health/summary", response_model=HealthSummaryOut)
async def health_summary(
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> HealthSummaryOut:
    cutoff_24h = format_dt(utc_now() - timedelta(hours=24))
    row = await db.fetch_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status IN ('pending', 'running') THEN 1 ELSE 0 END), 0)
                AS active_runs,
            COALESCE(SUM(CASE WHEN status = 'succeeded' AND started_at > ? THEN 1 ELSE 0 END), 0)
                AS succeeded_24h,
            COALESCE(SUM(CASE WHEN status = 'failed' AND started_at > ? THEN 1 ELSE 0 END), 0)
                AS failed_24h,
            AVG(
                CASE
                    WHEN status = 'succeeded' AND started_at > ? AND finished_at IS NOT NULL
                    THEN (julianday(finished_at) - julianday(started_at)) * 86400.0
                    ELSE NULL
                END
            ) AS avg_duration_seconds_24h
        FROM runs
        WHERE tenant_id = ?
        """,
        (cutoff_24h, cutoff_24h, cutoff_24h, db.tenant_id_str),
    )

    active_runs = int(row["active_runs"] or 0) if row else 0
    succeeded_24h = int(row["succeeded_24h"] or 0) if row else 0
    failed_24h = int(row["failed_24h"] or 0) if row else 0
    avg_dur = (
        float(row["avg_duration_seconds_24h"])
        if row and row["avg_duration_seconds_24h"] is not None
        else None
    )

    total_24h = succeeded_24h + failed_24h
    success_rate = succeeded_24h / total_24h if total_24h > 0 else None

    return HealthSummaryOut(
        active_runs=active_runs,
        succeeded_24h=succeeded_24h,
        failed_24h=failed_24h,
        success_rate_24h=success_rate,
        avg_duration_seconds_24h=avg_dur,
    )


@router.get("/runs/events")
async def get_tenant_activity_events(
    request: Request,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> StreamingResponse:
    try:
        check_stream_capacity()
    except TooManyStreamsError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="too many concurrent streams"
        ) from exc

    return StreamingResponse(
        stream_tenant_activity(request, db.db, principal.tenant_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/runs/{run_id}", response_model=RunDetailOut)
async def get_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> RunDetailOut:
    run = await get_visible_run_or_404(db, run_id)
    ver_row = await db.fetch_one(
        "SELECT * FROM workflow_versions WHERE id = ? AND tenant_id = ?",
        (str(run.workflow_version_id), db.tenant_id_str),
    )
    wf_row = await db.fetch_one(
        "SELECT * FROM workflows WHERE id = ? AND tenant_id = ?",
        (str(run.workflow_id), db.tenant_id_str),
    )
    version = WorkflowVersion.from_row(ver_row) if ver_row else None
    workflow = Workflow.from_row(wf_row) if wf_row else None
    base = run_out(
        run,
        workflow_name=workflow.name if workflow else "",
        version_number=version.version_number if version else 0,
    )
    dag_definition = version.dag_definition if version else {}
    return RunDetailOut(**base.model_dump(), dag_definition=dag_definition)


@router.get("/runs/{run_id}/steps", response_model=list[RunStepOut])
async def get_run_steps(
    run_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> list[RunStepOut]:
    await get_visible_run_or_404(db, run_id)
    rows = await db.fetch_all(
        "SELECT * FROM run_steps WHERE run_id = ? AND tenant_id = ? ORDER BY step_key",
        (str(run_id), db.tenant_id_str),
    )
    return [run_step_out(RunStep.from_row(r)) for r in rows]


@router.get("/runs/{run_id}/logs", response_model=Page[ExecutionLogOut])
async def get_run_logs(
    run_id: uuid.UUID,
    cursor: str | None = Query(default=None, description="last-seen log id"),
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> Page[ExecutionLogOut]:
    await get_visible_run_or_404(db, run_id)
    clauses = ["tenant_id = ?", "run_id = ?"]
    params: list[object] = [db.tenant_id_str, str(run_id)]
    if cursor:
        try:
            cursor_ts_dt, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        cursor_ts = format_dt(cursor_ts_dt)
        clauses.append("(ts < ? OR (ts = ? AND id < ?))")
        params.extend([cursor_ts, cursor_ts, str(cursor_id)])

    sql = (
        f"SELECT * FROM execution_logs WHERE {' AND '.join(clauses)} "
        "ORDER BY ts DESC, id DESC LIMIT ?"
    )
    params.append(limit + 1)

    rows = [ExecutionLog.from_row(r) for r in await db.fetch_all(sql, params)]
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].ts, rows[-1].id) if has_more and rows else None
    return Page(items=[execution_log_out(log) for log in rows], next_cursor=next_cursor)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> None:
    run = await get_visible_run_or_404(db, run_id)
    if run.status in (RunStatus.PENDING, RunStatus.RUNNING):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="cannot delete a run that is still in progress",
        )
    await db.execute(
        "DELETE FROM runs WHERE id = ? AND tenant_id = ?",
        (str(run_id), db.tenant_id_str),
    )


@router.get("/runs/{run_id}/events")
async def get_run_events(
    run_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> StreamingResponse:
    await get_visible_run_or_404(db, run_id)

    try:
        check_stream_capacity()
    except TooManyStreamsError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="too many concurrent streams"
        ) from exc

    return StreamingResponse(
        stream_run_events(request, db.db, principal.tenant_id, run_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
