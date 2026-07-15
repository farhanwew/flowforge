# Data Model

Relational schema for FlowForge — tenants, users, versioned workflow
definitions, run records, and per-step execution state. `execution_logs` is
the separate high-volume store (see below).

## Entity-relationship diagram

```mermaid
erDiagram
    TENANTS ||--o{ USERS : "has"
    TENANTS ||--o{ WORKFLOWS : "owns"
    TENANTS ||--o{ WORKFLOW_VERSIONS : "owns"
    TENANTS ||--o{ RUNS : "owns"
    TENANTS ||--o{ RUN_STEPS : "owns"
    TENANTS ||--o{ EXECUTION_LOGS : "owns"

    USERS ||--o{ WORKFLOWS : "created_by"
    USERS ||--o{ WORKFLOW_VERSIONS : "created_by"

    WORKFLOWS ||--o{ WORKFLOW_VERSIONS : "has versions"
    WORKFLOWS ||--o| WORKFLOW_VERSIONS : "current_version_id"
    WORKFLOWS ||--o{ RUNS : "triggers"

    WORKFLOW_VERSIONS ||--o{ WORKFLOW_VERSIONS : "source_version_id (rollback)"
    WORKFLOW_VERSIONS ||--o{ RUNS : "pinned by"

    RUNS ||--o{ RUN_STEPS : "has steps"
    RUNS ||--o{ EXECUTION_LOGS : "produces logs"

    TENANTS {
        uuid id PK
        varchar name
        varchar slug UK
        timestamptz created_at
    }

    USERS {
        uuid id PK
        uuid tenant_id FK
        varchar email
        varchar password_hash
        enum role "admin|editor|viewer"
        timestamptz created_at
    }

    WORKFLOWS {
        uuid id PK
        uuid tenant_id FK
        varchar name
        text description
        uuid current_version_id FK
        uuid created_by FK
        boolean is_active
        timestamptz deleted_at "soft delete"
        timestamptz created_at
        timestamptz updated_at
    }

    WORKFLOW_VERSIONS {
        uuid id PK
        uuid tenant_id FK
        uuid workflow_id FK
        int version_number "monotonic, unique per workflow"
        jsonb dag_definition "immutable"
        uuid created_by FK
        uuid source_version_id FK "set on rollback"
        timestamptz created_at
    }

    RUNS {
        uuid id PK
        uuid tenant_id FK
        uuid workflow_id FK
        uuid workflow_version_id FK "pinned at trigger time"
        enum status "pending|running|succeeded|failed|timed_out|cancelled"
        enum trigger_type "manual|schedule|webhook"
        timestamptz started_at
        timestamptz finished_at
        text error
        timestamptz created_at
    }

    RUN_STEPS {
        uuid id PK
        uuid tenant_id FK
        uuid run_id FK
        varchar step_key "unique per run"
        enum type "http|script|delay|conditional"
        enum status "pending|running|succeeded|failed|skipped|timed_out"
        int attempts
        timestamptz started_at
        timestamptz finished_at
        jsonb output
        text error
    }

    EXECUTION_LOGS {
        uuid id PK
        timestamptz ts PK "partition key"
        uuid tenant_id
        uuid run_id FK
        text step_key
        enum level "debug|info|warning|error"
        text message
    }
```

## Notes that don't fit in a diagram

- **Row-Level Security** is enforced on every table above except `TENANTS`
  (which *is* the isolation boundary, not a tenant-owned resource) — see
  [ADR 0001](../docs/adr/0001-tenant-isolation.md) and
  `migrations/versions/0001_initial_schema.py`.
- **`WORKFLOW_VERSIONS` is immutable.** Rollback is copy-forward: rolling back
  to an old version creates a *new* version copying its `dag_definition`, with
  `source_version_id` pointing at the version rolled back to.
  `version_number` only ever increases.
- **`EXECUTION_LOGS` is range-partitioned by `ts`** at the Postgres level
  (append-only, high-volume) — a separate physical strategy from the
  low-volume metadata tables above, justified in
  [`Prompts/01-data-layer.md`](../Prompts/01-data-layer.md). Its primary key
  is composite `(id, ts)`, not just `id`, because Postgres requires the
  partition column in every unique/primary key on a partitioned table.
- **All primary keys are UUID**, not sequential integers — defuses
  cross-tenant ID enumeration as an attack surface by construction (RLS
  blocks the read regardless, but this removes the guessing signal entirely).
