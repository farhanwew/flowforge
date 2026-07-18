# 19 — Tenant-wide Realtime Lists

**Branch:** `feat/tenant-activity-sse` (branched off `feat/list-pagination-row-actions`, not
`main` — rebase onto `main` once that branch merges separately)
**Depends on:** 06 (realtime dashboard — per-run SSE, `app/runs/sse.py`, `useRunEvents.ts`),
18 (pagination/row-actions — `HealthPanelPage.tsx`/`RunHistoryPage.tsx` as they exist post-18)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [docs/realtime.md](../docs/realtime.md)

## What

`LiveRunPage.tsx` already gets true realtime updates via per-run SSE (`useRunEvents.ts`,
channel `run_{run_id.hex}`). `HealthPanelPage.tsx` (30s poll) and `RunHistoryPage.tsx` (no
refetch at all) don't — a run started elsewhere doesn't appear as a new row, and a
`running` → terminal status transition doesn't update until the user manually navigates away
and back. This closes that gap with the same SSE architecture, extended tenant-wide.

## Decisions (locked)

1. **Second channel, not reusing the per-run one.** New channel `tenant_{tenant_id.hex}_activity`,
   separate from the existing `run_{run_id.hex}` per-run channel — different consumers, different
   volume characteristics (see next point).
2. **One NOTIFY per run-lifecycle transition, not per step.** Fired at exactly three points:
   run created (`enqueue_run`), claimed→running (`claim_pending_run`), finalized
   (`_finalize_run`). A 20-step run still only fires 3 tenant-wide notifies — keeps list-view
   invalidation cheap and avoids a per-step invalidation storm on views that don't need
   step-level granularity.
3. **Signal-only payload, no data.** The NOTIFY payload carries nothing — on receipt the
   frontend just invalidates the relevant React Query keys and lets the existing GET hooks
   refetch. No snapshot/delta reducer duplicated from the per-run stream — these list views
   already know how to fetch their own data; the per-run reducer's complexity solves a problem
   (partial step-level UI state) these views don't have.
4. **SSE, not shorter polling.** Considered cutting `refetchInterval` further instead of adding
   a new stream. Rejected: the user wants no visible lag, and the SSE plumbing to do this
   properly already exists and is proven (`app/runs/sse.py`) — reusing it is less total code
   than re-tuning polling intervals across three call sites while still not being instant.
5. **Route registered before `GET /runs/{run_id}`.** Same ordering gotcha `health_summary`
   already works around — `{run_id}: uuid.UUID` would otherwise 422 trying to parse the literal
   path segment `"events"` as a UUID.

## Implementation

### Backend

| File | What |
|------|------|
| `app/workflows/enqueue.py` | `pg_notify` on the tenant channel right after the run row is created — single choke point, covers manual/webhook/scheduled triggers alike |
| `app/worker/claim.py` | `claim_pending_run`'s UPDATE gains `RETURNING tenant_id`; notify right after |
| `app/worker/runner.py` | `_finalize_run` gains a `tenant_id` param (already known in its caller); notify alongside the existing per-run notify |
| `app/runs/sse.py` | `stream_tenant_activity()` — same raw-asyncpg LISTEN pattern as `stream_run_events`, no snapshot step, shares `_active_streams`/`check_stream_capacity` |
| `app/runs/router.py` | `GET /runs/events` (tenant-wide), `Permission.WORKFLOW_READ`, registered before `GET /runs/{run_id}` |

### Frontend

| File | What |
|------|------|
| `web/src/lib/useTenantActivity.ts` | Trimmed `useRunEvents.ts` — same `fetchEventSource` + Bearer-header + abort-on-unmount shell, but `onmessage` just invalidates `["runs"]` (exact: false), `queryKeys.healthSummary()`, `["schedules-upcoming"]` (exact: false) instead of feeding a reducer |
| `web/src/routes/HealthPanelPage.tsx` | Calls `useTenantActivity()` |
| `web/src/routes/RunHistoryPage.tsx` | Calls `useTenantActivity()` |

`LiveRunPage.tsx` / `useRunEvents.ts` / the per-run channel are untouched.

## Tests required

- [ ] Backend integration: `GET /runs/events` — bounded read (same `asyncio.wait_for` guard
      `test_sse_snapshot_on_connect_then_one_delta` uses), assert an event arrives after
      triggering a run concurrently via the REST endpoint
- [ ] Existing `test_runs_integration.py`/scheduler/claim tests still pass with the added
      `RETURNING tenant_id` / extra `pg_notify` calls

## Verification

- [ ] `uv run pytest -q`, `npm run typecheck`, `npm run test -- --run`, `npm run build`
- [ ] Manual: Health Panel + Run History open in one tab, trigger a run from another
      tab/curl, confirm both views update within ~1s with no manual refresh, and the row's
      status flips live from `running` to terminal
