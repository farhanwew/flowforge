# Realtime Dashboard

The branch-06 backend surface (`/runs/*`) and the React dashboard that
consumes it: live execution status via SSE, DAG visualization, run history,
and a 24h health panel. See
[`Prompts/06-realtime-dashboard.md`](../Prompts/06-realtime-dashboard.md)
for the full design rationale and the edge cases this was built against.

## SSE: LISTEN-then-snapshot-then-flush

`GET /runs/{id}/events` streams a single run's live status. It does **not**
use `Last-Event-ID` / resume semantics — there is no replay log to resume
from. Postgres `NOTIFY` (the mechanism [`docs/engine.md`](./engine.md)
documents) is fire-and-forget: nothing durable records which notifications
were sent. `run_steps` (a normal, durable table) is the actual recovery
mechanism, so a reconnect just redoes the same sequence from scratch.

```mermaid
sequenceDiagram
    participant Client as Dashboard (SSE client)
    participant API as FastAPI (/runs/{id}/events)
    participant DB as Postgres

    Client->>API: GET /runs/{id}/events (Authorization: Bearer)
    API->>DB: tenant_scoped_session: SELECT runs WHERE id=?
    Note over API,DB: 404 here if invisible under RLS -- the raw stream<br/>connection below is never opened for another tenant's run

    API->>DB: asyncpg.connect() (dedicated, outside the SQLAlchemy pool)
    API->>DB: LISTEN "run_<id.hex>"
    Note over API: buffering: any NOTIFY landing right now<br/>is queued, not lost

    API->>DB: tenant_scoped_session: SELECT run + run_steps (the snapshot)
    API-->>Client: event: snapshot\ndata: {run_status, steps: [...]}

    API->>API: flush anything the LISTEN buffered<br/>during the snapshot read
    loop for each buffered/live event
        API-->>Client: event: delta\ndata: {step_key, status} or {run_status}
    end

    DB-->>API: NOTIFY run_<id.hex> (worker writes a step result)
    API-->>Client: event: delta\ndata: {run_id, step_key, status}

    DB-->>API: NOTIFY run_<id.hex> (worker finalizes the run)
    API-->>Client: event: delta\ndata: {run_id, run_status}
    API->>DB: close asyncpg connection (stream ends -- terminal state reached)
```

**Why LISTEN before the snapshot, not after:** snapshotting first and then
starting to `LISTEN` leaves a gap where a `NOTIFY` fired in between is
silently dropped. Listening first (buffering into a queue) and reading the
snapshot second means nothing in that gap is lost — it's replayed right
after the snapshot instead. If a buffered event would regress an
already-terminal step in the snapshot (e.g. a stale "running" arriving after
the snapshot already shows "succeeded"), the snapshot wins.

**Why a dedicated `asyncpg` connection, not the SQLAlchemy pool:** a
multi-minute stream holding a pooled connection open would exhaust the pool
after a handful of concurrent viewers. One raw connection per stream is
opened on connect and released in `finally` — including on client disconnect
(`request.is_disconnected()` is checked on every idle-loop tick) — with an
in-process cap (`_MAX_CONCURRENT_STREAMS`) on total concurrent streams. This
is single-instance-only, the same caveat as the branch-04 rate limiter; a
multi-replica deployment would need a shared LISTEN fan-out instead of one
raw connection per browser tab.

**Why tenant scope is checked before the raw connection opens:** the raw
`asyncpg` connection bypasses RLS entirely (it isn't a `tenant_scoped_session`
at all). The 404 check runs first, on the normal RLS-scoped session, so a
cross-tenant run id never gets far enough to open a stream — see edge case 2
below.

## SSE auth: header, not URL

Native `EventSource` can only take a URL — there's no way to set an
`Authorization` header on it — which would force the access token into the
query string (browser history, server access logs, referrer leaks). The
client instead uses [`@microsoft/fetch-event-source`](https://github.com/Azic/fetch-event-source),
which sets a real `Authorization: Bearer <token>` header and keeps
`EventSource`-style auto-reconnect. This revises the prompt's original
"native EventSource" lock, made before it was clear `EventSource` can't
carry an auth header at all.

## DAG structure vs. live overlay

A `pending` run has **zero `run_steps` rows** until the worker claims it and
starts inserting them ([`docs/engine.md`](./engine.md)). If the dashboard
built its node/edge set from `run_steps`, a just-triggered run would render
a blank canvas until the first step starts. Instead: the node/edge set comes
from the triggering workflow version's `dag_definition` (`RunDetailOut`,
always present at trigger time — see `app/runs/schemas.py`), and per-node
color is an **overlay** from `run_steps` / the SSE stream, applied on top.
This is also what makes edge case 1 (connecting mid-run, or before the first
step starts) fall out correctly instead of needing special-case code.

## The 3 edge cases this was built against

1. **Connect mid-run / reconnect** — snapshot-then-delta (above) shows
   correct current state immediately; DAG-from-`dag_definition` means even a
   connection *before* any step starts still renders the full graph, just
   all-pending. Covered by `test_sse_snapshot_on_connect_then_one_delta`.
