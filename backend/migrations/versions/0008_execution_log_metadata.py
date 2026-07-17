"""add metadata JSONB column to execution_logs for structured step output
(headers, status codes, timing, payload preview — see
Prompts/08-workflow-completeness.md and the Fase 1 logging design).

Revision ID: 0008_execution_log_metadata
Revises: 0007_realtime_dashboard_support
Create Date: 2026-07-17

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "0008_execution_log_metadata"
down_revision: str | None = "0007_realtime_dashboard_support"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("execution_logs", sa.Column("metadata", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("execution_logs", "metadata")
