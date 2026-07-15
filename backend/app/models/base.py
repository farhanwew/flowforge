import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def pg_enum[E: enum.Enum](enum_cls: type[E], name: str) -> Enum:
    """SQLAlchemy's Enum type sends the Python member's `.name` (e.g. "ADMIN")
    by default, not `.value` ("admin"). Our Postgres ENUM types (created via
    raw SQL in the migrations) only contain lowercase `.value`s, so every enum
    column must override this — hence the shared `values_callable` here rather
    than repeating it per-model."""
    return Enum(enum_cls, name=name, values_callable=lambda obj: [e.value for e in obj])


class Base(DeclarativeBase):
    """Declarative base for all FlowForge models."""


class UUIDPrimaryKeyMixin:
    """UUID primary keys everywhere — defuses ID-guessing as an attack surface
    (RLS still blocks cross-tenant reads regardless, but this removes the
    enumeration signal entirely). See Prompts/01-data-layer.md."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TenantScopedMixin(UUIDPrimaryKeyMixin):
    """Every tenant-owned table carries tenant_id NOT NULL — the column the RLS
    policy and every application-layer query filter on."""

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
