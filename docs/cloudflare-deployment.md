# Deploying FlowForge on Cloudflare Python Workers + D1

On this branch (`feat/cloudflare-workers-d1`), FlowForge runs as a single
Cloudflare Worker serving:

- **Frontend (`web/dist`)** via **Workers Static Assets** (SPA routing at the edge;
  only `/api/*` invokes the Python Worker)
- **Backend API (`FastAPI`)** via **Cloudflare Python Workers** (`workers.asgi`)
- **Database** via **Cloudflare D1** (`env.DB`)
- **Background Run Execution & Schedules** via `ctx.waitUntil()` (immediate execution
  on manual/webhook triggers) + a **Cron Trigger** (`* * * * *`) for scheduled
  workflows, stale-run sweeps, and pending-run drains.

Total gzipped bundle size is ~2.7 MiB, so it fits on Cloudflare Workers' free tier
as well as the paid tier.

---

## Local development

### 1. Build the frontend assets

```bash
cd web
npm install
npm run build
```

### 2. Install backend dependencies & local secrets

```bash
cd backend
uv sync
cp .dev.vars.example .dev.vars
```

### 3. Apply D1 migrations & optional demo seed locally

```bash
cd backend
npx wrangler d1 migrations apply flowforge-db --local
npx wrangler d1 execute flowforge-db --local --file=scripts/seed_d1.sql
```

Demo seed credentials:
- **Tenant slug:** `flowforge`
- **Email:** `admin@flowforge.test` (also `editor@flowforge.test`, `viewer@flowforge.test`)
- **Password:** `flowforge-dev-password`

### 4. Start the local Worker

```bash
cd backend
uv run pywrangler dev --port 8787
```

Open `http://127.0.0.1:8787`.

---

## Production deployment to Cloudflare

### 1. Authenticate Wrangler

```bash
npx wrangler login
```

### 2. Create the D1 database

```bash
cd backend
npx wrangler d1 create flowforge-db
```

Copy the printed `database_id` into `backend/wrangler.jsonc` under `d1_databases[0].database_id`.

### 3. Apply D1 migrations (and optionally seed demo workflows)

```bash
cd backend
npx wrangler d1 migrations apply flowforge-db --remote

# Optional: seed the demo tenant/workflows
npx wrangler d1 execute flowforge-db --remote --file=scripts/seed_d1.sql
```

### 4. Set production secrets

Generate a strong random JWT signing key (32+ bytes) and set it as a Worker secret:

```bash
cd backend
npx wrangler secret put JWT_SECRET_KEY

# Optional: enable the AI workflow generator
npx wrangler secret put AI_API_KEY
```

If you attach a custom domain or want CORS restricted to your deployed origin,
update `vars.CORS_ALLOW_ORIGINS` in `backend/wrangler.jsonc` (same-origin requests
from the bundled SPA work without CORS).

### 5. Build frontend and deploy

```bash
cd web && npm run build
cd ../backend && uv run pywrangler deploy
```

---

## GitHub Actions CI/CD

Two workflows automate verification and deployment on this branch:

- **`.github/workflows/ci.yml`** — runs on PRs and pushes to `main` / `feat/cloudflare-workers-d1`:
  - Backend `ruff check`, `pytest`, and OpenAPI export check
  - Frontend `tsc` typecheck, `vitest`, and `vite build`
  - Local D1 migration + seed check and `uv run pywrangler deploy --dry-run`
- **`.github/workflows/cloudflare-deploy.yml`** — runs on pushes to `feat/cloudflare-workers-d1` (and `workflow_dispatch`):
  - Re-runs backend lint/tests and frontend typecheck/tests/build
  - Applies any pending remote D1 migrations (`--remote`)
  - Deploys the Worker + Static Assets via `uv run pywrangler deploy`
  - Verifies `https://flowforge.farhan-wicaksono.me/api/health` returns `"db":"ok"`

To enable automatic deploys in GitHub, add two repository secrets under
**Settings → Secrets and variables → Actions**:

- `CLOUDFLARE_API_TOKEN` — API token with **Workers Scripts: Edit**, **D1: Edit**, **Workers Routes: Edit**, and **Account Settings: Read**
- `CLOUDFLARE_ACCOUNT_ID` — your Cloudflare Account ID (`64aafa47ac24199de557531ab149dbf6`)

---

## Key architectural differences from the Postgres branch (`main`)

| Area | `main` (Postgres + Docker) | `feat/cloudflare-workers-d1` (Cloudflare) |
| --- | --- | --- |
| Database | PostgreSQL + async SQLAlchemy + RLS | Cloudflare D1 (SQLite) + `TenantDB` app-layer tenant scoping |
| Password hashing | `passlib[argon2]` | PBKDF2-HMAC-SHA256 via WebCrypto (`crypto.subtle`) in Workers / `hashlib` in local tests |
| Run execution | Separate `worker` container polling Postgres | Immediate `ctx.waitUntil()` dispatch + Cron Trigger (`* * * * *`) |
| Concurrency locks | `SELECT ... FOR UPDATE SKIP LOCKED` | Atomic compare-and-swap `UPDATE ... WHERE status = 'pending'` / `last_fired_at` |
| Live SSE streams | Postgres `LISTEN`/`NOTIFY` | Bounded D1 polling SSE (25s window, automatic client reconnect via `fetch-event-source`) |
| Outbound HTTP / AI | `httpx` + `openai` SDK | Native Workers `fetch()` (keeps bundle < 3 MiB gzipped) |
