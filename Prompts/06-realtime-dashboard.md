# 06 — Real-Time Monitoring Dashboard

**Branch:** `feat/realtime-dashboard`
**Depends on:** 02 (NOTIFY/run_steps contract), 04 (workflow CRUD — **not** run-detail APIs, see below), 03 (auth)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## Goal

The React dashboard: live execution status, a visual DAG of any workflow, run history with
per-step logs/duration/outcome, and a 24h health panel — with client-side caching and
optimistic updates.

## Spec basis

Section C — live status via SSE (steps light up); visual DAG rendering; run history with
logs/duration/outcome per step; 24h health panel (active runs, success/failure rate, avg
execution time); client-side caching + optimistic UI.

## Reality check before building (read this first)

This branch is **backend-first, then frontend** — not "the frontend branch." Two things the
prompt used to assume are false:

1. **`web/` is still the bare branch-00 skeleton.** Only `react`/`react-dom` are installed —
   no Tailwind, no shadcn/ui, no TanStack Query, no React Flow/dagre, no OpenAPI→TS typegen
   wired. Step zero is scaffolding all of that, not "adding views." Budget real time for it.
2. **Branch 04 only built `GET /workflows/{id}/runs` (list).** There is no `GET /runs/{id}`,
   no per-step endpoint, no logs endpoint, no SSE endpoint, no health aggregate. Every one of
   these is new surface built in this branch, under real Postgres, before any React code:
   - `GET /runs/{id}` — single run detail
   - `GET /runs/{id}/steps` (or inline on the above) — per-step status/timing
   - `GET /runs/{id}/logs` — from `execution_logs`
   - `GET /runs/{id}/events` — SSE stream
   - `GET /runs` — tenant-wide, cursor-paginated (see run-history scope decision below)
   - health aggregate endpoint

## Frontend stack (locked)

Vite + React + TS · Tailwind + **shadcn/ui** · **TanStack Query** (REST cache + optimistic)
· **React Flow** (DAG viz) · SSE client via **`fetch` + `@microsoft/fetch-event-source`**
(see SSE auth decision below — native `EventSource` can't set an `Authorization` header, so
the original "native EventSource" lock is revised). TS types generated from FastAPI OpenAPI.

## Overall frontend architecture

High-level shape only — don't over-plan individual components before code, but this is the
skeleton every view hangs off of.

**Folder layout** (`web/src/`):
- `api/` — generated OpenAPI client + typed fetch wrapper (attaches `Authorization` header,
  handles 401 → redirect to login). One place all HTTP goes through.
- `hooks/` — TanStack Query hooks per resource (`useWorkflows`, `useRun`, `useRunEvents`,
  `useHealthSummary`), each wrapping `api/` calls. Views never call `api/` directly.
- `routes/` (or `pages/`) — one file per view, matching the 4 views below. Routing via
  whatever Vite-React-Router-equivalent is lightest to add (React Router is the default
  choice, not locked to anything fancier).
- `components/` — shared UI: shadcn primitives, the DAG canvas (React Flow wrapper), status
  badge/color mapping (single source of truth for the status vocabulary above — every view
  that colors a node or badge imports from here, not its own copy).
- `lib/` — SSE client (the `fetch-event-source` wrapper + reducer), query-key factory, auth
  context/provider.

**App shell** — a persistent layout (nav + tenant/user context in the header, from
`/auth/me`) wrapping all authenticated routes; unauthenticated routes (login) render outside
it. Auth state (access token, refresh-on-401) lives in one `AuthProvider`/context, consumed by
the `api/` fetch wrapper — not re-derived per view.

**Data flow, one direction:** REST (via TanStack Query, `hooks/`) is the source of truth for
anything not actively streaming; SSE (via `lib/`) only overlays live per-step/run status on
top of data TanStack Query already fetched. A view never has two independent sources for the
same field — e.g. a run's terminal status comes from the SSE stream's run-level event
invalidating the TanStack Query cache, not from both a poll and a stream racing each other.

**Error/loading convention** — one shared pattern reused across all 4 views: TanStack Query's
`isLoading`/`isError` gates a shared `<Skeleton>`/`<ErrorState>` pair; don't hand-roll
per-view spinners. SSE connection failures surface as a small inline banner on the live-run
view (not a full-page error) since the underlying REST data is still valid without the stream.

**Scope note:** this section describes shape, not a component inventory — resolve concrete
component boundaries during the build, not in this prompt.

