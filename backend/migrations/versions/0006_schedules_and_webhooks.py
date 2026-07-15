"""schedules table (cron triggers) + webhook token/secret on workflows.

`schedules` gets the full RLS treatment (ENABLE + FORCE + tenant_isolation
policy), same as the RLS_TABLES loop in migration 0001 — it protects the
CRUD endpoints (Editor+ managing their own schedules under
tenant_scoped_session). The scheduler's poll loop still reads across all
tenants via the admin connection (same shape as the worker's claim query),
which bypasses RLS regardless.

`webhook_token`/`webhook_secret` are two different things: `webhook_token`
is a public routing identifier (which workflow — the URL path segment),
`webhook_secret` is the HMAC key and never appears in a URL or log. Both
nullable: a workflow only gets them populated when its webhook is first
enabled (POST .../webhook-secret/rotate), not at creation.

Revision ID: 0006_schedules_and_webhooks
Revises: 0005_workflow_crud_support
Create Date: 2026-07-16

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_schedules_and_webhooks"
down_revision: str | None = "0005_workflow_crud_support"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE schedules (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            cron_expr VARCHAR(100) NOT NULL,
            timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
            active BOOLEAN NOT NULL DEFAULT true,
            last_fired_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )
    op.execute("CREATE INDEX ix_schedules_tenant_id ON schedules (tenant_id);")
    op.execute("CREATE INDEX ix_schedules_workflow_id ON schedules (workflow_id);")
    # The scheduler's due-schedule query filters on (active) and locks with
    # FOR UPDATE SKIP LOCKED across all tenants — no tenant_id in this index
    # since that query deliberately runs unscoped (admin connection).
    op.execute("CREATE INDEX ix_schedules_active ON schedules (active);")

    op.execute("ALTER TABLE schedules ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE schedules FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON schedules
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
        WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);
        """
    )

    op.execute("ALTER TABLE workflows ADD COLUMN webhook_token UUID UNIQUE;")
    op.execute("ALTER TABLE workflows ADD COLUMN webhook_secret VARCHAR(64);")


def downgrade() -> None:
    op.execute("ALTER TABLE workflows DROP COLUMN webhook_secret;")
    op.execute("ALTER TABLE workflows DROP COLUMN webhook_token;")
    op.execute("DROP TABLE IF EXISTS schedules CASCADE;")
