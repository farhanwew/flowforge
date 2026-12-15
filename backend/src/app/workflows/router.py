"""Full CRUD for workflows: immutable versioning, cursor pagination, optimistic
concurrency, and per-tenant+user rate limiting on list endpoints."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.db import (
    TenantDB,
    dump_json,
    format_dt,
    schedule_background,
    utc_now,
)
from app.engine.exceptions import DAGValidationError
from app.engine.validator import parse_and_validate
from app.models import Run, RunStatus, TriggerType, Workflow, WorkflowVersion
from app.worker.runner import claim_and_execute_run
from app.workflows.cursor import InvalidCursorError, decode_cursor, encode_cursor
from app.workflows.dag_diff import dag_changed
from app.workflows.enqueue import WorkflowNotTriggerableError, enqueue_run
from app.workflows.lookups import (
    get_active_workflow_or_404,
    get_schedule_status_flags,
    get_user_emails,
)
from app.workflows.rate_limit import rate_limit
from app.workflows.schemas import (
    Page,
    RollbackRequest,
    RunOut,
    WorkflowCreate,
    WorkflowOut,
    WorkflowPatch,
    WorkflowVersionOut,
)
from app.workflows.serializers import run_out, version_out, workflow_out

router = APIRouter(tags=["workflows"])


async def _next_version_number(db: TenantDB, workflow_id: uuid.UUID) -> int:
    row = await db.fetch_one(
        """
        SELECT MAX(version_number) AS max_v
        FROM workflow_versions
        WHERE tenant_id = ? AND workflow_id = ?
        """,
        (db.tenant_id_str, str(workflow_id)),
    )
    current_max = row["max_v"] if row and row["max_v"] is not None else 0
    return int(current_max) + 1


@router.post("/workflows", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    body: WorkflowCreate,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> WorkflowOut:
    try:
        parse_and_validate(body.dag_definition)
    except DAGValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    workflow_id = uuid.uuid4()
    version_id = uuid.uuid4()
    now = utc_now()
    now_str = format_dt(now)

    await db.batch(
        [
            (
                """
                INSERT INTO workflows (
                    id, tenant_id, name, description, current_version_id,
                    created_by, created_at, updated_at, is_active, lock_version
                )
                VALUES (?, ?, ?, ?, NULL, ?, ?, ?, 1, 1)
                """,
                (
                    str(workflow_id),
                    db.tenant_id_str,
                    body.name,
                    body.description,
                    str(principal.user_id),
                    now_str,
                    now_str,
                ),
            ),
            (
                """
                INSERT INTO workflow_versions (
                    id, tenant_id, workflow_id, version_number,
                    dag_definition, created_by, created_at
                )
                VALUES (?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    str(version_id),
                    db.tenant_id_str,
                    str(workflow_id),
                    dump_json(body.dag_definition),
                    str(principal.user_id),
                    now_str,
                ),
            ),
            (
                """
                UPDATE workflows
                SET current_version_id = ?
                WHERE id = ? AND tenant_id = ?
                """,
                (str(version_id), str(workflow_id), db.tenant_id_str),
            ),
        ]
    )

    workflow = await get_active_workflow_or_404(db, workflow_id)
    emails = await get_user_emails(db, {principal.user_id})
    return workflow_out(workflow, emails[principal.user_id])


