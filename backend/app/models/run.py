import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScopedMixin, TimestampMixin, pg_enum


class RunStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class TriggerType(enum.StrEnum):
    MANUAL = "manual"
    SCHEDULE = "schedule"
    WEBHOOK = "webhook"


class Run(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "runs"
    __table_args__ = (
        # The run-history hot query: filter by (tenant_id, workflow_id), order by
        # started_at DESC. See docs/query-optimization.md for the EXPLAIN proof.
        Index(
            "ix_runs_tenant_workflow_started",
            "tenant_id",
            "workflow_id",
            "started_at",
        ),
    )

    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="RESTRICT"), nullable=False
    )
    workflow_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[RunStatus] = mapped_column(pg_enum(RunStatus, "run_status"), nullable=False)
    trigger_type: Mapped[TriggerType] = mapped_column(
        pg_enum(TriggerType, "trigger_type"), nullable=False
    )
    # The raw parsed JSON body of whatever triggered this run -- only ever
    # populated for webhook triggers today (manual/schedule have no body to
    # capture). Exposed to script/conditional step expressions as a `trigger`
    # variable, separate from `steps` -- see app/engine/expressions.py and
    # Prompts/22-webhook-trigger-payload.md.
    trigger_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The worker's claim mechanism (migration 0003) — set when a worker claims
    # a pending run; heartbeat_at is refreshed while executing so a sweep can
    # detect and re-claim runs whose worker died mid-execution.
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
