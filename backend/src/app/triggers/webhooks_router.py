"""Webhook secret rotation (authenticated, Editor+) and public webhook trigger."""

import json
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth.dependencies import Principal, get_db, get_tenant_db, require
from app.auth.permissions import Permission
from app.db import Database, TenantDB, schedule_background, utc_now
from app.models import TriggerType, Workflow
from app.triggers.schemas import WebhookSecretOut
from app.triggers.webhook_signing import verify, verify_github_signature
from app.worker.runner import claim_and_execute_run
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
    db: TenantDB = Depends(get_tenant_db),
) -> WebhookSecretOut:
    await get_active_workflow_or_404(db, workflow_id)
    token = uuid.uuid4()
    secret = secrets.token_urlsafe(32)
    await db.execute(
        """
        UPDATE workflows
        SET webhook_token = ?, webhook_secret = ?
        WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL
        """,
        (str(token), secret, str(workflow_id), db.tenant_id_str),
    )
    return WebhookSecretOut(webhook_token=str(token), webhook_secret=secret)


@router.post(
    "/webhooks/{workflow_token}", response_model=RunOut, status_code=status.HTTP_201_CREATED
)
async def trigger_via_webhook(
    workflow_token: uuid.UUID,
    request: Request,
    db: Database = Depends(get_db),
) -> RunOut:
    raw_body = await request.body()

    row = await db.fetch_one(
        "SELECT * FROM workflows WHERE webhook_token = ? AND deleted_at IS NULL",
        (str(workflow_token),),
    )
    if row is None or not row.get("webhook_secret"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")
    workflow = Workflow.from_row(row)
    assert workflow.webhook_secret is not None

    ghsig = request.headers.get("X-Hub-Signature-256")
    ffsig = request.headers.get("X-FlowForge-Signature")
    ffts = request.headers.get("X-FlowForge-Timestamp")

    if ghsig:
        if not verify_github_signature(workflow.webhook_secret, raw_body, ghsig):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")
    elif ffsig and ffts:
        if not verify(workflow.webhook_secret, ffts, raw_body, ffsig, now=utc_now()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    try:
        trigger_payload = json.loads(raw_body) if raw_body else None
    except ValueError:
        trigger_payload = None

    tenant_db = TenantDB(db=db, tenant_id=workflow.tenant_id)
    try:
        run = await enqueue_run(
            tenant_db, workflow, TriggerType.WEBHOOK, trigger_payload=trigger_payload
        )
    except WorkflowNotTriggerableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    schedule_background(claim_and_execute_run(db, run.id))
    return run_out(run)
