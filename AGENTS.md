# FlowForge — Agent Instructions

## Domain language (mandatory)

See `CONTEXT.md`. Never use: account/org/company/workspace (say **Tenant**), pipeline/automation/job (say **Workflow**), node/task/action (say **Step**), execution/instance/job/build (say **Run** or **Step Run**), event/hook (say **Trigger**), cron job/timer (say **Schedule**). Step = definition, Step Run = execution record.

## Architecture (critical invariants)

- **Two DB roles**: `flowforge` (superuser — migrations/seeding only) vs `flowforge_app` (restricted — runtime). The API/worker must NEVER connect as superuser: Postgres superusers bypass RLS silently. `DATABASE_URL` = app runtime, `ADMIN_DATABASE_URL` = migrations only.
- **Tenant scoping**: every query must filter by `tenant_id` or go through `tenant_scoped_session()` which sets `app.tenant_id` via `set_config()`. RLS is defense-in-depth, not the primary guard.
- **JWT `tenant_id` invariant**: `get_current_principal` reads `tenant_id` ONLY from the verified token — never from request body/params/query. This is the anti-spoofing guarantee.
- **Server-side authz only**: use `require(Permission.X)` dependency. Never rely on UI hiding.
- **UUID PKs everywhere** — not serial integers.
- **Enum values**: Python enum `.name` (e.g. `"ADMIN"`) maps to lowercase `.value` (`"admin"`) for Postgres ENUMs via `pg_enum()` helper. New enums must follow this pattern.

## Commands

```bash
# ── Backend ──
cd backend
uv sync
uv run alembic upgrade head              # migrations (uses ADMIN_DATABASE_URL)
uv run python -m app.seed                # sample data
uv run uvicorn app.main:app --reload     # API at :8000
uv run python -m app.worker.main         # worker
uv run pytest                            # full suite
uv run pytest tests/test_workflows_integration.py  # single file
PYTHONPATH=. uv run python scripts/export_openapi.py  # → ../web/openapi.json

# ── Frontend ──
cd web
npm install
npm run dev                # :5173, proxies /api → :8000
npm run test               # vitest
npm run typecheck          # tsc -b --noEmit
npm run lint               # eslint
npm run build              # tsc -b && vite build
npm run typegen            # openapi-typescript openapi.json → src/api/schema.d.ts

# ── Type contract update (order matters) ──
cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py
cd web && npm run typegen

# ── Full stack ──
cp .env.example .env && docker compose up --build   # → dashboard at :8080
```

## Testing

- `pytest` with `asyncio_mode = "auto"`, session-scoped event loops (`pyproject.toml`). This is because DB engines are module-level singletons bound to one loop.
- Integration tests use `httpx.AsyncClient(transport=ASGITransport(app=app))` — no live server needed.
- Fixtures: `admin_session` (superuser, for arranging cross-tenant data), `app_engine` (restricted, for assertions).
- Web tests live beside source (`builder-state.test.ts` next to `builder-state.ts`).

## Type system (frontend)

- TS types are **generated** from the backend's OpenAPI schema via `npm run typegen`. Never hand-write a type that duplicates a backend model.
- When you change a pydantic model/endpoint, you MUST regenerate `openapi.json` + run `npm run typegen` or frontend types will be stale.
- `@/` alias = `./src/`.
- `api/client.ts` uses `openapi-fetch` with no `baseUrl` — paths already include `/api` prefix; both Vite dev proxy and nginx reverse-proxy handle this.

## Backend conventions

- **Lint/format**: `ruff` (E, F, I, UP, B), line-length 100. Type-check: `mypy`.
- **FastAPI DI**: `Depends(...)` and `require(...)` in default args — ruff B008 suppressed via `extend-immutable-calls` (not per-line noqa).
- **Password hashing**: `passlib[argon2]` (NOT bcrypt — known version incompatibility).
- **JWT**: `pyjwt` encode/decode (not python-jose).
- **Rate limiting**: in-memory token-bucket per (tenant, user), capacity 20, refill 0.5/s.
- **Cursor pagination** for lists, not offset-based. **Optimistic concurrency**: version bump on edit, 409 on conflict.
- **Workflow versioning**: copy-forward (new version copies old definition), never mutate history.
- **`SET LOCAL` / `set_config()`**: Postgres rejects bind params for SET statements; use `set_config('app.tenant_id', :tenant_id, true)` instead.

## Frontend conventions

- React 18 + React Router v7, TanStack Query, React Flow (`@xyflow/react`) for DAG canvas, Tailwind v4 + `shadcn/ui`.
- `recharts` for charts, `sonner` for toasts.
- SSE (not WebSockets) for real-time updates (`@microsoft/fetch-event-source`).
- Auth: access token in memory only, refresh token in localStorage. `openapi-fetch` client handles transparent 401 → refresh → retry.

## AI feature

- NL→DAG generation via OpenAI-compatible API (OpenRouter by default, env vars `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`).
- Optional — app starts fine without `AI_API_KEY` (endpoint returns 502).
- Tests override the provider with a mock. Never call the real AI API in tests.

## Misc

- No CI workflows — manual review per feature branch.
- `Prompts/` has per-feature build context; `docs/adr/` has architecture decisions.
- `REVIEW.md` records real self-review findings from the walking-skeleton PR.
