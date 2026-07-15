"""add locked_at/heartbeat_at to runs — the worker's claim mechanism.

Not anticipated by migration 0001 because the claim/heartbeat design only
became necessary once the worker (branch 02) needed to hold a run across a
long-lived execution without pinning a DB transaction open the whole time.
See Prompts/02-dag-engine.md.

Revision ID: 0003_runs_claim_heartbeat
Revises: 0002_workflows_is_active
Create Date: 2026-07-15

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_runs_claim_heartbeat"
down_revision: str | None = "0002_workflows_is_active"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A run whose worker died mid-execution (stale heartbeat) is swept to
    # 'interrupted', distinct from 'pending' (never started) — the DoD's
    # "interrupted runs are visible" requires this to be a real, observable
    # status, not just a silent reset. Postgres 12+ allows using a newly
    # added enum value within the same transaction that added it.
    op.execute("ALTER TYPE run_status ADD VALUE IF NOT EXISTS 'interrupted';")
    op.execute("ALTER TABLE runs ADD COLUMN locked_at TIMESTAMPTZ;")
    op.execute("ALTER TABLE runs ADD COLUMN heartbeat_at TIMESTAMPTZ;")
    # Sweep query filters on (status, heartbeat_at) to find stale 'running'
    # rows — index it since this runs on every sweep tick.
    op.execute(
        "CREATE INDEX ix_runs_status_heartbeat ON runs (status, heartbeat_at) "
        "WHERE status = 'running';"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_runs_status_heartbeat;")
    op.execute("ALTER TABLE runs DROP COLUMN heartbeat_at;")
    op.execute("ALTER TABLE runs DROP COLUMN locked_at;")
    # Postgres has no ALTER TYPE ... DROP VALUE — removing 'interrupted' from
    # run_status would require rebuilding the enum type entirely. Not
    # reversible cleanly; left as-is on downgrade (documented limitation).
