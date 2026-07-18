# 04 — Workflow CRUD, Versioning, Pagination & Rate Limiting

**Branch:** `feat/workflow-crud`
**Depends on:** 03 (auth, RBAC, tenant context), 01 (workflows, workflow_versions, runs)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)
**Base branch:** `feat/api-auth`, not `main` — 03 is unmerged and this branch needs its
auth code. Keep this branch stacked; open its PR against `feat/api-auth` (or retarget to
`main` once 03 merges), don't rebase onto `main` prematurely.

## Goal

Full CRUD for workflows with immutable versioning + copy-forward rollback, plus
cursor-paginated / filtered list endpoints and per-tenant+user rate limiting. Every
endpoint is tenant-scoped and RBAC-gated.

## Spec basis

Section B — CRUD with versioning (rollback to previous definitions); pagination,
filtering, and rate limiting on all list endpoints.

## Decisions (locked)

**Pagination — cursor/keyset, with a real tiebreaker (resolve before coding):**
- `runs.started_at` is **nullable and non-unique** (pending runs have no `started_at`; two
  runs can share a timestamp) — a keyset cursor on `started_at` alone silently skips or
  duplicates rows, which is exactly the failure edge-case 3 exists to catch. Sort key is
  **`(created_at DESC, id DESC)`** instead — `created_at` is NOT NULL and monotonic, `id`
  is the unique tiebreaker. `GET /workflows` uses the same composite-cursor shape.
- The existing `ix_runs_tenant_workflow_started` index doesn't cover this sort key —
  migration 0005 (below) adds `(tenant_id, workflow_id, created_at, id)`. `EXPLAIN` the
  actual keyset query once written, same discipline as branch 01's query-optimization doc.

**Rate limiting** — token bucket keyed **per (tenant, user)**; in-memory for the MVP
single instance; `# TODO: shared store (Redis) for multi-instance` documented as scale path.
Implemented as a **FastAPI dependency downstream of `get_current_principal`**, not raw ASGI
middleware — it needs the authenticated principal to key the bucket, so it can't run before
the token is decoded. Limit is settings-configurable so the 429 test trips deterministically.
Returns `Retry-After`.

**Optimistic concurrency (new — migration 0005):**
- `workflows` gets a dedicated `lock_version` integer column (SQLAlchemy `version_id_col`)
  — not `updated_at` comparison (racier) and not `workflow_versions.version_number` (that's
  the *DAG* version, a different concept). `GET` returns `lock_version`; `PATCH` must echo
  it back in the request body; a mismatch → **409**, not a silent overwrite.

**Versioning/rollback (copy-forward, contract with 01):**
- Changing a workflow's DAG creates a **new immutable version** and advances
  `current_version_id`. DAG-change detection must **canonicalize** before comparing (hash
  or dict-equality on parsed JSON) so key-reordering in the request body doesn't mint a
  spurious version.
- `POST /workflows/{id}/rollback {target_version}` → new monotonic version copying the
  target's definition, `source_version_id` = target, re-points current.

**Filtering** — pydantic-validated against a **column whitelist** only (no raw field names
reach SQL).

**Soft delete is application-layer, not RLS:** RLS only scopes by tenant. Every read path
(`GET`, list, versions, runs, rollback target lookup) must explicitly filter
`deleted_at IS NULL` — easy to get on four endpoints and miss on the fifth.

**DELETE role policy:** Admin-only (destructive delete is the defensible default; Editors
create/edit but don't destroy).

**Session/connection:** every endpoint in this branch uses `get_tenant_db`
(`tenant_scoped_session`) — unlike branch 03's login/refresh, there's no bootstrap problem
here (auth already ran). Don't reach for `AdminSessionLocal`.

**Cross-tenant access (edge-case 1) returns 404, not 403:** a workflow id from another
tenant is simply invisible under RLS — the handler falls through its normal "not found"
path. Test asserts 404 specifically, so existence is never leaked.

## API surface

- `POST /workflows` (Editor+) — create workflow + v1.
- `GET /workflows` (Viewer+) — cursor-paginated, filter by name.
- `GET /workflows/{id}` (Viewer+) — current version + metadata.
- `PATCH /workflows/{id}` (Editor+) — metadata and/or DAG change → new version if DAG changed.
- `DELETE /workflows/{id}` (Admin, or Editor per your policy) — soft delete.
- `GET /workflows/{id}/versions` (Viewer+) — version history with `source_version_id`.
- `POST /workflows/{id}/rollback` (Editor+) — copy-forward rollback.
- `GET /workflows/{id}/runs` (Viewer+) — cursor-paginated run history, filter by
  status / trigger_type / date range.

## Scope — build / stub / cut

**Build now:** migration 0005 (`workflows.lock_version` + the
`(tenant_id, workflow_id, created_at, id)` index); all endpoints above; cursor pagination
helper (composite `created_at`/`id` keyset, testable standalone with no DB); rate-limit
dependency; DAG-change detection (canonicalized hash/deep-compare) that decides whether a
PATCH mints a version; DAG validation reuses the branch 02 `parse_and_validate()` on both
POST and PATCH (reject invalid DAGs with 422 before minting a version).

**Stub with comment:** soft-delete restore endpoint (`# TODO`); bulk operations (`# TODO`).

**Cut / out-of-scope (state in PR):** GraphQL endpoint (bonus, only if time remains after
all required sections); workflow templates/sharing across tenants.

## The 3 nastiest edge cases for *this* slice

1. **Cross-tenant access via ID guessing** — request a workflow id owned by another tenant.
   RLS + tenant-from-token must return 404/empty, never the row. Test directly.
2. **Concurrent edits / lost update** — two Editors PATCH the same workflow at once. Define +
   test: optimistic concurrency (version/`updated_at` check) so one gets a conflict rather
   than silently clobbering; each successful edit still mints a clean version.
3. **Deep pagination + live inserts** — new runs arrive while paging run history. Cursor
   pagination must not skip or duplicate rows (the reason we chose keyset over offset).

## Tests required

- Integration: CRUD happy path; version minted only on DAG change; rollback is copy-forward
  and monotonic.
- Integration: cross-tenant 404 (edge 1); optimistic-concurrency conflict (edge 2);
  cursor stability under insert (edge 3).
- Rate limit returns 429 with `Retry-After` past the threshold.
- Invalid DAG on write rejected with 422.

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Security** (tenant scoping + RBAC on
every endpoint), **Data** (cursor query rides the index — EXPLAIN it; no N+1 fetching
versions/runs). **Scope sanity:** don't build GraphQL unless required sections are done.

## Definition of done

- All endpoints tenant-scoped + RBAC-gated; cross-tenant test returns nothing.
- Versioning + copy-forward rollback correct and monotonic.
- Cursor pagination + filtering + rate limiting all work and are tested.

---

### Prompt engineering notes (section G evidence)

- **Pagination choice is tied to a named failure** (skip/duplicate under live inserts) so
  the rationale is testable, not stylistic.
- **The bonus (GraphQL) is explicitly fenced behind "required sections done first"** to stop
  the model from spending budget on bonus scope — a direct application of the spec's
  over-engineering warning.
- **Concurrency is forced into the design** via the lost-update edge case, which a CRUD
  prompt usually omits and which a reviewer will probe.
