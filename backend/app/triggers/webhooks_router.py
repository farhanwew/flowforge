"""Webhook secret rotation (authenticated, Editor+, tenant_scoped_session)
and the public webhook trigger endpoint (unauthenticated -- external
callers can't hold a JWT).

The trigger endpoint has the same bootstrap problem as branch 03's login:
no tenant context exists until the workflow_token is resolved to a row, so
that lookup runs on the ADMIN connection (flowforge_app with no
app.tenant_id set would fail RLS closed -> 404 for every webhook). Once the
workflow (and its tenant_id) is found, the enqueue drops into
tenant_scoped_session."""

import json
import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.db import AdminSessionLocal, tenant_scoped_session
from app.models import TriggerType, Workflow
from app.triggers.schemas import WebhookSecretOut
from app.triggers.webhook_signing import verify, verify_github_signature
from app.workflows.enqueue import WorkflowNotTriggerableError, enqueue_run
from app.workflows.lookups import get_active_workflow_or_404
from app.workflows.schemas import RunOut
from app.workflows.serializers import run_out

router = APIRouter(tags=["webhooks"])


@router.post(
    "/workflows/{workflow_id}/webhook-secret/rotate",
    response_model=WebhookSecretOut,
)
async def rotate_webhook_secret(
    workflow_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.WORKFLOW_WRITE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> WebhookSecretOut:
    workflow = await get_active_workflow_or_404(db, workflow_id)
    workflow.webhook_token = uuid.uuid4()
    workflow.webhook_secret = secrets.token_urlsafe(32)
    await db.flush()
    return WebhookSecretOut(
        webhook_token=str(workflow.webhook_token),
        webhook_secret=workflow.webhook_secret,
    )


@router.post(
    "/webhooks/{workflow_token}", response_model=RunOut, status_code=status.HTTP_201_CREATED
)
async def trigger_via_webhook(workflow_token: uuid.UUID, request: Request) -> RunOut:
    raw_body = await request.body()

    # Look up the workflow first — needed for webhook_secret regardless of
    # which verification method (or none) we end up using.
    async with AdminSessionLocal() as session:
        workflow = await session.scalar(
            select(Workflow).where(
                Workflow.webhook_token == workflow_token, Workflow.deleted_at.is_(None)
            )
        )

    if workflow is None or workflow.webhook_secret is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    ghsig = request.headers.get("X-Hub-Signature-256")
    ffsig = request.headers.get("X-FlowForge-Signature")
    ffts = request.headers.get("X-FlowForge-Timestamp")

    if ghsig:
        # GitHub webhook: SHA256 of raw body, no timestamp
        if not verify_github_signature(workflow.webhook_secret, raw_body, ghsig):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")
    elif ffsig and ffts:
        # FlowForge custom: timestamp + body, replay window
        if not verify(workflow.webhook_secret, ffts, raw_body, ffsig, now=datetime.now(UTC)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")
    # else: no verification header — accept as passthrough (universal mode)

    # Best-effort JSON parse -- a caller sending a non-JSON body (or none at
    # all) still triggers the run, same "universal mode" spirit as the
    # signature check above; it just means `trigger` is unavailable to this
    # run's step expressions (see app/engine/expressions.py).
    try:
        trigger_payload = json.loads(raw_body) if raw_body else None
    except ValueError:
        trigger_payload = None

    async with tenant_scoped_session(workflow.tenant_id) as session:
        scoped_workflow = await session.get(Workflow, workflow.id)
        try:
            run = await enqueue_run(
                session, scoped_workflow, TriggerType.WEBHOOK, trigger_payload=trigger_payload
            )
        except WorkflowNotTriggerableError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return run_out(run)
