# Execution model: worker process + Postgres durable queue (no external broker)

**Status:** accepted

Workflow runs execute in a **dedicated worker process**, separate from the API. The API
enqueues a run by inserting a `pending` row; the worker claims runs with
`SELECT … FOR UPDATE SKIP LOCKED` and executes the DAG with `asyncio`. Step-status
transitions are streamed to the real-time layer via Postgres `LISTEN/NOTIFY`.

## Why

The spec grades system design and reliability, and warns against over-engineering on a
4-day budget. A separate worker gives durability (runs survive an API restart), isolation
(execution load doesn't compete with request handling), and a real horizontal-scaling
story (run N workers) — while **Postgres serves as both the queue and the pub/sub bus**,
so no Redis or Celery is added to the stack. `SKIP LOCKED` is a well-established,
race-free work-claiming pattern.

## Considered and rejected

- **In-process asyncio** (execute inside the API) — simplest, but a restart kills in-flight
  runs, execution competes with request handling, and there's no scaling story. Kept as the
  documented fallback if the schedule slips, since the API talks to the engine only through
  an `enqueue` interface, making the swap cheap.
- **Celery + Redis broker** — the conventional heavy answer; adds two infra components and
  config for value that `SKIP LOCKED` + `LISTEN/NOTIFY` already deliver at MVP scale.
  Recorded as the scale path if throughput outgrows a single Postgres.

## Consequences

- A worker crash mid-run must leave the run visibly `interrupted` (re-claimable), not stuck
  `running` forever — requires a claim heartbeat / lease or a startup sweep.
- SSE fan-out depends on `LISTEN/NOTIFY`; the API holds a listening connection per relevant
  channel.
- The API↔engine boundary is an `enqueue` contract, keeping in-process ↔ worker ↔ broker
  interchangeable.
