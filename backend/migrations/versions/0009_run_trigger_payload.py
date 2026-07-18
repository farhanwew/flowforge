"""add trigger_payload JSONB column to runs -- the raw parsed body of
whatever triggered the run (only ever populated for webhook triggers
today), exposed to script/conditional expressions as `trigger`. See
Prompts/22-webhook-trigger-payload.md.

Revision ID: 0009_run_trigger_payload
Revises: 0008_execution_log_metadata
Create Date: 2026-07-18

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0009_run_trigger_payload"
down_revision: str | None = "0008_execution_log_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("trigger_payload", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "trigger_payload")
