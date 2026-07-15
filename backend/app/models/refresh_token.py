from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class RefreshToken(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Deliberately NOT tenant-scoped / RLS-enabled: its lookup key
    (token_hash) is itself a bearer secret, not a tenant-scoped resource, and
    it's looked up before any tenant context exists (same bootstrapping
    problem as login — see Prompts/03-api-auth.md). Always queried on the
    admin connection, by token_hash, and tenant_id is derived from the row
    afterwards rather than used to filter the lookup."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # DateTime(timezone=True) explicitly — the plain `datetime` annotation
    # alone maps to TIMESTAMP WITHOUT TIME ZONE, which asyncpg rejects when
    # handed the timezone-aware datetimes this module always produces
    # (datetime.now(UTC)); the migration created TIMESTAMPTZ columns, so the
    # ORM type must match.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
