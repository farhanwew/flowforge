# 01 — Data Layer

**Branch:** `feat/data-layer`
**Depends on:** 00 (skeleton, Postgres running)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [ADR 0001 — tenant isolation](../docs/adr/0001-tenant-isolation.md)

## Goal

The relational schema, ORM models, migrations, the separate high-volume log store, one
`EXPLAIN`-proven query optimization, and one safe schema-altering migration. Everything
downstream (engine, API, dashboard) reads and writes through this layer.

## Spec basis

Section D — relational schema for tenants/users/workflow-definitions-with-versions/runs;
a separate store/strategy for high-volume logs (justified); one non-trivial query
optimization with an EXPLAIN plan; a safe migration script.

## Schema (target)

**ID type: UUID (all primary keys).** Not bigint. Sequential bigints make cross-tenant ID
guessing trivial to *attempt* (RLS still blocks it, but the enumeration surface is real and
shows up as a lazy finding in any security review). UUIDs defuse this outright and make the
"cross-tenant access via ID guessing" edge case in branch 04 a non-issue by construction.

**Low-volume metadata (standard tables, all tenant-scoped):**

- `tenants` — `id, name, slug, created_at`
- `users` — `id, tenant_id→tenants, email, password_hash, role ('admin'|'editor'|'viewer'), created_at` · unique `(tenant_id, email)`
- `workflows` — `id, tenant_id, name, description, current_version_id→workflow_versions, created_by→users, created_at, updated_at, deleted_at (nullable)` — `deleted_at` backs the soft-delete `DELETE /workflows/{id}` endpoint in branch 04; add it now to avoid a second migration later.
- `workflow_versions` — `id, workflow_id→workflows (ON DELETE RESTRICT), tenant_id, version_number, dag_definition JSONB, created_by, created_at, source_version_id (nullable→workflow_versions)` · unique `(workflow_id, version_number)` — **versioning mechanism; versions are immutable and version_number is strictly monotonic. Rollback is copy-forward: "roll back to v2" creates a new v5 whose definition copies v2 and whose `source_version_id` points at v2, then re-points `current_version_id` at v5. History always moves forward and the rollback event is auditable.**
- `runs` — `id, tenant_id, workflow_id→workflows (ON DELETE RESTRICT), workflow_version_id→workflow_versions (ON DELETE RESTRICT), status ('pending'|'running'|'succeeded'|'failed'|'timed_out'|'cancelled'), trigger_type ('manual'|'schedule'|'webhook'), started_at, finished_at, error, created_at` — `RESTRICT` (not `CASCADE`) on both FKs: run history must never silently disappear because a workflow/version was deleted.
- `run_steps` — `id, tenant_id, run_id→runs, step_key, type, status, attempts, started_at, finished_at, output JSONB, error` · **unique `(run_id, step_key)`** — a step exists once per run; without this constraint a retry bug can double-insert and the dashboard double-renders it. Also index `(run_id)` — the dashboard's primary access pattern is "all steps for this run," distinct from the run-*history* index below.

**High-volume execution logs (separate strategy — see below):**

- `execution_logs` — `id, tenant_id, run_id, step_key, ts, level, message` — **append-only, partitioned by `ts` (monthly or daily range partitions), BRIN index on `ts`**, plus a **btree index `(tenant_id, run_id, ts)`** — BRIN(ts) serves time-range scans, but the dominant access pattern is "all logs for run X," which BRIN(ts) alone answers poorly.

## Scope — build / stub / cut

**Build now:**
- All tables above via SQLAlchemy 2.0 async models + Alembic migrations.
- **Tenant isolation:** `tenant_id` NOT NULL on every tenant-owned table + **Postgres RLS
  policies** keyed off a per-request `SET LOCAL app.tenant_id`. App-layer scoping is
  primary; RLS is the safety net (ADR 0001).
  - **`ALTER TABLE ... FORCE ROW LEVEL SECURITY` on every tenant-owned table — non-negotiable.**
    Postgres RLS is bypassed by the table owner by default; if migrations and the API
    connect as the same (owning) role, RLS is silently a no-op even though the policy
    exists. `FORCE` makes it apply to the owner too. A separate, non-owner, least-privilege
    app role is real defense-in-depth on top of this, but is **out of scope for this
    branch** (document as the scale-path hardening step, alongside `# TODO(08)` if it lands
    in infra hardening instead) — don't let role/GRANT plumbing eat Day 1.
  - **Policy semantics, exact:** `USING (tenant_id = current_setting('app.tenant_id', true)::uuid)`.
    The **two-arg `current_setting(..., true)`** is mandatory — it returns `NULL` (not an
    error) when `app.tenant_id` was never set, so an unscoped connection fails **closed**
    (zero rows) rather than throwing. The `::uuid` cast is mandatory too (`current_setting`
    always returns `text`).
  - **Trap:** once `FORCE` is on, the seed script (running as the owning role) is *also*
    subject to RLS. Either `SET LOCAL app.tenant_id` per tenant section in the seed script,
    or the insert silently matches zero rows worth of policy and errors/no-ops. Name this
    explicitly in the seed script's comments.
- **`execution_logs` as a range-partitioned table** with a BRIN index on `ts`; include a
  parent table + at least one child partition + a note on partition creation.
