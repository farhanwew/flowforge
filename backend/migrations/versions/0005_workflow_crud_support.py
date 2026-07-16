"""workflow CRUD support: optimistic-concurrency lock column on workflows,
plus the composite keyset-pagination indexes branch 04's cursor endpoints
ride on.

`workflows.lock_version` backs PATCH's conflict check (SQLAlchemy
`version_id_col`) — a dedicated integer counter, not `updated_at`
comparison (racier) and not `workflow_versions.version_number` (that's the
DAG version, a different concept).

The pagination indexes cover `(tenant_id, workflow_id, created_at, id)` for
run history and `(tenant_id, created_at, id)` for the workflow list —
`created_at` instead of `runs.started_at` because `started_at` is nullable
and non-unique (pending runs have none; two runs can share a timestamp), so
a keyset cursor on it alone can skip or duplicate rows. `id` is the unique
tiebreaker. See Prompts/04-workflow-crud.md.

Revision ID: 0005_workflow_crud_support
Revises: 0004_refresh_tokens
Create Date: 2026-07-15

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_workflow_crud_support"
down_revision: str | None = "0004_refresh_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE workflows ADD COLUMN lock_version INTEGER NOT NULL DEFAULT 1;"
    )
    op.execute(
        "CREATE INDEX ix_runs_tenant_workflow_created "
        "ON runs (tenant_id, workflow_id, created_at, id);"
    )
    op.execute(
        "CREATE INDEX ix_workflows_tenant_created "
        "ON workflows (tenant_id, created_at, id);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_workflows_tenant_created;")
    op.execute("DROP INDEX IF EXISTS ix_runs_tenant_workflow_created;")
    op.execute("ALTER TABLE workflows DROP COLUMN lock_version;")
