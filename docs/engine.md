# DAG Execution Engine

The core of section A: parse → validate → execute a workflow DAG, with a
separate worker process that claims runs from Postgres and streams status
back via `pg_notify`. See [`Prompts/02-dag-engine.md`](../Prompts/02-dag-engine.md)
for the full design rationale and the edge cases this was built against.

## Run / step lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: run enqueued
    pending --> running: worker claims (admin connection)
    running --> succeeded: all steps succeeded
    running --> failed: a step exhausted retries
    running --> timed_out: global workflow timeout fired
    running --> interrupted: worker died (stale heartbeat, swept)
    succeeded --> [*]
    failed --> [*]
    timed_out --> [*]
    interrupted --> [*]

    note right of interrupted
        Detected + marked by the periodic sweep.
        Full mid-DAG resume is out of scope for
        the MVP — see Prompts/02-dag-engine.md.
    end note
```

Per-step status follows the same shape, plus `skipped` — reachable two ways:
a conditional step didn't take the branch containing this step, **or** a
sibling step's failure triggered the cancel-on-failure policy before this
step got a chance to start. Both are recorded as `skipped`; the `error`
column on `run_steps` disambiguates which reason applied.

## Claim → execute → notify flow

```mermaid
sequenceDiagram
    participant API as FastAPI (enqueue)
    participant DB as Postgres
    participant Worker as Worker process
    participant Dash as Dashboard (future, branch 06)

    API->>DB: INSERT runs (status='pending')

    loop poll
        Worker->>DB: SELECT ... FOR UPDATE SKIP LOCKED<br/>(admin connection — sees ALL tenants)
        DB-->>Worker: claimed run_id
        Worker->>DB: UPDATE runs SET status='running',<br/>locked_at, heartbeat_at (admin connection)
    end

    Worker->>DB: SELECT dag_definition FROM workflow_versions
    Worker->>DB: INSERT run_steps (status='pending') x N<br/>(tenant_scoped_session — RLS-correct)

    par dependency-driven execution
        Worker->>Worker: execute_dag() — one asyncio.Task per step,<br/>each awaits only its own predecessors
    end

    loop per step, the MOMENT its final status is known
        Worker->>DB: UPDATE run_steps SET status, output, error<br/>(tenant_scoped_session)
        Worker->>DB: SELECT pg_notify('run_<id>', payload)
        DB-->>Dash: LISTEN/NOTIFY delivers the payload
    end

    Worker->>DB: UPDATE runs SET status=<final>, finished_at<br/>(admin connection)
    Worker->>DB: SELECT pg_notify('run_<id>', run_status payload)

    loop every 30s
        Worker->>DB: sweep stale heartbeats -> 'interrupted'
    end
```

## Why claim uses the admin connection but execution doesn't

The worker has no per-request tenant context — it must find pending runs
**across all tenants**. Branch 01's RLS design fails *closed*: a
`flowforge_app` connection with no `app.tenant_id` set sees zero rows. If
the claim query ran as `flowforge_app`, the worker would silently never
claim anything. So claiming runs on the **admin/owner connection**
(superusers bypass RLS unconditionally). Once a run is claimed and its
`tenant_id` is known, every subsequent `run_steps`/`execution_logs` write —
the busiest write path in the system — drops into a `tenant_scoped_session`,
staying under RLS with the correct tenant rather than running the whole
engine as superuser with the safety net off.

## Why `pg_notify()`, not `NOTIFY`

`NOTIFY channel, 'payload'` is a Postgres utility statement and rejects bind
parameters over the extended query protocol — the same class of bug as
branch 01's `SET LOCAL app.tenant_id = $1`. `pg_notify(channel, payload)` is
a normal function call and accepts them. Payloads stay tiny (run id, step
key, status) — Postgres caps `NOTIFY` payloads at 8000 bytes, so log lines
and step output are never pushed through it; the dashboard reads those from
`run_steps`/`execution_logs` directly.
