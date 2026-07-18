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
uv run python -m app.seed                # sample data (idempotent)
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
npm run build              # tsc -b && vite build
npm run typegen            # openapi-typescript openapi.json → src/api/schema.d.ts

# ── Type contract update (order matters) ──
# Needs DATABASE_URL + ADMIN_DATABASE_URL + JWT_SECRET_KEY env vars
cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py
cd web && npm run typegen

# ── Full stack ──
cp .env.example .env && docker compose up --build   # → dashboard at :8080
docker compose exec api python -m app.seed           # sample data in container
docker compose exec api alembic upgrade head          # manual migration
```

## Docker / local dev gotchas

- Backend Python code is baked into the Docker image. After changes: `docker compose up -d --build api`
- Frontend code is baked into the web image. After changes: `docker compose up -d --build web`
- Migrations run automatically via `entrypoint.sh` on container start. No manual step needed.
- `export_openapi.py` needs `DATABASE_URL`, `ADMIN_DATABASE_URL`, `JWT_SECRET_KEY` set in env — it imports `app.main` which loads `Settings()` eagerly.
- Seed credentials: `admin@flowforge.test` / `flowforge-dev-password`, tenant slug `flowforge`.
- `seed.py` checks for a specific workflow name to decide idempotency. When adding new seed workflows, update that check to the newest workflow name.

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
- **Refresh tokens**: single-use, revoked in the same transaction that validates them. Module-level `_refreshInFlight` mutex in `auth-context.tsx` prevents concurrent refresh races causing forced logout.
- **Rate limiting**: in-memory token-bucket per (tenant, user), capacity 20, refill 0.5/s.
- **Cursor pagination** for lists, not offset-based. **Optimistic concurrency**: version bump on edit, 409 on conflict.
- **Workflow versioning**: copy-forward (new version copies old definition), never mutate history.
- **`SET LOCAL` / `set_config()`**: Postgres rejects bind params for SET statements; use `set_config('app.tenant_id', :tenant_id, true)` instead.
- **`run_out()` serializer** takes optional `workflow_name` and `version_number` params (defaults `""` and `0`). List queries use JOINs to populate these.
- **`simpleeval`** is the expression engine for script/conditional steps. It does NOT support f-strings or dot-notation dict access. Use bracket notation: `steps["a"]["output"]["x"]`.

## Frontend conventions

- React 18 + React Router v7, TanStack Query, React Flow (`@xyflow/react`) for DAG canvas, Tailwind v4 + `shadcn/ui`.
- `recharts` for charts, `sonner` for toasts.
- SSE (not WebSockets) for real-time updates (`@microsoft/fetch-event-source`).
- Auth: access token in memory only, refresh token in localStorage. `openapi-fetch` client handles transparent 401 → refresh → retry.
- **`useUpdateWorkflow` / `useRollback`** use `setQueryData()` not `invalidateQueries()` — prevents Skeleton flash on save.
- **`useRunLogs`** has `refetchInterval: 2000` — polls while sheet open, stops when closed (`enabled: runId !== null`).
- **`BuilderStep`** has optional `name?`, `retry?` (`RetryConfig` type), and `timeout_ms?` fields. `RetryConfig` is exported from `builder-state.ts`.

## React Flow v12 gotchas

- Combine `elementsSelectable={false}` with `nodesDraggable={false}` sets `pointer-events:none` on node wrappers, blocking all child clicks. Add `onNodeClick={() => {}}` as a no-op to keep `hasPointerEvents` true.
- The `nodrag` / `nopan` CSS classes are still supported in v12 but only prevent drag/pan interception — they don't fix the `pointer-events:none` issue above.
- Node `data` callbacks (e.g. `onConfigure`, `onDelete`) are passed via `Node.data` and cast with `as unknown as Node` — this is the standard React Flow v12 custom-node pattern.

## SQLAlchemy / DB gotchas

- **"metadata"** is a reserved attribute on SQLAlchemy's `DeclarativeBase`. If a column is named `metadata` in Postgres, use `mapped_column("metadata", JSONB)` with Python attr named `log_metadata` (or any non-reserved name). The serializer reads `log_metadata` but the DB column stays `metadata`.

## Misc

- No CI workflows — manual review per feature branch.
- ESLint config (`eslint.config.js`) is missing — `npm run lint` will fail. Typecheck + tests are sufficient.
- `Prompts/` has per-feature build context; `docs/adr/` has architecture decisions.
- `REVIEW.md` records real self-review findings from the walking-skeleton PR.
- `docs/realtime.md` and `docs/query-optimization.md` contain EXPLAIN results — read before touching hot queries.
