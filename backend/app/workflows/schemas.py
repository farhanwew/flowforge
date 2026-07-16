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


class WorkflowVersionOut(BaseModel):
    id: str
    version_number: int
    dag_definition: dict
    created_by: str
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


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None