## Overall component architecture (shadcn/ui)

Verified against the live `@shadcn` registry (`npx shadcn@latest add ...` confirmed working for
every item below — not guessed from memory). Install as one batch during scaffolding:

```
npx shadcn@latest add table card badge sidebar tabs skeleton chart sheet sonner
```

Mapping to the 4 views:

- **App shell** — `sidebar` (nav: workflow list, run history, health panel; user/tenant info
  in the footer slot, sourced from `/auth/me`). Reference block `dashboard-01` (sidebar +
  charts + data table) is a good structural reference for the shell + health panel + history
  table combination, but pull only the primitives, not the whole block — it drags in
  `@dnd-kit/*` and `@tabler/icons-react` for drag-and-drop reordering this app doesn't need.
- **Workflow list + detail** — `table` for the paginated list; `card` wrapping the React Flow
  canvas on the detail view (not a shadcn concern itself — RF renders inside a plain
  `card`/div); `skeleton` for the loading state before the first page of data arrives.
- **Live run view** — `card` for the per-run header (status, trigger type, timing); `badge`
  for the run-level status pill and per-step status labels (color-mapped from the single status
  vocabulary source in `components/`, per the architecture note above); `sheet` as the
  drill-in panel for a step's logs (slides in from the side without leaving the DAG view —
  cheaper than a full route change for something the user pops in and out of repeatedly
  while watching a live run).
- **Run history** — `table` (cursor-paginated), `tabs` for the status/trigger filter switch,
  `badge` per row for status, `sheet` again for the per-step-log drill-in (same component,
  reused rather than duplicated between live view and history).
- **Health panel** — `card` stat tiles (active runs, success/failure rate, avg duration);
  `chart` (the shadcn chart primitive, built on Recharts) for the 24h trend if a visual trend
  is wanted beyond flat stat numbers — optional, the DoD only requires the three numbers,
  don't treat the chart as required scope.
- **Cross-cutting** — `sonner` for toast notifications (SSE reconnect failures beyond the
  inline banner, mutation errors on trigger/rollback); `skeleton` reused everywhere per the
  shared error/loading convention above, not re-implemented per view.

**Not pulled in:** no `dialog`/modal-heavy flow (this app is read/monitor-heavy, not
form-heavy — the one write action, triggering a run, is a single button + optimistic
`badge` update, not a modal); no `form` primitive needed for this branch (no DAG-editing UI,
per the scope cut above).

## Decisions (locked)

**Route shape — top-level `/runs/{id}`, not nested.** Introduce `/runs/{id}`,
`/runs/{id}/steps`, `/runs/{id}/logs`, `/runs/{id}/events` as first-class resources (not
`/workflows/{workflow_id}/runs/{run_id}/...`). A run's identity doesn't depend on knowing its
parent workflow in these contexts (deep-linking a live run, history across workflows), and it
matches the "run history is tenant-wide" decision below. Every one of these still resolves
tenant scope from the JWT via `tenant_scoped_session`/`get_tenant_db`, exactly like existing
routes — a run belonging to another tenant is invisible (404), never 403.

**Run history is tenant-wide, not per-workflow.** View 3 needs `GET /runs` — cursor-paginated
`(created_at DESC, id DESC)`, same keyset helper as branch 04's workflow list — filterable by
`status`/`trigger_type`/date range, tenant-scoped. `GET /workflows/{id}/runs` (branch 04)
still exists for the workflow-detail context; this is additive.

**SSE — snapshot-then-deltas, no event replay log.** `GET /runs/{id}/events` (JWT-scoped,
tenant-filtered): on connect, first establish the `LISTEN` (buffering any events that arrive
before the snapshot is read), *then* read the current-state snapshot from `run_steps`, *then*
flush the buffered events on top of it. This ordering avoids the drop-in-the-gap race. For any
step already in a terminal status in the snapshot, the snapshot wins over a buffered
non-terminal event for that same step (prevents a stale "running" from visually regressing a
"succeeded" node).

There is **no per-channel replay log** — Postgres `NOTIFY` is fire-and-forget. `Last-Event-ID`
is therefore not meaningful here; drop it from the design. Reconnect (network drop, tab
refocus, whatever) is handled the same way as initial connect: re-run the
LISTEN-then-snapshot-then-flush sequence. `run_steps` (a durable table) is the recovery
mechanism, not a replay buffer — don't build an event store to support this.