@router.get("/workflows", response_model=Page[WorkflowOut])
async def list_workflows(
    name: str | None = Query(default=None, max_length=200),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
    _rl: None = Depends(rate_limit),
) -> Page[WorkflowOut]:
    clauses = ["tenant_id = ?", "deleted_at IS NULL"]
    params: list[object] = [db.tenant_id_str]

    if name:
        clauses.append("LOWER(name) LIKE LOWER(?)")
        params.append(f"%{name}%")
    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        cursor_ts = format_dt(cursor_created_at)
        clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
        params.extend([cursor_ts, cursor_ts, str(cursor_id)])

    sql = (
        f"SELECT * FROM workflows WHERE {' AND '.join(clauses)} "
        "ORDER BY created_at DESC, id DESC LIMIT ?"
    )
    params.append(limit + 1)

    raw_rows = await db.fetch_all(sql, params)
    rows = [Workflow.from_row(r) for r in raw_rows]
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, rows[-1].id) if has_more and rows else None
    emails = await get_user_emails(db, {w.created_by for w in rows})
    active_flags, paused_flags = await get_schedule_status_flags(db, {w.id for w in rows})
    return Page(
        items=[
            workflow_out(
                w,
                emails[w.created_by],
                active_flags.get(w.id, False),
                paused_flags.get(w.id, False),
            )
            for w in rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> WorkflowOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)
    emails = await get_user_emails(db, {workflow.created_by})
    active_flags, paused_flags = await get_schedule_status_flags(db, {workflow.id})
    has_schedule = active_flags.get(workflow.id, False)
    has_paused = paused_flags.get(workflow.id, False)
    return workflow_out(workflow, emails[workflow.created_by], has_schedule, has_paused)


@router.post(
    "/workflows/{workflow_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED
)
async def trigger_run(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.RUN_TRIGGER)),
    db: TenantDB = Depends(get_tenant_db),
) -> RunOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)
    try:
        run = await enqueue_run(db, workflow, TriggerType.MANUAL)
    except WorkflowNotTriggerableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    # Execute the run immediately in the background via ctx.waitUntil() on
    # Cloudflare Workers instead of waiting for the next cron tick.
    schedule_background(claim_and_execute_run(db.db, run.id))
    return run_out(run, workflow.name, 0)


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def patch_workflow(
    workflow_id: uuid.UUID,
    body: WorkflowPatch,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> WorkflowOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)

    if workflow.lock_version != body.expected_lock_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"stale lock_version: workflow is at {workflow.lock_version}, "
                f"request expected {body.expected_lock_version}"
            ),
        )

    new_name = body.name if body.name is not None else workflow.name
    new_description = body.description if body.description is not None else workflow.description
    new_is_active = body.is_active if body.is_active is not None else workflow.is_active
    new_version_id = workflow.current_version_id
    now_str = format_dt(utc_now())

    if body.dag_definition is not None:
        try:
            parse_and_validate(body.dag_definition)
        except DAGValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

        current_version: WorkflowVersion | None = None
        if workflow.current_version_id is not None:
            cv_row = await db.fetch_one(
                "SELECT * FROM workflow_versions WHERE id = ? AND tenant_id = ?",
                (str(workflow.current_version_id), db.tenant_id_str),
            )
            if cv_row is not None:
                current_version = WorkflowVersion.from_row(cv_row)

        if current_version is None or dag_changed(
            current_version.dag_definition, body.dag_definition
        ):
            next_num = await _next_version_number(db, workflow.id)
            vid = uuid.uuid4()
            await db.execute(
                """
                INSERT INTO workflow_versions (
                    id, tenant_id, workflow_id, version_number,
                    dag_definition, created_by, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(vid),
                    db.tenant_id_str,
                    str(workflow.id),
                    next_num,
                    dump_json(body.dag_definition),
                    str(principal.user_id),
                    now_str,
                ),
            )
            new_version_id = vid

    changed = await db.execute(
        """
        UPDATE workflows
        SET name = ?, description = ?, is_active = ?, current_version_id = ?,
            updated_at = ?, lock_version = lock_version + 1
        WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL AND lock_version = ?
        """,
        (
            new_name,
            new_description,
            1 if new_is_active else 0,
            str(new_version_id) if new_version_id else None,
            now_str,
            str(workflow.id),
            db.tenant_id_str,
            body.expected_lock_version,
        ),
    )
    if changed == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="concurrent modification detected")

    updated = await get_active_workflow_or_404(db, workflow_id)
    emails = await get_user_emails(db, {updated.created_by})
    active_flags, paused_flags = await get_schedule_status_flags(db, {updated.id})
    has_schedule = active_flags.get(updated.id, False)
    has_paused = paused_flags.get(updated.id, False)
    return workflow_out(updated, emails[updated.created_by], has_schedule, has_paused)


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_DELETE)),
    db: TenantDB = Depends(get_tenant_db),
) -> None:
    await get_active_workflow_or_404(db, workflow_id)
    now_str = format_dt(utc_now())
    await db.execute(
        """
        UPDATE workflows
        SET deleted_at = ?, updated_at = ?
        WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL
        """,
        (now_str, now_str, str(workflow_id), db.tenant_id_str),
    )


@router.get("/workflows/{workflow_id}/versions", response_model=Page[WorkflowVersionOut])
async def list_versions(
    workflow_id: uuid.UUID,
    cursor: str | None = Query(default=None, description="last-seen version_number"),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
) -> Page[WorkflowVersionOut]:
    await get_active_workflow_or_404(db, workflow_id)
    clauses = ["tenant_id = ?", "workflow_id = ?"]
    params: list[object] = [db.tenant_id_str, str(workflow_id)]
    if cursor:
        try:
            cursor_version = int(cursor)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        clauses.append("version_number < ?")
        params.append(cursor_version)

    sql = (
        f"SELECT * FROM workflow_versions WHERE {' AND '.join(clauses)} "
        "ORDER BY version_number DESC LIMIT ?"
    )
    params.append(limit + 1)
    rows = [WorkflowVersion.from_row(r) for r in await db.fetch_all(sql, params)]
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = str(rows[-1].version_number) if has_more and rows else None
    emails = await get_user_emails(db, {v.created_by for v in rows})
    return Page(
        items=[version_out(v, emails[v.created_by]) for v in rows], next_cursor=next_cursor
    )


@router.delete(
    "/workflows/{workflow_id}/versions/{version_number}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_version(
    workflow_id: uuid.UUID,
    version_number: int,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> None:
    workflow = await get_active_workflow_or_404(db, workflow_id)

    target_row = await db.fetch_one(
        """
        SELECT * FROM workflow_versions
        WHERE tenant_id = ? AND workflow_id = ? AND version_number = ?
        """,
        (db.tenant_id_str, str(workflow_id), version_number),
    )
    if target_row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="version not found")
    target = WorkflowVersion.from_row(target_row)

    if target.id == workflow.current_version_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="cannot delete the current version -- roll back to another version first",
        )

    count_row = await db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM runs WHERE tenant_id = ? AND workflow_version_id = ?",
        (db.tenant_id_str, str(target.id)),
    )
    run_count = int(count_row["cnt"]) if count_row else 0
    if run_count:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"cannot delete: {run_count} run(s) reference this version",
        )

    await db.execute(
        "DELETE FROM workflow_versions WHERE id = ? AND tenant_id = ?",
        (str(target.id), db.tenant_id_str),
    )


@router.post("/workflows/{workflow_id}/rollback", response_model=WorkflowOut)
async def rollback_workflow(
    workflow_id: uuid.UUID,
    body: RollbackRequest,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: TenantDB = Depends(get_tenant_db),
) -> WorkflowOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)

    target_row = await db.fetch_one(
        """
        SELECT * FROM workflow_versions
        WHERE tenant_id = ? AND workflow_id = ? AND version_number = ?
        """,
        (db.tenant_id_str, str(workflow_id), body.target_version),
    )
    if target_row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="target version not found")
    target = WorkflowVersion.from_row(target_row)

    now_str = format_dt(utc_now())
    changed = await db.execute(
        """
        UPDATE workflows
        SET current_version_id = ?, updated_at = ?, lock_version = lock_version + 1
        WHERE id = ? AND tenant_id = ? AND lock_version = ?
        """,
        (str(target.id), now_str, str(workflow.id), db.tenant_id_str, workflow.lock_version),
    )
    if changed == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="concurrent modification detected")

    updated = await get_active_workflow_or_404(db, workflow_id)
    emails = await get_user_emails(db, {updated.created_by})
    active_flags, paused_flags = await get_schedule_status_flags(db, {updated.id})
    has_schedule = active_flags.get(updated.id, False)
    has_paused = paused_flags.get(updated.id, False)
    return workflow_out(updated, emails[updated.created_by], has_schedule, has_paused)


@router.get("/workflows/{workflow_id}/runs", response_model=Page[RunOut])
async def list_runs(
    workflow_id: uuid.UUID,
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    trigger_type: TriggerType | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: TenantDB = Depends(get_tenant_db),
    _rl: None = Depends(rate_limit),
) -> Page[RunOut]:
    await get_active_workflow_or_404(db, workflow_id)
    clauses = ["r.tenant_id = ?", "r.workflow_id = ?"]
    params: list[object] = [db.tenant_id_str, str(workflow_id)]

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
