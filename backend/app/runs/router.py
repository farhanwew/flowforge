"""Top-level /runs surface for the realtime dashboard (branch 06): run
detail, per-step status, execution logs, tenant-wide run history, the SSE
live stream, and the 24h health aggregate.

Top-level (`/runs/{id}`, not `/workflows/{workflow_id}/runs/{run_id}`)
because a run's identity doesn't depend on knowing its parent workflow in
these contexts (deep-linking a live run, tenant-wide history) -- see
Prompts/06-realtime-dashboard.md. Every handler still resolves tenant scope
from the JWT via `tenant_scoped_session`/`get_tenant_db`; a run belonging to
another tenant is invisible under RLS and 404s, exactly like the workflows
router -- never 403, so existence is never leaked."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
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


def _keyset_older_than(order_col, id_col, cursor_value, cursor_id):
    return or_(order_col < cursor_value, and_(order_col == cursor_value, id_col < cursor_id))


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    trigger_type: TriggerType | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> Page[RunOut]:
    """Tenant-wide run history (all workflows) -- distinct from
    `GET /workflows/{id}/runs`, which stays scoped to one workflow for the
    workflow-detail context. Same keyset shape as branch 04, riding the new
    `ix_runs_tenant_created` index (migration 0007)."""
    stmt = (
        select(Run, Workflow.name, WorkflowVersion.version_number)
        .join(Workflow, Run.workflow_id == Workflow.id)
        .outerjoin(WorkflowVersion, Run.workflow_version_id == WorkflowVersion.id)
    )
    if status_filter is not None:
        stmt = stmt.where(Run.status == status_filter)
    if trigger_type is not None:
        stmt = stmt.where(Run.trigger_type == trigger_type)
    if since is not None:
        stmt = stmt.where(Run.created_at >= since)
    if until is not None:
        stmt = stmt.where(Run.created_at <= until)
    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        stmt = stmt.where(
            _keyset_older_than(Run.created_at, Run.id, cursor_created_at, cursor_id)
        )
    stmt = stmt.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit + 1)
    rows = list((await db.execute(stmt)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    if rows:
        next_cursor = encode_cursor(rows[-1][0].created_at, rows[-1][0].id) if has_more else None
    else:
        next_cursor = None
    return Page(
        items=[run_out(r, wf_name, vn or 0) for r, wf_name, vn in rows],
        next_cursor=next_cursor,
    )


@router.get("/runs/health/summary", response_model=HealthSummaryOut)
async def health_summary(
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> HealthSummaryOut:
    """24h tenant-wide aggregate -- active runs, success/failure rate, avg
    duration. Second EXPLAIN candidate (Prompts/06-realtime-dashboard.md);
    see docs/realtime.md for the full writeup, including why a composite
    `(tenant_id, status, started_at)` index was tested and NOT added:
    `active_runs` must see pending/running rows of ANY age (a stuck run
    from days ago still counts), so the query can only filter on
    `tenant_id` up front -- an unavoidable full tenant-scoped scan. Each
    metric's own 24h window is applied via its own FILTER clause, not the
    outer WHERE. Raw SQL with FILTER -- clearer than composing the
    equivalent case/when through the ORM for a one-shot aggregate."""
    row = (
        await db.execute(
            text(
                """
                SELECT
                    count(*) FILTER (WHERE status IN ('pending', 'running')) AS active_runs,
                    count(*) FILTER (
                        WHERE status = 'succeeded' AND started_at > now() - interval '24 hours'
                    ) AS succeeded_24h,
                    count(*) FILTER (
                        WHERE status = 'failed' AND started_at > now() - interval '24 hours'
                    ) AS failed_24h,
                    avg(EXTRACT(EPOCH FROM (finished_at - started_at))) FILTER (
                        WHERE status = 'succeeded' AND started_at > now() - interval '24 hours'
                    ) AS avg_duration_seconds_24h
                FROM runs
                WHERE tenant_id = current_setting('app.tenant_id')::uuid
                """
            )
        )
    ).one()

    total_24h = row.succeeded_24h + row.failed_24h
    success_rate = row.succeeded_24h / total_24h if total_24h > 0 else None

    return HealthSummaryOut(
        active_runs=row.active_runs,
        succeeded_24h=row.succeeded_24h,
        failed_24h=row.failed_24h,
        success_rate_24h=success_rate,
        avg_duration_seconds_24h=row.avg_duration_seconds_24h,
    )


@router.get("/runs/events")
async def get_tenant_activity_events(
    request: Request,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
) -> StreamingResponse:
    """Tenant-wide signal stream -- distinct from `GET /runs/{run_id}/events`
    (per-run step detail). Registered before `/runs/{run_id}` for the same
    reason `health_summary` is: `{run_id}` is a `uuid.UUID` path param, so
    the literal segment "events" would 422 trying to parse as one if this
    route came after it. See Prompts/19-tenant-activity-sse.md."""
    try:
        check_stream_capacity()
    except TooManyStreamsError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="too many concurrent streams"
        ) from exc

    return StreamingResponse(
        stream_tenant_activity(request, principal.tenant_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/runs/{run_id}", response_model=RunDetailOut)
async def get_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> RunDetailOut:
    run = await get_visible_run_or_404(db, run_id)
    version = await db.get(WorkflowVersion, run.workflow_version_id)
    workflow = await db.get(Workflow, run.workflow_id)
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
    db: AsyncSession = Depends(get_tenant_db),
) -> list[RunStepOut]:
    await get_visible_run_or_404(db, run_id)
    stmt = select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.step_key)
    rows = (await db.execute(stmt)).scalars().all()
    return [run_step_out(s) for s in rows]


@router.get("/runs/{run_id}/logs", response_model=Page[ExecutionLogOut])
async def get_run_logs(
    run_id: uuid.UUID,
    cursor: str | None = Query(default=None, description="last-seen log id"),
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> Page[ExecutionLogOut]:
    await get_visible_run_or_404(db, run_id)
    stmt = select(ExecutionLog).where(ExecutionLog.run_id == run_id)
    if cursor:
        try:
            cursor_ts, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        stmt = stmt.where(
            _keyset_older_than(ExecutionLog.ts, ExecutionLog.id, cursor_ts, cursor_id)
        )
    stmt = stmt.order_by(ExecutionLog.ts.desc(), ExecutionLog.id.desc()).limit(limit + 1)
    rows = list((await db.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].ts, rows[-1].id) if has_more and rows else None
    return Page(items=[execution_log_out(log) for log in rows], next_cursor=next_cursor)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(
    run_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    """Hard delete -- editor+admin (same permission `delete_version` uses
    for a destructive-but-editor-allowed action, deliberately looser than
    `delete_workflow`'s admin-only WORKFLOW_DELETE). `run_steps.run_id` and
    `execution_logs.run_id` both have ondelete="CASCADE" on runs.id, so no
    manual cleanup is needed here. A pending/running run is 409'd instead
    of deleted -- the worker may still be writing steps/logs to it."""
    run = await get_visible_run_or_404(db, run_id)
    if run.status in (RunStatus.PENDING, RunStatus.RUNNING):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="cannot delete a run that is still in progress",
        )
    await db.delete(run)
    await db.flush()


@router.get("/runs/{run_id}/events")
async def get_run_events(
    run_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> StreamingResponse:
    """SSE stream: LISTEN-then-snapshot-then-flush on a dedicated asyncpg
    connection (app/runs/sse.py). Tenant scope is verified here, under the
    normal RLS-scoped session, BEFORE the raw connection (which bypasses
    RLS) is ever opened -- see Prompts/06-realtime-dashboard.md edge case 2."""
    await get_visible_run_or_404(db, run_id)

    # Capacity is checked synchronously here, not inside stream_run_events:
    # that function is an async generator, whose body doesn't execute at all
    # until StreamingResponse starts iterating it -- an exception raised
    # inside it can't be caught by a try/except wrapped around the call that
    # merely *constructs* the generator.
    try:
        check_stream_capacity()
    except TooManyStreamsError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="too many concurrent streams"
        ) from exc

    return StreamingResponse(
        stream_run_events(request, principal.tenant_id, run_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