**LISTEN needs a dedicated connection, not the SQLAlchemy pool.** A multi-minute SSE stream
holding a pooled connection open would exhaust the pool under a handful of concurrent viewers.
Use one raw `asyncpg` connection per stream (not through SQLAlchemy), opened on stream start
and released in a `finally` on disconnect. Cap concurrent streams (a simple in-process counter
is enough for this scale); document single-connection fan-out (one `LISTEN` shared across
subscribers via an in-process pub/sub) as the scale path — don't build it now.

**SSE auth — `fetch` + `fetch-event-source`, not raw `EventSource`.** Native `EventSource`
only takes a URL (no custom headers), which means the only way to authenticate it is a token
in the query string — logged in access logs and browser history. Use
`@microsoft/fetch-event-source` instead: sets a real `Authorization: Bearer <access_token>`
header, keeps auto-reconnect semantics, no token ever touches a URL, no new backend surface
(e.g. a stream-ticket table) needed. This revises the original "native EventSource" lock,
made before it was clear EventSource can't carry an auth header.

**DAG structure comes from `dag_definition`; run status is an overlay, not the source of
nodes.** A `pending` run has **zero `run_steps` rows** until the worker claims it and starts
inserting them (branch 02). Build the node/edge set from the triggered run's workflow-version
`dag_definition` (always present at trigger time) and overlay per-node color from `run_steps`
status as rows appear/update. This is what makes edge-case 1 (mid-run connect, or connecting
before the first step starts) fall out correctly instead of rendering a blank canvas.

**DAG node status vocabulary — full set, not a subset.** Color for all of:
`pending/running/succeeded/failed/skipped/timed_out` (`RunStep` vocabulary, branch 02). A
run-level-only status (`cancelled`/`interrupted`, branch 05 `Run` model) has no single-node
representation — surface it as a run-level banner/badge, not a node color.

**Health panel — plain composite index, 24h as a query predicate.** Index
`(tenant_id, status, started_at)` — **not** a partial index on
`started_at > now() - interval '24h'`, since `now()` is STABLE not IMMUTABLE and Postgres
rejects non-immutable predicates in a partial index. The 24h window is a normal `WHERE`
clause using the plain composite index. **Second EXPLAIN candidate** (first was branch 01's
run-history query) — capture it. Materialized-view rollup documented as the scale path if this
aggregate gets expensive.

**Caching/optimistic — TanStack Query** owns REST lists/history; optimistic run creation
(trigger → run shows `pending` instantly, reconciled on server confirm). SSE owns live
per-step state; TanStack Query cache is invalidated/updated when the SSE stream reports a
terminal run status, not polled.

## Views to build

1. **Workflow list + detail** — list (paginated), detail shows the DAG (React Flow) of the
   current version.
2. **Live run view** — the DAG lights up step-by-step via SSE; per-step status + timing.
3. **Run history** — shadcn `<Table>`, cursor-paginated over `GET /runs` (tenant-wide), filter
   by status/trigger/date; drill into a run → per-step logs (from `execution_logs`), duration,
   outcome.
4. **Health panel** — shadcn `<Card>` stat tiles: active runs, 24h success/failure rate,
   avg execution time.

## Scope — build / stub / cut

**Build now:** `web/` scaffolding (Tailwind, shadcn/ui, TanStack Query, React Flow, dagre,
OpenAPI→TS typegen); the new backend endpoints (`/runs/{id}`, `/runs/{id}/steps`,
`/runs/{id}/logs`, `/runs/{id}/events`, `/runs`, health aggregate); the four views; SSE client
with reconnect; React Flow status nodes; TanStack Query cache + one optimistic mutation; login
screen wired to branch 03.

**Stub with comment:** log virtualization for very long logs (`# TODO: virtualize`); dark
mode beyond shadcn default; per-user dashboard prefs.

**Cut / out-of-scope (state in PR):** editing DAGs visually in the UI (drag-to-build);
multi-run comparison views; export/reporting.

## The 3 nastiest edge cases for *this* slice

1. **Connect mid-run / reconnect** — user opens a run already 70% done, or the SSE drops.
   LISTEN-then-snapshot-then-flush must show correct current state, not a blank DAG waiting
   for the next event. Test snapshot on connect + reconnect after a mid-stream drop.