2. **Cross-tenant stream access** — the run is resolved under
   `tenant_scoped_session` before the RLS-bypassing raw connection ever
   opens; invisible under RLS means 404, same convention as every other
   resource, never 403. Covered by
   `test_cross_tenant_run_access_returns_404_not_403`.
3. **Event storm / fan-out** — server-side: dedicated connection per stream,
   capped and released on disconnect (above). Client-side: React state
   updates are batched by React itself per SSE message; no additional
   coalescing was needed at this data volume.

## Query optimization: two EXPLAIN results, one positive and one negative

### `GET /runs` (tenant-wide history) — index helps, ~180x

New tenant-wide history (distinct from the existing per-workflow
`GET /workflows/{id}/runs`) needed its own keyset index:
`ix_runs_tenant_created (tenant_id, created_at, id)` — same shape as the
existing `ix_runs_tenant_workflow_created`, minus the `workflow_id` equality
filter this endpoint doesn't have.

Seeded 50,000 synthetic `runs` rows across 5 workflows for one tenant:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, created_at FROM runs
WHERE tenant_id = :tid
ORDER BY created_at DESC, id DESC
LIMIT 21;
```

Before (no index) — sequential scan + sort:

```
Limit  (cost=2688.13..2688.18 rows=21 width=24) (actual time=17.013..17.018 rows=21 loops=1)
  Buffers: shared hit=715
  ->  Sort  (cost=2688.13..2813.12 rows=49999 width=24) (actual time=17.011..17.014 rows=21 loops=1)
        Sort Key: created_at DESC, id DESC
        Sort Method: top-N heapsort  Memory: 27kB
        ->  Seq Scan on runs  (cost=0.00..1340.08 rows=49999 width=24) (actual time=0.014..8.342 rows=50000 loops=1)
              Filter: (tenant_id = '...'::uuid)
              Buffers: shared hit=715
Execution Time: 17.073 ms
```

After (`ix_runs_tenant_created`) — backward index-only scan:

```
Limit  (cost=0.41..2.09 rows=21 width=24) (actual time=0.034..0.057 rows=21 loops=1)
  Buffers: shared hit=21 read=3
  ->  Index Only Scan Backward using ix_runs_tenant_created on runs  (cost=0.41..3982.51 rows=49998 width=24) (actual time=0.033..0.054 rows=21 loops=1)
        Index Cond: (tenant_id = '...'::uuid)
        Heap Fetches: 21
        Buffers: shared hit=21 read=3
Execution Time: 0.094 ms
```

**~180x faster (17.07ms → 0.09ms), ~30x fewer buffer reads (715 → 24).**
Same shape as [`docs/query-optimization.md`](./query-optimization.md)'s
run-history proof — the planner walks the index backward and stops after 21
rows instead of reading and sorting the whole table.

### 24h health aggregate — an index was tested and deliberately NOT added

The health endpoint (`GET /runs/health/summary`) was designed with a
`(tenant_id, status, started_at)` composite index in mind — the natural
instinct for "recent, status-filtered" queries. It was built, EXPLAIN-tested,
and then **removed from the migration** because it never changed the plan:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    count(*) FILTER (WHERE status IN ('pending', 'running')) AS active_runs,
    count(*) FILTER (WHERE status = 'succeeded' AND started_at > now() - interval '24 hours') AS succeeded_24h,
    count(*) FILTER (WHERE status = 'failed' AND started_at > now() - interval '24 hours') AS failed_24h,
    avg(EXTRACT(EPOCH FROM (finished_at - started_at))) FILTER (
        WHERE status = 'succeeded' AND started_at > now() - interval '24 hours'
    ) AS avg_duration_seconds_24h
FROM runs
WHERE tenant_id = :tid;
```

Without the index (seq scan, 50k synthetic rows, one tenant):

```
Aggregate  (cost=3796.98..3796.99 rows=1 width=56) (actual time=19.106..19.107 rows=1 loops=1)
  Buffers: shared hit=797
  ->  Seq Scan on runs  (cost=0.00..1422.08 rows=49998 width=20) (actual time=0.014..7.478 rows=50000 loops=1)
        Filter: (tenant_id = '...'::uuid)
Execution Time: 19.159 ms
```

With `(tenant_id, status, started_at)` added — **still a seq scan**:

```
Aggregate  (cost=3797.03..3797.04 rows=1 width=56) (actual time=33.542..33.543 rows=1 loops=1)
  Buffers: shared hit=797
  ->  Seq Scan on runs  (cost=0.00..1422.08 rows=49999 width=20) (actual time=0.014..12.188 rows=50000 loops=1)
        Filter: (tenant_id = '...'::uuid)
Execution Time: 33.590 ms
```

