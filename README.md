# FlowForge

A real-time, multi-tenant workflow orchestration engine. See [`PLAN.md`](./PLAN.md) for the
architecture and [`APP_DETAILS.md`](./APP_DETAILS.md) for the full spec.

> **Status:** AI-powered workflow builder -- NL -> DAG generation plus an interactive
> click-to-build canvas (branch 07). Browser/DOM verification of the interactive canvas is
> pending in this branch (no browser automation tool in this environment -- see
> `docs/ai-feature.md`). Branch 08 replaces this README with the full
> setup / architecture / trade-offs writeup.

## Run the whole stack

```bash
cp .env.example .env
docker compose up --build
```

Migrations run automatically before the API starts serving (see
`backend/entrypoint.sh`). Then open **http://localhost:8080** — the dashboard
should show a green `✅ API ok · DB ok` panel.

- Dashboard (web): http://localhost:8080
- API health: http://localhost:8000/api/health
- Postgres: localhost:5432 (admin: `flowforge` / `flowforge`)

To seed sample data (one tenant, three users, one workflow + version):

```bash
docker compose exec api python -m app.seed
```

Seeded users (tenant slug `acme`, password `flowforge-dev-password` for all
three — dev-only, see `backend/app/seed.py`): `admin@acme.test` (Admin),
`editor@acme.test` (Editor), `viewer@acme.test` (Viewer).

```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"tenant_slug":"acme","email":"admin@acme.test","password":"flowforge-dev-password"}'
```

## Architecture overview

- **Data model:** [`docs/data-model.md`](./docs/data-model.md) — full ER diagram and schema notes.
- **Query optimization:** [`docs/query-optimization.md`](./docs/query-optimization.md) — EXPLAIN before/after on the run-history hot query.
- **DAG engine:** [`docs/engine.md`](./docs/engine.md) — run/step lifecycle and the claim → execute → notify flow, with diagrams.
- **Auth:** [`docs/auth.md`](./docs/auth.md) — JWT + refresh token flow, RBAC matrix, tenant-context bridge, with a sequence diagram.
- **Workflow CRUD:** [`docs/workflow-crud.md`](./docs/workflow-crud.md) — cursor pagination, optimistic concurrency, copy-forward versioning, rate limiting, with diagrams.
- **Triggers:** [`docs/triggers.md`](./docs/triggers.md) — manual/cron/webhook, the shared enqueue path, HMAC signing, and no-double-fire scheduling, with diagrams.
- **Realtime dashboard:** [`docs/realtime.md`](./docs/realtime.md) — SSE LISTEN-then-snapshot-then-flush design, DAG-from-definition rendering, and two EXPLAIN results (one index that helps ~180x, one that was tested and deliberately left out).
- **AI feature:** [`docs/ai-feature.md`](./docs/ai-feature.md) — NL→DAG generation (prompt engineering, token limits, malformed-output guards, injection containment) and the interactive builder canvas built on top of it.
- **Architecture decisions:** [`docs/adr/`](./docs/adr/) — tenant isolation, execution model, AI feature choice.

Two database roles are in play, deliberately:

- **`flowforge`** (superuser/owner) — used only for migrations and seeding. Set via `ADMIN_DATABASE_URL`.
- **`flowforge_app`** (restricted, non-superuser) — used by the API/worker at runtime, set via `DATABASE_URL`. This is what makes Row-Level Security actually enforce: Postgres superusers bypass RLS unconditionally, so request-serving code must never connect as the admin role.

## Run pieces individually (dev)

**Backend** (needs [uv](https://docs.astral.sh/uv/) + a running Postgres — `docker compose up db` is the easiest way to get one):

```bash
cd backend
uv sync
export DATABASE_URL="postgresql+asyncpg://flowforge_app:flowforge_app_dev_only@localhost:5432/flowforge"
export ADMIN_DATABASE_URL="postgresql+asyncpg://flowforge:flowforge@localhost:5432/flowforge"
uv run alembic upgrade head             # creates schema + the flowforge_app role
uv run python -m app.seed               # optional sample data
uv run uvicorn app.main:app --reload    # http://localhost:8000
uv run python -m app.worker.main        # the worker (claims + executes runs)
uv run pytest                           # full test suite (RLS, rollback, constraints, engine)
```

**Frontend** (needs Node 20+):

```bash
cd web
npm install
npm run dev                               # http://localhost:5173, proxies /api → :8000
npm run test                              # SSE reducer unit tests
```

TS types are generated from a static `openapi.json` (not a live-server
dependency — deterministic, CI-friendly):

```bash
cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py
cd web && npm run typegen
```

## Layout

- `backend/app/engine/` — DAG parser/validator, dependency-driven executor, step handlers
- `backend/app/worker/` — claim/execute/notify + heartbeat sweep (runs as its own container)
- `backend/` — FastAPI + SQLAlchemy async + Alembic
- `web/` — React + TypeScript (Vite) SPA
- `Prompts/` — per-feature build prompts + shared context
- `docs/adr/` — architecture decision records
- `docs/data-model.md`, `docs/query-optimization.md`, `docs/engine.md`, `docs/auth.md`, `docs/workflow-crud.md`, `docs/triggers.md`, `docs/realtime.md`, `docs/ai-feature.md` — architecture docs
