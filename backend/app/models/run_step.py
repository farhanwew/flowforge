import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScopedMixin, pg_enum


class StepType(enum.StrEnum):
    HTTP = "http"
    SCRIPT = "script"
    DELAY = "delay"
    CONDITIONAL = "conditional"


class StepStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


class RunStep(Base, TenantScopedMixin):
    """Per-step execution state — the dashboard's live 'lights up' contract.
    One row per step per run; a step never appears twice in the same run."""

    __tablename__ = "run_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "step_key", name="uq_run_steps_run_step_key"),
        # Dashboard's primary access pattern: "all steps for this run" — distinct
        # from the runs table's history-listing index.
        Index("ix_run_steps_run_id", "run_id"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    step_key: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[StepType] = mapped_column(pg_enum(StepType, "step_type"), nullable=False)
    status: Mapped[StepStatus] = mapped_column(
        pg_enum(StepStatus, "step_status"), nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    output: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
