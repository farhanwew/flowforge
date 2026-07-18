# 00 — Walking Skeleton

**Branch:** `feat/walking-skeleton`
**Depends on:** nothing (this is the foundation)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## Goal

A thin end-to-end vertical slice that proves the whole stack is wired together, before
any real feature is deepened. When this branch merges, a developer can run one command
and see the React dashboard fetch a value from FastAPI, which read it from Postgres.

## Spec basis

Section E (infra) + the PLAN.md directive: *"Thin end-to-end walking skeleton before
deepening any one section."*

## Scope — build / stub / cut

**Build now:**
- Monorepo layout: `backend/`, `web/`, `infra/`, plus root `docker-compose.yml`.
- `backend/`: FastAPI app with a single `GET /api/health` endpoint that runs
  `SELECT 1` against Postgres and returns `{status, db, version}`.
- `web/`: Vite + React + TypeScript app that calls `/api/health` and renders the result.
- OpenAPI → TypeScript type generation wired as an npm script (proves the contract rule).
- `docker-compose.yml`: `db` (Postgres), `api` (FastAPI), `web` (React dev/build).
- Minimal CI: a GitHub Actions workflow that installs deps, lints, and runs a smoke test.

**Stub with comment:**
- Auth — health endpoint is public; add `# TODO(03): protect behind JWT` marker.
- Multi-stage Dockerfile optimization — a working single-ish stage now; harden in branch 08.

**Cut / out-of-scope (state in PR):**
- Message broker / Redis — not added until a branch actually needs it (triggers/scheduling).

## The 3 nastiest edge cases for *this* slice

1. **API up before DB is ready** — compose race. Add a healthcheck + `depends_on:
   condition: service_healthy` so `api` waits for Postgres.
2. **CORS between web and api** — configure FastAPI CORS for the dev origin; document the prod assumption.
3. **Type drift** — if OpenAPI generation isn't wired now, frontend/backend types silently
   diverge later. Prove the generation step works in this branch.

## Tests required

- One backend test: `GET /api/health` returns 200 and `db: "ok"` against a test Postgres.
- CI smoke: `docker compose up` builds and the health check passes.

## Review pass

Run the checklist from `_SHARED-CONTEXT.md`. Explicitly skip: tenant-scoping (no tenant
tables yet), RBAC (no auth yet) — note both as deferred to their owning branches.

## Definition of done

- `docker compose up` → dashboard shows a green health status sourced through the full stack.
- CI is green on the branch.
- PR description explains the skeleton-first approach and what was deliberately stubbed.

---

### Prompt engineering notes (section G evidence)

- **Intent-first, not code-first:** the prompt states the *goal* and *definition of done*,
  letting the build session choose idiomatic implementations rather than dictating lines.
- **Explicit scope fences** (build/stub/cut) prevent the model from gold-plating the
  skeleton — a common failure mode where a "hello world" balloons into premature infra.
- **Edge cases are named, not discovered:** the compose race and type-drift risks are
  seeded so the build session designs for them from the start.
- **Deferred concerns are labeled with their owning branch** (`TODO(03)`), keeping the
  cross-branch dependency graph legible.
