"""realtime dashboard support: index for the new tenant-wide run history
query branch 06 introduces.

`ix_runs_tenant_created` (tenant_id, created_at, id) backs `GET /runs` --
the new tenant-wide run history view. Distinct from 0005's
`ix_runs_tenant_workflow_created`, which requires a `workflow_id` equality
filter this endpoint doesn't have (run history is now tenant-wide, not
per-workflow -- see Prompts/06-realtime-dashboard.md).

A `(tenant_id, status, started_at)` index for the 24h health aggregate was
built and EXPLAIN-tested here too, but deliberately NOT added: it doesn't
change the plan. `active_runs` has to count pending/running rows of ANY
age (a stuck run from days ago still counts), so the query can only filter
on `tenant_id` up front -- every per-metric time window is applied inside
its own `FILTER (WHERE ...)` clause, not the outer WHERE. With the outer
filter that unselective, Postgres correctly prefers a sequential scan over
an index scan at any real data volume; the index would only add write
overhead with no read benefit. See docs/realtime.md for the EXPLAIN proof
and the materialized-view rollup noted there as the actual scale path if
this aggregate gets expensive.

Revision ID: 0007_realtime_dashboard_support
Revises: 0006_schedules_and_webhooks
Create Date: 2026-07-16

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_realtime_dashboard_support"
down_revision: str | None = "0006_schedules_and_webhooks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_runs_tenant_created ON runs (tenant_id, created_at, id);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_runs_tenant_created;")
