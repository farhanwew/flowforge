-- FlowForge D1 (SQLite) initial schema
-- Ported from PostgreSQL migrations 0001..0009.
--
-- Conventions:
-- - All primary keys and foreign keys are UUID strings (TEXT).
-- - All timestamps are ISO-8601 UTC strings with microsecond precision
--   (YYYY-MM-DDTHH:MM:SS.ffffffZ) so lexicographical ordering matches
--   chronological ordering exactly.
-- - JSON columns (dag_definition, trigger_payload, output, metadata) are stored
--   as JSON-encoded TEXT.
-- - Booleans are INTEGER (0 = false, 1 = true).
-- - Tenant isolation is enforced at the application layer via TenantDB
--   (every query filters by tenant_id derived solely from the verified JWT).

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, email)
);
CREATE INDEX IF NOT EXISTS ix_users_tenant_id ON users (tenant_id);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_refresh_tokens_user_id ON refresh_tokens (user_id);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    current_version_id TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    lock_version INTEGER NOT NULL DEFAULT 1,
    webhook_token TEXT UNIQUE,
    webhook_secret TEXT
);
CREATE INDEX IF NOT EXISTS ix_workflows_tenant_created ON workflows (tenant_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS ix_workflows_webhook_token ON workflows (webhook_token);

CREATE TABLE IF NOT EXISTS workflow_versions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL,
    dag_definition TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    source_version_id TEXT REFERENCES workflow_versions(id),
    created_at TEXT NOT NULL,
    UNIQUE (workflow_id, version_number)
);
CREATE INDEX IF NOT EXISTS ix_workflow_versions_tenant_workflow ON workflow_versions (tenant_id, workflow_id, version_number DESC);

CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    cron_expr TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    active INTEGER NOT NULL DEFAULT 1,
    last_fired_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_schedules_tenant_workflow ON schedules (tenant_id, workflow_id);
CREATE INDEX IF NOT EXISTS ix_schedules_active ON schedules (active);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE RESTRICT,
    workflow_version_id TEXT NOT NULL REFERENCES workflow_versions(id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled', 'interrupted')),
    trigger_type TEXT NOT NULL CHECK (trigger_type IN ('manual', 'schedule', 'webhook')),
    trigger_payload TEXT,
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    locked_at TEXT,
    heartbeat_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_runs_tenant_workflow_started ON runs (tenant_id, workflow_id, started_at DESC);
CREATE INDEX IF NOT EXISTS ix_runs_tenant_created ON runs (tenant_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS ix_runs_status_created ON runs (status, created_at ASC);

CREATE TABLE IF NOT EXISTS run_steps (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    step_key TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('http', 'script', 'delay', 'conditional')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'skipped', 'timed_out')),
    attempts INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    finished_at TEXT,
    output TEXT,
    error TEXT,
    UNIQUE (run_id, step_key)
);
CREATE INDEX IF NOT EXISTS ix_run_steps_run_id ON run_steps (run_id);

CREATE TABLE IF NOT EXISTS execution_logs (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    step_key TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('debug', 'info', 'warning', 'error')),
    message TEXT NOT NULL,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS ix_execution_logs_tenant_run_ts ON execution_logs (tenant_id, run_id, ts DESC, id DESC);
