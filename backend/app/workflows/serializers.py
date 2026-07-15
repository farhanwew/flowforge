"""ORM -> response-schema converters, shared across the workflows and
triggers routers (the webhook trigger endpoint needs `run_out` too)."""

from app.models import Run, Workflow, WorkflowVersion
from app.workflows.schemas import RunOut, WorkflowOut, WorkflowVersionOut


def workflow_out(w: Workflow) -> WorkflowOut:
    return WorkflowOut(
        id=str(w.id),
        name=w.name,
        description=w.description,
        current_version_id=str(w.current_version_id) if w.current_version_id else None,
        lock_version=w.lock_version,
        is_active=w.is_active,
        created_at=w.created_at,
        updated_at=w.updated_at,
    )


def version_out(v: WorkflowVersion) -> WorkflowVersionOut:
    return WorkflowVersionOut(
        id=str(v.id),
        version_number=v.version_number,
        dag_definition=v.dag_definition,
        created_by=str(v.created_by),
        source_version_id=str(v.source_version_id) if v.source_version_id else None,
        created_at=v.created_at,
    )


def run_out(r: Run) -> RunOut:
    return RunOut(
        id=str(r.id),
        workflow_id=str(r.workflow_id),
        workflow_version_id=str(r.workflow_version_id),
        status=r.status.value,
        trigger_type=r.trigger_type.value,
        started_at=r.started_at,
        finished_at=r.finished_at,
        error=r.error,
        created_at=r.created_at,
    )