- **One EXPLAIN optimization:** the run-history hot query — `runs` filtered by
  `(tenant_id, workflow_id)` ordered by `started_at DESC` with pagination. Add a composite
  index `(tenant_id, workflow_id, started_at DESC)`; capture `EXPLAIN (ANALYZE, BUFFERS)`
  before/after in the PR and in `docs/`.
- **One safe migration script:** demonstrate a non-locking `ALTER` — e.g. add a nullable
  column, backfill in batches, then set NOT NULL — with a comment on why this avoids a
  long table lock. This is a required artifact, keep it real.
- Seed script: one tenant, three users (one per role), one sample workflow + version.
- **ERD documentation:** a Mermaid `erDiagram` covering all tables above (including PK/FK
  relationships, the `workflow_versions` self-reference for `source_version_id`, and the
  `execution_logs` partitioning note) committed to `docs/data-model.md`. Link this doc from
  `README.md`'s architecture-overview section (embed the Mermaid block directly if the
  renderer supports it — GitHub does — otherwise link to the file). This is the diagram a
  reader reaches for before touching the schema; keep it in sync if the schema changes in
  later branches.

**Stub with comment:**
- Automated partition rollover (pg_partman / cron) — create partitions manually for the
  MVP window; `# TODO: automate partition management at scale`.

**Cut / out-of-scope (state in PR):**
- Second datastore (ClickHouse/Elasticsearch/S3+Parquet). Document *why* partitioned
  Postgres is sufficient for the MVP and name this as the scale path.

## The 3 nastiest edge cases for *this* slice

1. **A query that forgets `tenant_id`** — the classic isolation leak. RLS must block it even
   if app code slips. Write a test that queries *without* an app-layer filter and proves RLS
   returns only the current tenant's rows. **Two variants required:** (a) `app.tenant_id`
   set to tenant A querying while tenant B's rows exist — only A's rows return; (b)
   `app.tenant_id` **never set at all** — the query must return **zero rows**, not throw an
   error and not return everyone's rows. (b) is what actually proves `FORCE ROW LEVEL
   SECURITY` and the two-arg `current_setting` are wired correctly — a test that only checks
   "no error" proves nothing; a passing app-layer-filtered query proves nothing about RLS
   either, since the app-layer filter would mask a broken policy.
2. **Rollback semantics (copy-forward)** — rolling back never mutates or deletes historical
   versions; it creates a new monotonic version copying the target's definition and
   re-points `current_version_id`. A run already in flight keeps its pinned
   `workflow_version_id`. Test that an in-flight run is unaffected by a concurrent rollback,
   and that `version_number` strictly increases after a rollback.
3. **Log write volume vs. metadata** — `execution_logs` inserts must not contend with
   metadata reads. Verify the partitioning + BRIN plan holds under a bulk insert (EXPLAIN a
   time-range read stays partition-pruned).

## Tests required

- Unit: model constraints (unique `(tenant_id, email)`, `(workflow_id, version_number)`,
  `(run_id, step_key)`).
- Integration: RLS isolation test, **both variants** (edge case 1); rollback immutability
  test (edge case 2).
- The EXPLAIN before/after captured as a committed artifact, not just described.
- Sanity check (not a unit test, but verify manually before calling this branch done): run
  `alembic upgrade head` from empty, then confirm RLS blocks a cross-tenant read **using the
  same role the API connects as, with `app.tenant_id` actually set** — not a superuser
  session, which would bypass RLS regardless of whether the policy is correct.

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Pay special attention to **Data** (N+1, EXPLAIN,
indexes) and **Security** (tenant scoping + RLS). Explicitly skip: Contracts with the
real-time layer (not built yet) — note the `run_steps`/`execution_logs` shapes are the
contract those branches will consume.

## Definition of done

- `alembic upgrade head` builds the full schema from empty; seed script runs (correctly
  handling the FORCE-RLS trap above).
- RLS isolation test (both variants) and rollback test pass.
- EXPLAIN before/after committed with a written rationale.
- PR explains the log-store choice (partitioned Postgres vs. second datastore), the
  safe-migration technique, the UUID-vs-bigint call, and the FORCE RLS decision (+ the
  deferred separate-role hardening).
- `docs/data-model.md` has a Mermaid ERD matching the shipped schema; `README.md` links or
  embeds it under the architecture overview.

---

### Prompt engineering notes (section G evidence)

- **Schema is specified as a target, not as DDL** — the build session writes idiomatic
  SQLAlchemy/Alembic rather than transcribing hand-written SQL, reducing transcription bugs.
- **Required artifacts are named explicitly** (EXPLAIN capture, safe-migration script)
  because the spec grades their *existence*; leaving them implicit risks the model
  describing instead of producing them.
- **Isolation is stated as an invariant with a falsifying test** ("write a query that
  forgets tenant_id and prove RLS still blocks it") — framing the guard as a test the model
  must make fail-if-broken is more reliable than asking it to "be careful about tenancy."
- **Scope fences** keep the model from adding a second datastore — the most likely
  over-engineering trap in this section.
- **The RLS owner-bypass trap was caught by an advisor pass, not the first draft** — a
  useful reminder that "RLS policy exists" and "RLS policy enforces" are different claims,
  and the gap between them (table ownership) is exactly the kind of thing that looks correct
  in a demo and silently isn't. The fix (`FORCE ROW LEVEL SECURITY`) was scoped separately
  from its more expensive cousin (a dedicated non-owner app role) so the cheap 90%-of-the-
  value fix shipped without dragging in a half-day of role/GRANT plumbing.
