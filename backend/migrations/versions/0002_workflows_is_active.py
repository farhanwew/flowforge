"""safe-alter demo: add workflows.is_active without a long table lock.

Technique: add the column NULLable first (fast — Postgres 11+ doesn't rewrite
the table for a nullable ADD COLUMN with no default), backfill existing rows
in batches (avoids one giant UPDATE holding a lock for the full table scan on
large tables), THEN set NOT NULL with a DEFAULT. Setting NOT NULL after the
backfill is a fast validation scan, not a rewrite, once every row is non-null.

Revision ID: 0002_workflows_is_active
Revises: 0001_initial_schema
Create Date: 2026-07-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_workflows_is_active"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BATCH_SIZE = 1000


def upgrade() -> None:
    # Step 1: add nullable, no default — cheap metadata-only change.
    op.execute("ALTER TABLE workflows ADD COLUMN is_active BOOLEAN;")

    # Step 2: backfill in batches rather than one UPDATE over the whole table.
    # At MVP scale (a handful of rows) this loop runs once; the pattern is
    # what matters — on a large table, a single unbatched UPDATE holds row
    # locks and generates one massive WAL burst for the whole scan, which can
    # stall concurrent writers. Batching bounds each transaction's lock/WAL
    # footprint and lets other traffic interleave between batches.
    conn = op.get_bind()
    while True:
        result = conn.execute(
            sa.text(
                """
                WITH batch AS (
                    SELECT id FROM workflows
                    WHERE is_active IS NULL
                    LIMIT :batch_size
                )
                UPDATE workflows
                SET is_active = true
                WHERE id IN (SELECT id FROM batch)
                """
            ),
            {"batch_size": BATCH_SIZE},
        )
        if result.rowcount == 0:
            break

    # Step 3: now that every row is non-null, NOT NULL is a fast validation
    # scan (not a table rewrite) — and only safe to add after the backfill.
    op.execute("ALTER TABLE workflows ALTER COLUMN is_active SET NOT NULL;")
    op.execute("ALTER TABLE workflows ALTER COLUMN is_active SET DEFAULT true;")


def downgrade() -> None:
    op.execute("ALTER TABLE workflows DROP COLUMN is_active;")
