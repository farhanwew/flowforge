"""add refresh_tokens — opaque, hashed, rotated on use.

Deliberately NOT RLS-enabled. Its lookup key (token_hash) is a bearer secret,
not a tenant-scoped resource, and refresh happens before any tenant context
is established — the same bootstrapping problem login has (see
Prompts/03-api-auth.md). It's always queried by token_hash on the admin
connection; tenant_id is carried on the row for reference/revocation-by-user
queries, not used to scope access.

Revision ID: 0004_refresh_tokens
Revises: 0003_runs_claim_heartbeat
Create Date: 2026-07-15

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_refresh_tokens"
down_revision: str | None = "0003_runs_claim_heartbeat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE refresh_tokens (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            tenant_id UUID NOT NULL,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )
    # Refresh lookup is always "find this exact hash" — the unique constraint
    # above already gives it an index. This one supports "revoke all of this
    # user's tokens" (logout-everywhere, cheap to add now).
    op.execute("CREATE INDEX ix_refresh_tokens_user_id ON refresh_tokens (user_id);")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS refresh_tokens CASCADE;")
