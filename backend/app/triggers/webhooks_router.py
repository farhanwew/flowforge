"""Webhook secret rotation (authenticated, Editor+, tenant_scoped_session)
and the public webhook trigger endpoint (unauthenticated -- external
callers can't hold a JWT).

The trigger endpoint has the same bootstrap problem as branch 03's login:
no tenant context exists until the workflow_token is resolved to a row, so
that lookup runs on the ADMIN connection (flowforge_app with no
app.tenant_id set would fail RLS closed -> 404 for every webhook). Once the
workflow (and its tenant_id) is found, the enqueue drops into
tenant_scoped_session."""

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
from app.triggers.webhook_signing import verify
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
    signature = request.headers.get("X-FlowForge-Signature")
    timestamp = request.headers.get("X-FlowForge-Timestamp")
    if not signature or not timestamp:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="missing signature")

    # Admin connection: no tenant is known until the token resolves to a
    # workflow row -- see module docstring.
    async with AdminSessionLocal() as session:
        workflow = await session.scalar(
            select(Workflow).where(
                Workflow.webhook_token == workflow_token, Workflow.deleted_at.is_(None)
            )
        )

    if workflow is None or workflow.webhook_secret is None:
        # Same response whether the token doesn't exist or the workflow has
        # no webhook enabled -- don't confirm token existence to a caller
        # who hasn't proven they hold the secret.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    if not verify(workflow.webhook_secret, timestamp, raw_body, signature, now=datetime.now(UTC)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    async with tenant_scoped_session(workflow.tenant_id) as session:
        # Re-fetch under the tenant-scoped session -- the admin-connection
        # copy above was only used for the token lookup + signature check,
        # never for the actual mutation.
        scoped_workflow = await session.get(Workflow, workflow.id)
        try:
            run = await enqueue_run(session, scoped_workflow, TriggerType.WEBHOOK)
        except WorkflowNotTriggerableError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return run_out(run)
