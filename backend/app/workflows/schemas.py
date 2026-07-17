from datetime import datetime

from pydantic import BaseModel, Field


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    dag_definition: dict


class WorkflowPatch(BaseModel):
    # Required, not optional: every PATCH must state what it believes the
    # current lock_version is, or optimistic concurrency has nothing to
    # check against. See Prompts/04-workflow-crud.md edge-case 2.
    expected_lock_version: int
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    dag_definition: dict | None = None
    # Manual enqueue-gate -- was exposed on WorkflowOut for reads since
    # branch 08 but had no write path at all until now (see
    # Prompts/10-trigger-ux.md: the list badge always read "Active"
    # because nothing could ever set it otherwise). Deliberately separate
    # from trigger config (schedules/webhooks) -- this is an
    # all-triggers-off switch, not tied to any one trigger type.
    is_active: bool | None = None


class RollbackRequest(BaseModel):
    target_version: int = Field(ge=1)


class WorkflowOut(BaseModel):
    id: str
    name: str
    description: str | None
    current_version_id: str | None
    lock_version: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    # Prompts/08-workflow-completeness.md item 9: created_by existed in the
    # DB (branch 01) but was never exposed here. created_by_email resolves
    # it to something a UI can actually display, rather than a raw UUID.
    created_by: str
    created_by_email: str
    # The token is a public routing identifier (the /webhooks/{token} URL
    # segment) -- safe to return from GET, unlike webhook_secret, which is
    # only ever returned once, immediately after
    # POST .../webhook-secret/rotate (see app/triggers/webhooks_router.py).
    # Exposed so the edit UI can tell "this workflow already has a webhook"
    # without needing to rotate (and invalidate) the existing one just to
    # find out. Prompts/08-workflow-completeness.md item 4.
    webhook_token: str | None
    # Purely derived (never persisted) -- does this workflow have at least
    # one active Schedule row? Deliberately separate from `is_active` above:
    # is_active is the manual enqueue-gate boolean enqueue.py checks, with
    # no relationship to trigger configuration. This answers a different
    # question ("is something actually wired to fire this on its own") for
    # the workflow-list page's derived Scheduled/Webhook/Manual-only badge.
    # See Prompts/10-trigger-ux.md.
    has_active_schedule: bool
    # Has schedule row(s), but none currently active -- distinguishes
    # "paused" from "never had a schedule" for the list badge (both would
    # otherwise read identically as "Manual only").
    has_paused_schedule: bool


class WorkflowVersionOut(BaseModel):
    id: str
    version_number: int
    dag_definition: dict
    created_by: str
    created_by_email: str
    source_version_id: str | None
    created_at: datetime


class RunOut(BaseModel):
    id: str
    workflow_id: str
    workflow_version_id: str
    status: str
    trigger_type: str
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    created_at: datetime
    # Resolved via join in the serializer (app/workflows/serializers.py) so
    # the run history table can show human-readable names without the
    # frontend making N+1 round-trips per run.
    workflow_name: str = ""
    version_number: int = 0


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None
