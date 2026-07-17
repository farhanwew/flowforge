"""Full CRUD for workflows: immutable copy-forward versioning, cursor
pagination, optimistic concurrency, and per-tenant+user rate limiting on the
list endpoints. Every handler runs under `get_tenant_db`
(`tenant_scoped_session`) -- unlike branch 03's login/refresh, there's no
bootstrap problem here: auth already ran, so `tenant_id` is always known.
A row belonging to another tenant is simply invisible under RLS, so a
cross-tenant lookup falls through the normal 404 path -- never a 403, so
existence is never leaked."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.engine.exceptions import DAGValidationError
from app.engine.validator import parse_and_validate
from app.models import Run, RunStatus, TriggerType, Workflow, WorkflowVersion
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


def _keyset_older_than(order_col, id_col, cursor_value, cursor_id):
    return or_(order_col < cursor_value, and_(order_col == cursor_value, id_col < cursor_id))


async def _next_version_number(db: AsyncSession, workflow_id: uuid.UUID) -> int:
    current_max = await db.scalar(
        select(func.max(WorkflowVersion.version_number)).where(
            WorkflowVersion.workflow_id == workflow_id
        )
    )
    return (current_max or 0) + 1


@router.post("/workflows", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    body: WorkflowCreate,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> WorkflowOut:
    try:
        parse_and_validate(body.dag_definition)
    except DAGValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    workflow = Workflow(
        tenant_id=principal.tenant_id,
        name=body.name,
        description=body.description,
        created_by=principal.user_id,
    )
    db.add(workflow)
    await db.flush()

    version = WorkflowVersion(
        tenant_id=principal.tenant_id,
        workflow_id=workflow.id,
        version_number=1,
        dag_definition=body.dag_definition,
        created_by=principal.user_id,
    )
    db.add(version)
    await db.flush()
    workflow.current_version_id = version.id
    await db.flush()
    await db.refresh(workflow)
    emails = await get_user_emails(db, {principal.user_id})
    # A brand-new workflow can't have a schedule yet -- has_active_schedule
    # defaults to False, no lookup needed here.
    return workflow_out(workflow, emails[principal.user_id])


@router.get("/workflows", response_model=Page[WorkflowOut])
async def list_workflows(
    name: str | None = Query(default=None, max_length=200),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
    _rl: None = Depends(rate_limit),
) -> Page[WorkflowOut]:
    stmt = select(Workflow).where(Workflow.deleted_at.is_(None))
    if name:
        # Column whitelist: `name` is the only filterable field, applied via
        # the ORM column (never a raw field name reaching SQL).
        stmt = stmt.where(Workflow.name.ilike(f"%{name}%"))
    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except InvalidCursorError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        stmt = stmt.where(
            _keyset_older_than(Workflow.created_at, Workflow.id, cursor_created_at, cursor_id)
        )
    stmt = stmt.order_by(Workflow.created_at.desc(), Workflow.id.desc()).limit(limit + 1)
    rows = list((await db.execute(stmt)).scalars().all())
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
    db: AsyncSession = Depends(get_tenant_db),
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
    db: AsyncSession = Depends(get_tenant_db),
) -> RunOut:
    """Manual trigger -- the same `enqueue_run` the cron scheduler and
    webhook endpoint call (Prompts/05-triggers.md: don't fork the enqueue
    path)."""
    workflow = await get_active_workflow_or_404(db, workflow_id)
    try:
        run = await enqueue_run(db, workflow, TriggerType.MANUAL)
    except WorkflowNotTriggerableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return run_out(run, workflow.name, 0)  # version isn't minted yet for this run


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def patch_workflow(
    workflow_id: uuid.UUID,
    body: WorkflowPatch,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> WorkflowOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)

    # Explicit check against the client's last-seen version FIRST, before any
    # field is touched -- this is what actually enforces "your PATCH was
    # based on what you last saw", across separate HTTP requests. The
    # version_id_col mapper arg (below, at flush) is a second, narrower
    # guard against a true same-instant race that this check can't see.
    if workflow.lock_version != body.expected_lock_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"stale lock_version: workflow is at {workflow.lock_version}, "
                f"request expected {body.expected_lock_version}"
            ),
        )

    if body.name is not None:
        workflow.name = body.name
    if body.description is not None:
        workflow.description = body.description
    if body.is_active is not None:
        workflow.is_active = body.is_active

    if body.dag_definition is not None:
        try:
            parse_and_validate(body.dag_definition)
        except DAGValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

        current_version = (
            await db.get(WorkflowVersion, workflow.current_version_id)
            if workflow.current_version_id
            else None
        )
        if current_version is None or dag_changed(
            current_version.dag_definition, body.dag_definition
        ):
            new_version = WorkflowVersion(
                tenant_id=principal.tenant_id,
                workflow_id=workflow.id,
                version_number=await _next_version_number(db, workflow.id),
                dag_definition=body.dag_definition,
                created_by=principal.user_id,
            )
            db.add(new_version)
            await db.flush()
            workflow.current_version_id = new_version.id

    try:
        await db.flush()
    except StaleDataError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="concurrent modification detected"
        ) from exc

    await db.refresh(workflow)
    emails = await get_user_emails(db, {workflow.created_by})
    active_flags, paused_flags = await get_schedule_status_flags(db, {workflow.id})
    has_schedule = active_flags.get(workflow.id, False)
    has_paused = paused_flags.get(workflow.id, False)
    return workflow_out(workflow, emails[workflow.created_by], has_schedule, has_paused)


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_DELETE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    workflow = await get_active_workflow_or_404(db, workflow_id)
    workflow.deleted_at = datetime.now(UTC)
    await db.flush()


@router.get("/workflows/{workflow_id}/versions", response_model=Page[WorkflowVersionOut])
async def list_versions(
    workflow_id: uuid.UUID,
    cursor: str | None = Query(default=None, description="last-seen version_number"),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require(Permission.WORKFLOW_READ)),
    db: AsyncSession = Depends(get_tenant_db),
) -> Page[WorkflowVersionOut]:
    await get_active_workflow_or_404(db, workflow_id)
    stmt = select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
    if cursor:
        try:
            cursor_version = int(cursor)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid cursor") from exc
        stmt = stmt.where(WorkflowVersion.version_number < cursor_version)
    # version_number is unique-per-workflow and monotonic -- a sufficient
    # keyset key on its own, no tiebreaker needed (unlike created_at above).
    stmt = stmt.order_by(WorkflowVersion.version_number.desc()).limit(limit + 1)
    rows = list((await db.execute(stmt)).scalars().all())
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
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    """Only ever deletable if it's (a) not the current version -- a
    workflow always needs a live definition to trigger -- and (b) never
    referenced by any Run. (b) isn't just a style preference: `runs.
    workflow_version_id` has `ondelete="RESTRICT"` (see app/models/run.py),
    so the DB would reject the DELETE outright for a version any run has
    ever pointed at -- checking first turns that into a clear 409 instead
    of a raw integrity-error 500. Versions themselves are otherwise
    immutable (see "Versioning is copy-forward..." in docs/workflow-crud.md)
    -- this is the one exception, and only for rows nothing depends on."""
    workflow = await get_active_workflow_or_404(db, workflow_id)

    target = await db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number == version_number,
        )
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="version not found")

    if target.id == workflow.current_version_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="cannot delete the current version -- roll back to another version first",
        )

    run_count = await db.scalar(
        select(func.count()).select_from(Run).where(Run.workflow_version_id == target.id)
    )
    if run_count:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"cannot delete: {run_count} run(s) reference this version",
        )

    await db.delete(target)
    await db.flush()


@router.post("/workflows/{workflow_id}/rollback", response_model=WorkflowOut)
async def rollback_workflow(
    workflow_id: uuid.UUID,
    body: RollbackRequest,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> WorkflowOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)

    target = await db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number == body.target_version,
        )
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="target version not found")

    # Rollback repoints current_version_id directly at the target version
    # -- it does NOT mint a new version row. Versions themselves stay
    # immutable either way (nothing here ever mutates a WorkflowVersion's
    # dag_definition), and every Run keeps pointing at the exact version it
    # actually executed via its own workflow_version_id, regardless of
    # where current_version_id points now -- so this is safe: no run's
    # history becomes inaccurate just because "current" moved backward.
    # (Previously this copy-forwarded the target's content into a brand
    # new version, git-revert style; changed after user feedback that
    # "roll back to v1" should mean the version list's current pointer
    # actually becomes v1, not a new v3 that happens to match it.)
    workflow.current_version_id = target.id

    try:
        await db.flush()
    except StaleDataError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="concurrent modification detected"
        ) from exc

    await db.refresh(workflow)
    emails = await get_user_emails(db, {workflow.created_by})
    active_flags, paused_flags = await get_schedule_status_flags(db, {workflow.id})
    has_schedule = active_flags.get(workflow.id, False)
    has_paused = paused_flags.get(workflow.id, False)
    return workflow_out(workflow, emails[workflow.created_by], has_schedule, has_paused)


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
    db: AsyncSession = Depends(get_tenant_db),
    _rl: None = Depends(rate_limit),
) -> Page[RunOut]:
    await get_active_workflow_or_404(db, workflow_id)
    stmt = (
        select(Run, Workflow.name, WorkflowVersion.version_number)
        .join(Workflow, Run.workflow_id == Workflow.id)
        .outerjoin(WorkflowVersion, Run.workflow_version_id == WorkflowVersion.id)
        .where(Run.workflow_id == workflow_id)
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
