from datetime import datetime

from pydantic import BaseModel

from app.workflows.schemas import RunOut


class RunDetailOut(RunOut):
    """RunOut plus the triggering version's dag_definition, so the dashboard
    can render the DAG node/edge set immediately -- before any run_steps rows
    exist -- rather than waiting on the first SSE snapshot. See
    Prompts/06-realtime-dashboard.md: 'DAG structure comes from
    dag_definition; run status is an overlay, not the source of nodes.'"""

    dag_definition: dict


class RunStepOut(BaseModel):
    id: str
    step_key: str
    type: str
    status: str
    attempts: int
    started_at: datetime | None
    finished_at: datetime | None
    output: dict | None
    error: str | None


class ExecutionLogOut(BaseModel):
    id: str
    ts: datetime
    step_key: str
    level: str
    message: str
    metadata: dict | None = None


class HealthSummaryOut(BaseModel):
    """24h tenant-wide aggregate. A full tenant-scoped scan by design --
    active_runs must see pending/running rows of any age, so per-metric 24h
    windows are applied via FILTER clauses, not a narrowing outer WHERE. See
    docs/realtime.md for the EXPLAIN that ruled out an index here."""

    active_runs: int
    succeeded_24h: int
    failed_24h: int
    success_rate_24h: float | None
    avg_duration_seconds_24h: float | None