2. **Cross-tenant stream access** — user tries to open `GET /runs/{id}/events` for another
   tenant's run id. Verify the run resolves under `tenant_scoped_session(principal.tenant_id)`
   before opening the stream; if it doesn't resolve, 404 (never 403) — same convention as
   every other resource in the app.
3. **Event storm / fan-out** — a workflow with many parallel steps emits a burst of updates.
   UI must batch/coalesce renders (React Flow) and not thrash; server must not open an
   unbounded `LISTEN` connection per client — cap concurrent streams and guarantee the
   dedicated asyncpg connection is released on disconnect (`finally`, plus a check for
   client-disconnect on the ASGI request).

## Tests required

- API-level E2E (section F's required full-workflow test): `POST` trigger → poll
  `GET /runs/{id}` to a terminal state → assert per-step outcomes via `GET /runs/{id}/steps`
  and `GET /runs/{id}/logs`. This is the durable proof — keep it at the API layer via httpx,
  not dependent on a browser.
- SSE integration test via httpx's streaming client (`client.stream(...)`): assert the
  snapshot arrives on connect; drive a real step (or emit the NOTIFY directly) and assert one
  delta arrives after it.
- Cross-tenant stream returns 404.
- Health-panel query EXPLAIN captured (composite index, not partial).
- Frontend: a component/unit test on the SSE client's reducer (snapshot → delta → node
  recolor) as the closest automated proxy for "does the DAG actually light up," since a full
  browser E2E isn't part of this stack.

## Frontend verifiability — say the quiet part in the PR

This is the first branch that lives or dies in a browser. `tsc`/`vite build` prove the code
compiles, not that the DAG renders or the SSE stream actually recolors nodes. Per standing
practice: drive the four views in a real browser against the running stack (`docker compose
up`, trigger a workflow, watch it) before calling this done. If browser verification is
skipped or partial for any view, say so explicitly in the PR description — don't imply
end-to-end confidence the testing didn't establish.

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Performance** (event coalescing, SSE
connection cleanup, dedicated-connection cap), **Security** (SSE tenant-scoped, access token
in `Authorization` header not URL), **Contracts** (consumes branch 02's exact `pg_notify`
channel `run_{run_id.hex}` — hex, no dashes — and its two payload shapes: step-level
`{run_id, step_key, status}` vs. run-level terminal `{run_id, run_status}`, distinguished by
which keys are present — don't diverge). **Scope sanity:** don't build a visual DAG editor.

## Definition of done

- `web/` scaffolded with the full locked stack; typegen wired.
- New backend endpoints (`/runs/{id}`, `/runs/{id}/steps`, `/runs/{id}/logs`,
  `/runs/{id}/events`, `/runs`, health aggregate) built and tested under real Postgres.
- DAG lights up live; reconnect/mid-run shows correct state; DAG nodes render from
  `dag_definition` even before any `run_steps` rows exist.
- Run history + per-step logs + 24h health panel all render real data.
- Optimistic trigger + client caching work; API-level E2E test passes; SSE is tenant-scoped
  (404 cross-tenant) and authenticated via header, not URL.
- Browser verification done and its actual scope stated honestly in the PR.
- New doc: `docs/realtime.md` with the LISTEN-then-snapshot-then-flush sequence diagram,
  matching the exact NOTIFY contract in `docs/engine.md`.

---

### Prompt engineering notes (section G evidence)

- **The hardest real-time bug (mid-run connect / reconnect) is made the primary edge case**,
  driving the LISTEN-before-snapshot design instead of a naive "stream events only" approach
  that shows blank state on reconnect or drops events in the connect race.
- **Security parity is stated for SSE** ("tenant-scoped like every query, 404 not 403") because
  streaming endpoints are a commonly-forgotten isolation hole.
- **The frontend contract is pinned to branch 02's exact payload shapes** (including the
  `run_id.hex` channel-naming detail) so the UI can't invent its own status vocabulary or
  silently diverge from what the worker actually emits.
- **Scope fences cut the visual DAG editor** — the most tempting gold-plating in this section.
- **The original "native EventSource" and "Last-Event-ID" locks are revised** here based on
  two facts discovered during review: EventSource cannot set an `Authorization` header, and
  there is no NOTIFY replay log to resume from — both were aspirational rather than
  implementable as originally written.
- **The "depends on 04" line is corrected** — 04 shipped workflow CRUD and run *creation*, not
  run-detail/read APIs; this branch is honest that it's building substantial new backend
  surface, not just a frontend layer on top of existing endpoints.