**Why:** `active_runs` must count pending/running rows of **any age** — a
stuck run from days ago still counts — so the query can only filter on
`tenant_id` up front; each metric's own 24h window lives inside its own
`FILTER (WHERE ...)` clause, not the outer `WHERE`. With the outer filter
that unselective (it matches ~100% of the tenant's rows), Postgres correctly
prefers a sequential scan at any real data volume — an index scan would
touch nearly the same page count via random I/O, which is *slower*, not
faster (33.59ms with the index vs. 19.16ms without, in this run — noise at
this row count, but never meaningfully better). The composite index would
only add write overhead with zero read benefit, so it isn't in
migration `0007`. If this aggregate gets expensive at real scale, the actual
fix is a materialized-view rollup (recomputed periodically), not an index —
the same "index vs. rollup" fork every "aggregate over unbounded history"
query eventually hits.

### "Recent runs" on the health panel (branch 08)

The health panel originally shipped as stat tiles only — no view of *what* is currently active,
just aggregate counts. [`Prompts/08-workflow-completeness.md`](../Prompts/08-workflow-completeness.md)
(item 11) added a short table underneath, reusing the existing `useRuns` hook with `limit: 8`
and no filters — no new endpoint, since `GET /runs` (tenant-wide, cursor-paginated) already
returns exactly this shape. Deliberately not wired to SSE/live-updating: it's a glance-level
"what's recent," not a second live dashboard: refreshes on normal query staleness like the rest
of the page.

## Frontend

Vite + React + TS · Tailwind v4 + shadcn/ui (`table`, `card`, `badge`,
`sidebar`, `tabs`, `skeleton`, `chart`, `sheet`, `sonner`) · TanStack Query ·
React Flow (`@xyflow/react`) + `dagre` auto-layout · `fetch-event-source` ·
TS types generated from a static `openapi.json`
(`backend/scripts/export_openapi.py`, not a live-server-dependent
generator — deterministic, CI-friendly).

Layer shape (`web/src/`): `api/` (typed fetch client + generated schema),
`hooks/` (TanStack Query per resource), `lib/` (the SSE reducer + client,
auth context, status color mapping, query-key factory), `routes/` (the 4
views), `components/` (shared UI incl. `DagCanvas`, `StatusBadge`,
`RunLogsSheet` — reused between the live-run view and history, not
duplicated). Full architecture rationale in
[`Prompts/06-realtime-dashboard.md`](../Prompts/06-realtime-dashboard.md).

The SSE reducer (`src/lib/run-events.ts`) is dependency-free — no React, no
fetch — specifically so it's unit-testable on its own
(`src/lib/run-events.test.ts`): snapshot replaces state wholesale, a
step-level delta recolors just that node while preserving its attempts
count, a run-level delta updates run status without touching steps, and a
snapshot with steps already in a terminal status renders full state
immediately rather than a blank canvas (edge case 1, client-side).

## Verification performed

`tsc -b`, `vite build`, and the vitest suite (`run-events.test.ts`) all
pass, which proves the code compiles and the SSE reducer's logic is correct
in isolation. **Correction (branch 07):** the web CI job originally only
ran `typecheck` + `build` -- `npm run test` (vitest) was never actually
wired into `.github/workflows/ci.yml`, so this branch's "vitest passes" was
true locally but not enforced by CI at the time it was written. Fixed in
branch 07; see `docs/ai-feature.md`.

A local Docker Desktop issue (engine process wedged after a disk-space
exhaustion incident, requiring a manual process-level fix) blocked bringing
up the full stack for most of this session. Once resolved, the full stack
(`docker compose up --build`) was brought up and driven end-to-end against
the real API — not mocks:

- Logged in as the seeded `admin@flowforge.test` user, got a real access token.
- Listed workflows, triggered a run (`POST /workflows/{id}/runs`), and
  confirmed `RunDetailOut.dag_definition` carries the full node/edge set
  (`fetch` → `wait`) immediately, before checking status.
- Fetched `/runs/{id}/steps`, `/runs/{id}/logs`, tenant-wide `/runs`, and
  `/runs/health/summary` — all returned correctly shaped data matching a
  real completed run.
- Triggered a second run and streamed `/runs/{id}/events` live with `curl
  -N`. The raw event sequence came back exactly as the client reducer
  expects: `event: snapshot` (`run_status: "pending"`, `steps: []` — worker
  hadn't claimed it yet) → `event: delta` ×2 (`step_key: "fetch"` then
  `"wait"`, each `status: "succeeded"`) → `event: delta`
  (`run_status: "succeeded"`, no `step_key`). This is a direct wire-level
  confirmation that `parseRunEvent`/`runEventsReducer`
  (`src/lib/run-events.ts`) parse the server's actual output correctly, not
  just a hand-constructed test fixture.

**Not verified:** actual DOM rendering — that `DagCanvas` really lays out
and recolors nodes on screen, that the sidebar nav/routing/login form work
by click, that the health panel's stat tiles render correctly. The wire
protocol and data layer are proven correct end-to-end; the render layer
(React Flow + dagre + Tailwind) was only verified by `vite build` succeeding
and manual code review, not by looking at a rendered page. This should be
eyeballed in a real browser as a follow-up before merge.
