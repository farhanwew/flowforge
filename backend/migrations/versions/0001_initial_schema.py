"""initial schema: tenants, users, workflows, versions, runs, run_steps,
execution_logs (partitioned) — RLS, app role, and all indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-07-15

"""

import os
from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Read from env so the password isn't a literal in source control beyond a dev
# default. Real deployments must override APP_DB_PASSWORD.
APP_DB_PASSWORD = os.environ.get("APP_DB_PASSWORD", "flowforge_app_dev_only")

# Tenant-scoped tables that get an RLS policy. `tenants` itself is excluded —
# it IS the isolation boundary, not a tenant-owned resource.
RLS_TABLES = ["users", "workflows", "workflow_versions", "runs", "run_steps", "execution_logs"]


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Restricted app role. Runtime code (API, worker) connects as this
    #    role — never as the migration/owner role — so RLS actually applies
    #    (superusers and table owners bypass RLS regardless of FORCE unless
    #    they're not the owner; a plain grantee role is always subject to it).
    # ------------------------------------------------------------------
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'flowforge_app') THEN
                CREATE ROLE flowforge_app LOGIN PASSWORD '{APP_DB_PASSWORD}';
            END IF;
        END
        $$;
        """
    )
    op.execute("GRANT CONNECT ON DATABASE flowforge TO flowforge_app;")
    op.execute("GRANT USAGE ON SCHEMA public TO flowforge_app;")
    # Applies to tables created by THIS migration going forward too, since
    # DEFAULT PRIVILEGES is set before the tables below are created.
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO flowforge_app;"
    )

    # ------------------------------------------------------------------
    # 2. Extension for gen_random_uuid() server-side default (belt-and-
    #    braces alongside the ORM's client-side uuid4() default).
    # ------------------------------------------------------------------
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')

    # ------------------------------------------------------------------
    # 3. Core tables
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE tenants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name VARCHAR(200) NOT NULL,
            slug VARCHAR(100) NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )

    op.execute("CREATE TYPE user_role AS ENUM ('admin', 'editor', 'viewer');")
    op.execute(
        """
        CREATE TABLE users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id),
            email VARCHAR(320) NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            role user_role NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_users_tenant_email UNIQUE (tenant_id, email)
        );
        """
    )
    op.execute("CREATE INDEX ix_users_tenant_id ON users (tenant_id);")

    op.execute(
        """
        CREATE TABLE workflows (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id),
            name VARCHAR(200) NOT NULL,
            description TEXT,
            current_version_id UUID,
            created_by UUID NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ
            -- is_active is added by migration 0002 (safe-alter demonstration:
            -- nullable -> backfill -> NOT NULL), not created here on purpose.
        );
        """
    )
    op.execute("CREATE INDEX ix_workflows_tenant_id ON workflows (tenant_id);")

    op.execute(
        """
        CREATE TABLE workflow_versions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE RESTRICT,
            version_number INTEGER NOT NULL,
            dag_definition JSONB NOT NULL,
            created_by UUID NOT NULL REFERENCES users(id),
            source_version_id UUID REFERENCES workflow_versions(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_workflow_version_number UNIQUE (workflow_id, version_number)
        );
        """
    )
    op.execute("CREATE INDEX ix_workflow_versions_tenant_id ON workflow_versions (tenant_id);")

    # Now that workflow_versions exists, wire up the forward reference from
    # workflows.current_version_id (circular FK — must be added after both
    # tables exist).
    op.execute(
        "ALTER TABLE workflows "
        "ADD CONSTRAINT fk_workflows_current_version "
        "FOREIGN KEY (current_version_id) REFERENCES workflow_versions(id);"
    )

    op.execute(
        "CREATE TYPE run_status AS ENUM "
        "('pending', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled');"
    )
    op.execute("CREATE TYPE trigger_type AS ENUM ('manual', 'schedule', 'webhook');")
    op.execute(
        """
        CREATE TABLE runs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE RESTRICT,
            workflow_version_id UUID NOT NULL REFERENCES workflow_versions(id) ON DELETE RESTRICT,
            status run_status NOT NULL,
            trigger_type trigger_type NOT NULL,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )
    op.execute("CREATE INDEX ix_runs_tenant_id ON runs (tenant_id);")
    # The run-history hot query index — see docs/query-optimization.md for the
    # EXPLAIN before/after proof.
    op.execute(
        "CREATE INDEX ix_runs_tenant_workflow_started "
        "ON runs (tenant_id, workflow_id, started_at);"
    )

    op.execute(
        "CREATE TYPE step_type AS ENUM ('http', 'script', 'delay', 'conditional');"
    )
    op.execute(
        "CREATE TYPE step_status AS ENUM "
        "('pending', 'running', 'succeeded', 'failed', 'skipped', 'timed_out');"
    )
    op.execute(
        """
        CREATE TABLE run_steps (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
            step_key VARCHAR(200) NOT NULL,
            type step_type NOT NULL,
            status step_status NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            output JSONB,
            error TEXT,
            CONSTRAINT uq_run_steps_run_step_key UNIQUE (run_id, step_key)
        );
        """
    )
    op.execute("CREATE INDEX ix_run_steps_tenant_id ON run_steps (tenant_id);")
    op.execute("CREATE INDEX ix_run_steps_run_id ON run_steps (run_id);")

    # ------------------------------------------------------------------
    # 4. execution_logs — range-partitioned by ts. Primary key must include
    #    the partition column (Postgres requirement), so it's (id, ts), not
    #    just (id).
    # ------------------------------------------------------------------
    op.execute("CREATE TYPE log_level AS ENUM ('debug', 'info', 'warning', 'error');")
    op.execute(
        """
        CREATE TABLE execution_logs (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
            step_key TEXT NOT NULL,
            ts TIMESTAMPTZ NOT NULL,
            level log_level NOT NULL,
            message TEXT NOT NULL,
            PRIMARY KEY (id, ts)
        ) PARTITION BY RANGE (ts);
        """
    )
    # At least one child partition for the MVP window. Partition rollover is
    # manual for now — see Prompts/01-data-layer.md "stub with comment".
    op.execute(
        """
        CREATE TABLE execution_logs_default
        PARTITION OF execution_logs
        FOR VALUES FROM ('2020-01-01') TO ('2030-01-01');
        """
    )
    # BRIN for time-range scans (cheap, ideal for append-only monotonic ts).
    op.execute("CREATE INDEX ix_execution_logs_ts_brin ON execution_logs USING BRIN (ts);")
    # Btree for the dominant "all logs for run X" access pattern — BRIN(ts)
    # alone answers that poorly.
    op.execute(
        "CREATE INDEX ix_execution_logs_tenant_run_ts "
        "ON execution_logs (tenant_id, run_id, ts);"
    )

    # ------------------------------------------------------------------
    # 5. Row-Level Security. ENABLE lets the owner opt in; FORCE makes it
    #    apply to the owner too (owner-bypass is the default otherwise).
    #    Superusers bypass regardless of FORCE — this is why the app runtime
    #    connects as flowforge_app (a plain, non-superuser grantee), not the
    #    owner/superuser role these migrations run as.
    #
    #    Policy uses the two-arg current_setting(..., true): if app.tenant_id
    #    was never SET LOCAL for the transaction, this returns NULL instead of
    #    raising, so tenant_id = NULL matches nothing — fail CLOSED (zero rows),
    #    not an error and not an open table.
    # ------------------------------------------------------------------
    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);
            """
        )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS execution_logs CASCADE;")
    op.execute("DROP TABLE IF EXISTS run_steps CASCADE;")
    op.execute("DROP TABLE IF EXISTS runs CASCADE;")
    op.execute("DROP TABLE IF EXISTS workflow_versions CASCADE;")
    op.execute("DROP TABLE IF EXISTS workflows CASCADE;")
    op.execute("DROP TABLE IF EXISTS users CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenants CASCADE;")
    for enum_name in (
        "log_level",
        "step_status",
        "step_type",
        "trigger_type",
        "run_status",
        "user_role",
    ):
        op.execute(f"DROP TYPE IF EXISTS {enum_name};")
    op.execute("DROP ROLE IF EXISTS flowforge_app;")
