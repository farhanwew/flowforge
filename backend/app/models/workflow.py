import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScopedMixin


class Workflow(Base, TenantScopedMixin):
    __tablename__ = "workflows"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Nullable: a freshly created workflow has no version until the first one is
    # written. FK deliberately has no ON DELETE action override here — Alembic
    # migration adds it after workflow_versions exists (circular FK ordering).
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_versions.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    # Soft delete — backs DELETE /workflows/{id} in feat/workflow-crud. Present
    # from the first migration so a second migration isn't needed later.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Final state is NOT NULL. Migration 0001 creates this table WITHOUT this
    # column; migration 0002 demonstrates the safe-alter technique — adds it
    # nullable, backfills existing rows, then sets NOT NULL — matching this
    # model's declared state only after 0002 runs. See migrations/versions/0002_*.
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default="true")

    # Optimistic-concurrency counter (migration 0005) — NOT the same thing as
    # workflow_versions.version_number, which is the DAG content version.
    # `version_id_col` below makes SQLAlchemy auto-bump this and guard the
    # UPDATE with `WHERE lock_version = <value this session read>`, raising
    # StaleDataError on a lost-update race between two overlapping requests.
    # That alone doesn't enforce "the client's PATCH was based on what they
    # last saw" across separate HTTP requests, though — the router additionally
    # compares the client-supplied expected lock_version against the freshly
    # loaded row before applying any change, and 409s on mismatch.
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Webhook trigger fields (migration 0006). Two different things: token is
    # a public routing identifier (the URL path segment — safe to return from
    # GET), secret is the HMAC key (never returned except immediately after
    # POST .../webhook-secret/rotate). Both nullable — a workflow only gets
    # them once its webhook is first enabled.
    webhook_token: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), unique=True, nullable=True
    )
    webhook_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __mapper_args__ = {"version_id_col": lock_version}
