# Workflow CRUD, Versioning, Pagination & Rate Limiting

Full CRUD for workflows with immutable copy-forward versioning, cursor
pagination, optimistic concurrency, and per-tenant+user rate limiting. See
[`Prompts/04-workflow-crud.md`](../Prompts/04-workflow-crud.md) for the full
design rationale and the edge cases this was built against.

## Why the pagination cursor is `(created_at, id)`, not `started_at`

`runs.started_at` is nullable (a pending run hasn't started) and non-unique
(two runs can share a timestamp). A keyset cursor built on it alone can
silently skip or duplicate rows across pages — exactly the failure this
design has to avoid under live inserts. `created_at` is `NOT NULL` and
monotonic; `id` is the unique tiebreaker for same-timestamp rows. See
[`docs/query-optimization.md`](./query-optimization.md) for the `EXPLAIN`
proof that this rides a purpose-built index
(`ix_runs_tenant_workflow_created`), not a sequential scan.

```mermaid
sequenceDiagram
    participant Client
    participant API as GET /workflows/{id}/runs
    participant DB as Postgres

    Client->>API: limit=20 (no cursor — first page)
    API->>DB: ORDER BY created_at DESC, id DESC LIMIT 21
    DB-->>API: 21 rows
    API-->>Client: items[0:20], next_cursor = encode(items[19])

    note over DB: a new run is inserted here — newer than everything already paged

    Client->>API: limit=20, cursor=<opaque>
    API->>API: decode_cursor -> (created_at, id)
    API->>DB: WHERE (created_at, id) < cursor ORDER BY ... LIMIT 21
    DB-->>API: rows strictly older than the cursor
    API-->>Client: page 2 — no overlap with page 1, new run excluded
```

## Optimistic concurrency (`PATCH /workflows/{id}`)

`workflows.lock_version` is a dedicated counter — not the same thing as
`workflow_versions.version_number`, which is the *DAG content* version.

1. Client `GET`s a workflow, gets back `lock_version: N`.
2. Client `PATCH`es with `expected_lock_version: N`.
3. The handler checks `N` against the freshly-loaded row **before touching
   any field** — a mismatch means the client's edit is based on stale data,
   and the request 409s without applying anything.
4. SQLAlchemy's `version_id_col` mechanism additionally guards the `UPDATE`
   itself (`WHERE lock_version = N`) and bumps it on success — a second,
   narrower layer that catches a true same-instant race the explicit check
   can't see (`StaleDataError` -> 409).

```mermaid
sequenceDiagram
    participant EditorA as Editor A
    participant EditorB as Editor B
    participant API
    participant DB

    EditorA->>API: GET /workflows/{id}
    API-->>EditorA: lock_version=1
    EditorB->>API: GET /workflows/{id}
    API-->>EditorB: lock_version=1

    EditorA->>API: PATCH {expected_lock_version: 1, name: "A's edit"}
    API->>DB: check + UPDATE ... SET lock_version=2 WHERE lock_version=1
    DB-->>API: 1 row updated
    API-->>EditorA: 200, lock_version=2

    EditorB->>API: PATCH {expected_lock_version: 1, name: "B's edit"}
    API->>API: workflow.lock_version (2) != expected (1)
    API-->>EditorB: 409 Conflict
```

## Versioning is copy-forward for edits, direct repoint for rollback

A DAG-changing `PATCH` always **inserts a new `workflow_versions` row** and
repoints `workflows.current_version_id` at it — existing versions are never
mutated. DAG-change detection canonicalizes (sorted-key JSON hash) before
comparing, so a client re-submitting the same DAG with keys in a different
order doesn't mint a spurious version.

**Rollback is different (changed in branch 10 after user feedback):**
`POST /workflows/{id}/rollback` repoints `current_version_id` directly at
the target version's existing row — it does **not** copy-forward a new
version. Versions stay just as immutable either way (nothing ever mutates
a `WorkflowVersion.dag_definition` in place), and every `Run` still points
at the exact version it actually executed via its own
`workflow_version_id`, independent of where `current_version_id` points
now — so a rollback moving the pointer backward doesn't make any run's
history inaccurate. The original design (rollback copy-forwards too, same
path as PATCH, `git revert`-style) is why `WorkflowVersion.source_version_id`
exists — it's now unused by new rollbacks but stays in the schema/API for
any historical rows created under the old behavior.

## Rate limiting

Token bucket keyed per `(tenant_id, user_id)`, implemented as a FastAPI
dependency **downstream of `get_current_principal`** — it needs the verified
principal to key the bucket, so it can't run as pre-auth ASGI middleware.
In-memory, single-process MVP (`# TODO: shared store (Redis) once the API
runs as more than one replica`). Applied to the three list endpoints
(`GET /workflows`, `GET .../versions`, `GET .../runs`), returns `429` with a
`Retry-After` header once the bucket is empty.

## Cross-tenant access returns 404, never 403

Every read goes through `get_tenant_db` (`tenant_scoped_session`) — a
workflow id from another tenant is simply invisible under RLS, so the
handler's normal "not found" path fires. A 403 would leak that the row
exists somewhere else; 404 doesn't distinguish "never existed" from
"exists, but not yours."

## Frontend surfaces for rollback and edit (branch 08)

This contract existed and was tested since branch 04, but had no UI caller until
[`Prompts/08-workflow-completeness.md`](../Prompts/08-workflow-completeness.md) (items 2 and
4): `WorkflowDetailPage` now lists version history with a "Roll back to this version" button
per row (`POST /workflows/{id}/rollback` — see "Versioning is copy-forward for edits, direct
repoint for rollback" above for exactly what it does to `current_version_id`),
and `/workflows/:id/edit` reuses the builder canvas, loading the existing `dag_definition` and
trigger config into builder state and saving via `PATCH` with `expected_lock_version` — the
same optimistic-concurrency contract diagrammed above, including the 409 path on a stale edit.

## Visual ↔ Code toggle

Both the builder (`WorkflowBuilderPage`) and the read-only detail page (`WorkflowDetailPage`)
have an Eye/Code2 icon toggle in the DAG card header, switching between the React Flow canvas
and a raw-JSON view (`CodeView.tsx`, `react-simple-code-editor` + `prismjs` for highlighting,
no new server surface).

The two pages use it differently:

- **Builder (editable):** switching to Code serializes the current `{name, steps}` draft
  (`dag-json.ts`'s `serializeDag`) into the editor. Switching back to Visual re-parses the
  edited text (`parseDag`) and, only if it's shape-valid, dispatches `builderReducer`'s
  existing `reset` action and updates `name` — same entry point the AI-generate flow already
  uses. An invalid edit stays in Code mode with an inline error instead of silently discarding
  the user's typing. Sync is deliberately **on-switch only, not real-time**: parsing every
  keystroke would mean a canvas reset (or an error flash) on every incomplete edit.
  `parseDag` only checks the rough shape needed to safely become `BuilderStep[]` (ids, types,
  array/object fields) — it does **not** duplicate `validateDag`'s semantic checks (dangling
  `depends_on`, cycles, per-type config); those still run at Save time either way.
- **Detail page (read-only):** Code mode just `JSON.stringify`s the current version's already-
  saved `dag_definition` — there's no local draft to parse edits back into, since this page
  renders server state, not builder state. The editor is mounted with `readOnly`. Actually
  changing a workflow's definition still goes through `/workflows/:id/edit`.

Both toggles are visible to every role that can reach the page (including Viewer on the detail
page) — Code mode there is inspection only, gated by the same read permission as the canvas
it replaces, not a separate write surface.

Two gaps a first-time user would otherwise hit, both closed directly in Code mode rather than
pushed off to separate docs:

- **Trigger config isn't in the JSON.** `dag_definition` is only ever `{name, steps}` —
  trigger (manual/schedule/webhook) is separate state with its own endpoints. An `(i)` tooltip
  next to the toggle says so explicitly, so the JSON isn't mistaken for the full picture.
- **An empty canvas has nothing to teach id/config conventions from.** Switching the builder
  to Code mode with zero steps shows `EXAMPLE_DAG_JSON` (`dag-json.ts`) — a real, directly
  Save-able 3-step chain (`http` → `delay` → `conditional`) — instead of `{"steps": []}`,
  demonstrating the `{type}_{counter}`-style id convention, `depends_on` chaining, per-type
  `config` shapes, and the `steps["id"]["output"]["field"]` expression syntax all at once.
