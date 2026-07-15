# FlowForge

A real-time, multi-tenant workflow orchestration engine. See [`PLAN.md`](./PLAN.md) for the
architecture and [`APP_DETAILS.md`](./APP_DETAILS.md) for the full spec.

> **Status:** Walking skeleton (branch 00). Branch 08 replaces this README with the full
> setup / architecture / trade-offs writeup.

## Run the whole stack

```bash
cp .env.example .env
docker compose up --build
```

Then open **http://localhost:8080** — the dashboard should show a green
`✅ API ok · DB ok` panel, proving the React → FastAPI → Postgres path end to end.

- Dashboard (web): http://localhost:8080
- API health: http://localhost:8000/api/health
- Postgres: localhost:5432 (`flowforge` / `flowforge`)

## Run pieces individually (dev)

**Backend** (needs [uv](https://docs.astral.sh/uv/) + a running Postgres):

```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload      # http://localhost:8000
uv run pytest                             # tests (needs DATABASE_URL)
```

**Frontend** (needs Node 20+):

```bash
cd web
npm install
npm run dev                               # http://localhost:5173, proxies /api → :8000
```

## Layout

- `backend/` — FastAPI + SQLAlchemy async (engine, API, worker land in later branches)
- `web/` — React + TypeScript (Vite) SPA
- `Prompts/` — per-feature build prompts + shared context
- `docs/adr/` — architecture decision records
