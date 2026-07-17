import enum
import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, pg_enum


class LogLevel(enum.StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class ExecutionLog(Base):
    """High-volume, append-only. Physically range-partitioned by `ts` at the
    Postgres level (see migrations/versions/0001_*) — the ORM model only
    describes the logical shape; partitioning is a storage-layer concern.

    Primary key is composite (id, ts), not just (id): Postgres requires every
    unique/primary key on a partitioned table to include the partition column."""

    __tablename__ = "execution_logs"
    __table_args__ = (
        Index("ix_execution_logs_tenant_run_ts", "tenant_id", "run_id", "ts"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ts: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    step_key: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[LogLevel] = mapped_column(pg_enum(LogLevel, "log_level"), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # Structured per-step metadata: HTTP status/timing/size, delay duration,
    # script result, conditional branch -- one column, schema enforced at the
    # application layer (worker runner), not by Postgres CHECK constraints,
    # since the shape varies by step type. See Prompts/08-workflow-completeness.md.
    # Named log_metadata, not metadata -- "metadata" is reserved by SQLAlchemy's
    # DeclarativeBase (inherited from MetaData).
    log_metadata: Mapped[dict | None] = mapped_column("metadata", JSONB, nullable=True)
