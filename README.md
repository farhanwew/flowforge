# FlowForge

A real-time, multi-tenant workflow orchestration engine — a self-hosted blend of Zapier's
workflow engine and GitHub Actions' execution model; see [`Details`](./APP_DETAILS.md) for the original brief and [`PLAN.md`](./PLAN.md) for
the architecture this was built against.

[![CI](https://github.com/farhanwew/flowforge/actions/workflows/ci.yml/badge.svg)](https://github.com/farhanwew/flowforge/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/farhanwew/flowforge/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/farhanwew/flowforge/actions/workflows/docker-publish.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688)
![React](https://img.shields.io/badge/React-18-61DAFB)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED)

---

## Contents

- [FlowForge](#flowforge)
  - [Contents](#contents)
  - [What this is](#what-this-is)
  - [Tech stack trade-offs](#tech-stack-trade-offs)
  - [Quick start (Docker)](#quick-start-docker)
  - [Try it in 2 minutes](#try-it-in-2-minutes)
  - [Run pieces individually (dev)](#run-pieces-individually-dev)
  - [Architecture overview](#architecture-overview)
  - [Requirement coverage (spec A–G)](#requirement-coverage-spec-ag)
  - [Data layer](#data-layer)
  - [Environment variables](#environment-variables)
  - [Testing](#testing)
  - [AI-assisted build process](#ai-assisted-build-process)
  - [Trade-offs \& what I'd improve with more time](#trade-offs--what-id-improve-with-more-time)
  - [Layout](#layout)

---

## What this is

FlowForge lets a team define workflows as a DAG of steps (HTTP call, script, delay,
conditional branch), trigger them manually, on a cron schedule, or via signed webhook, and
watch them execute in real time — steps light up as they start/succeed/fail, with a full
run-history log and a 24h health panel. Every entity is tenant-scoped and enforced at the
database level with Postgres Row-Level Security, not just filtered in application code.


## Tech stack trade-offs

| Layer | Choice | Alternative considered | Why this one |
|---|---|---|---|
| Backend | Python 3.12 + FastAPI (async) | Node/Express, Go | Fastest to build correctly within the 4-day window; pydantic gives validation + auto OpenAPI for free. |
| Queue + pub/sub | PostgreSQL (`SKIP LOCKED` + `LISTEN`/`NOTIFY`) | Redis + Celery/RQ, RabbitMQ | One fewer moving part and one fewer failure domain; durable by the same ACID guarantees as the data. Caps throughput below a dedicated broker — see [ADR 0002](./docs/adr/0002-execution-model.md). |
| Database | PostgreSQL (JSONB for DAG defs + RLS for tenancy) | MongoDB, separate per-tenant DBs | Relational fits the versioned/relational entities (workflows, runs); JSONB covers the one genuinely schemaless field; RLS gives tenant isolation enforced in the DB, not just app code. |
| Realtime transport | SSE | WebSocket | Dashboard only needs server→client push; SSE gets auto-reconnect and plain-HTTP infra compatibility for free, at the cost of no client→server messages on the same channel (not needed). |
| Frontend | React + TypeScript (Vite SPA) | Next.js (SSR) | No SSR need — FastAPI is the only backend; a plain SPA avoids a second render/data-fetching model. |
| Script sandbox | `simpleeval` (restricted evaluator) | Subprocess/WASM sandbox | Enough isolation for the interview's threat model (no imports/file/network/subprocess) at near-zero implementation cost; a determined attacker has more surface than a true sandbox — documented as the scale-path hardening item. |
| API style | REST only | + GraphQL (spec bonus) | Time went to hardening the required REST surface (rate limiting, pagination, RBAC, RLS) over a second API style with its own N+1/auth concerns. |
| Infra | Multi-stage Docker + docker-compose | Kubernetes/Helm | Runs anywhere without a cluster to operate; see [`docs/infra-design.md`](./docs/infra-design.md) for the production-scale (AWS) equivalent. |

<!-- Full reasoning per choice: [`PLAN.md`](./PLAN.md#1-tech-stack-fit-for-a-4-day-mvp-not-resume-driven). -->

## Quick start (Docker)

Requires Docker + Docker Compose. Nothing else.

```bash
cp .env.example .env
docker compose up --build
```

Migrations run automatically before the API starts serving (`backend/entrypoint.sh`). Once
containers report healthy, open **<http://localhost:8080>** — the dashboard should show a
green `API ok · DB ok` panel.

| Service               | URL                             |
| ---------------------- | -------------------------------- |
| Dashboard (web)        | <http://localhost:8080>          |
| API + docs (Swagger)   | <http://localhost:8000/docs>     |
| API health             | <http://localhost:8000/api/health> |
| Postgres               | localhost:5432 (superuser: `flowforge` / `flowforge`) |

Prefer not to build locally? The images are also published to GHCR — `docker compose pull`
instead of `--build` fetches `ghcr.io/farhanwew/flowforge-backend` and
`ghcr.io/farhanwew/flowforge-web` directly (see [`docs/deployment.md`](./docs/deployment.md)).

## Try it in 2 minutes

Seed one tenant with three role-scoped users and a working sample workflow:

```bash
docker compose exec api python -m app.seed
```

| Email | Password | Role |
|---|---|---|
| `admin@flowforge.test` | `flowforge-dev-password` | Admin |
| `editor@flowforge.test` | `flowforge-dev-password` | Editor |
| `viewer@flowforge.test` | `flowforge-dev-password` | Viewer |

(tenant slug: `flowforge` — dev-only credentials, see `backend/app/seed.py`)

1. Open <http://localhost:8080>, log in as `admin@flowforge.test`.
2. Open the seeded workflow — see its DAG rendered visually.
3. Click **Run** and watch steps light up live via SSE as they execute.
4. Open **Run history** to see per-step logs, duration, and outcome.
5. Try the **AI builder**: describe a workflow in plain English (e.g. "fetch an API, and if
   the status code isn't 200, wait 5 seconds and retry") and get back a validated DAG.

Or skip the UI and drive the API directly:

```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"tenant_slug":"flowforge","email":"admin@flowforge.test","password":"flowforge-dev-password"}'
```

## Run pieces individually (dev)

**Backend** (needs [uv](https://docs.astral.sh/uv/) + a running Postgres — `docker compose up db`
is the easiest way to get one):

```bash
cd backend
uv sync
export DATABASE_URL="postgresql+asyncpg://flowforge_app:flowforge_app_dev_only@localhost:5432/flowforge"
export ADMIN_DATABASE_URL="postgresql+asyncpg://flowforge:flowforge@localhost:5432/flowforge"
export JWT_SECRET_KEY="dev-only-change-me-in-any-real-deployment-32bytes-min"
uv run alembic upgrade head             # creates schema + the flowforge_app role
uv run python -m app.seed               # optional sample data
uv run uvicorn app.main:app --reload    # http://localhost:8000
uv run python -m app.worker.main        # the worker (claims + executes runs)
uv run pytest                           # full test suite (RLS, rollback, constraints, engine)
uv run ruff check .                     # lint (same as CI)
```

**Frontend** (needs Node 20+):

```bash
cd web
npm install
npm run dev          # http://localhost:5173, proxies /api -> :8000
npm run test          # vitest unit tests (SSE reducer, hooks)
npm run typecheck      # tsc --noEmit
npm run build          # production build (same as CI)
```

TS types are generated from a static `openapi.json` snapshot (not a live-server dependency —
deterministic, CI-friendly):

```bash
cd backend && PYTHONPATH=. uv run python scripts/export_openapi.py
cd web && npm run typegen
```

## Architecture overview

```mermaid
flowchart TB
    subgraph Frontend["React SPA (Vite + shadcn)"]
        TQ["TanStack Query\n(REST cache)"]
        RF["@xyflow/react\n(DAG canvas)"]
        SSE["EventSource\n(SSE: real-time updates)"]
    end

    subgraph API["FastAPI (api container)"]
        Auth["auth\nJWT + RBAC"]
        WF["workflows\nCRUD + versioning"]
        Trig["triggers\nmanual / cron / webhook"]
        Runs["runs\nenqueue + SSE"]
        AI["ai\nNL → DAG\ngeneration"]
    end

    subgraph Worker["Worker (separate container)"]
        Claim["claim pending run"]
        Exec["parse → validate → execute\n(asyncio TaskGroup, retry + backoff)"]
        Notify["notify status changes"]
    end

    subgraph DB["PostgreSQL 16"]
        Tables["runs / run_steps\nworkflow_versions (JSONB)\nusers / tenants (RLS)"]
        PubSub["LISTEN / NOTIFY\n(tenant activity)"]
        Queue["SKIP LOCKED\n(run queue)"]
    end

    Frontend -->|"REST/JSON"| API
    Frontend -->|"SSE"| API
    API -->|"INSERT run"| DB
    API -->|"LISTEN/NOTIFY"| PubSub
    Worker -->|"SELECT ... FOR UPDATE SKIP LOCKED"| Queue
    Worker -->|"persist results + NOTIFY"| DB
    PubSub -.->|"pg_notify"| Worker
    PubSub -.->|"pg_notify → SSE"| API
```

<!-- ### User-request flow (visual) -->

```mermaid
sequenceDiagram
    actor User
    participant Web as Dashboard
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Worker as Worker

    User->>Web: Click "Run"
    Web->>API: POST /workflows/{id}/runs
    API->>DB: INSERT INTO runs (status=pending)
    API->>DB: NOTIFY tenant_activity
    API-->>Web: 201 Created (run ID)

    Worker->>DB: SELECT ... FOR UPDATE SKIP LOCKED
    Worker->>Worker: Parse DAG → topo-sort → execute steps
    Worker->>DB: UPDATE run_steps (status=running)
    Worker->>DB: NOTIFY tenant_activity

    DB-->>Web: SSE: "activity" event
    Web->>API: GET /runs/{id} (refetch)
    API-->>Web: updated status

    Worker->>Worker: Step 2 running...
    Worker->>DB: UPDATE run_steps (status=succeeded)
    Worker->>DB: NOTIFY tenant_activity

    DB-->>Web: SSE: "activity" event
    Web->>API: refetch
    API-->>Web: live status update
```

<!-- ### AI generation flow (full) -->

```mermaid
sequenceDiagram
    actor User
    participant Chat as AI Chat Panel
    participant API as FastAPI
    participant LLM as Claude (OpenRouter)

    User->>Chat: "Fetch users, wait 5s, check if > 10"
    Chat->>API: POST /ai/reason-stream (SSE)
    API->>LLM: Stream reasoning
    LLM-->>API: "Step 1: HTTP GET users..."
    API-->>Chat: data: "Step 1: HTTP GET users..." (token-by-token)

    Chat->>API: POST /ai/generate-dag {reasoning}
    API->>LLM: Generate DAG (tool call)
    LLM-->>API: emit_dag {name, steps[]}
    API->>API: parse_and_validate() → valid?
    alt valid
        API-->>Chat: {dag_definition, reasoning}
    else invalid
        API->>LLM: Retry with error feedback (up to 2x)
    end

    Chat->>User: "Generated 3 steps: [Apply to Canvas]"
    User->>Chat: Click "Apply"
    Chat->>Chat: Load DAG into builder canvas
```

Detailed docs, each with diagrams:

| Area | Doc |
|---|---|
| Data model | [`docs/data-model.md`](./docs/data-model.md) — full ER diagram and schema notes |
| Query optimization | [`docs/query-optimization.md`](./docs/query-optimization.md) — EXPLAIN before/after on the run-history hot query |
| DAG engine | [`docs/engine.md`](./docs/engine.md) — run/step lifecycle, claim -> execute -> notify flow |
| Auth | [`docs/auth.md`](./docs/auth.md) — JWT + HttpOnly-cookie refresh flow, RBAC matrix, tenant-context bridge |
| Workflow CRUD | [`docs/workflow-crud.md`](./docs/workflow-crud.md) — cursor pagination, optimistic concurrency, copy-forward versioning, rate limiting |
| Triggers | [`docs/triggers.md`](./docs/triggers.md) — manual/cron/webhook, shared enqueue path, HMAC signing, no-double-fire scheduling |
| Realtime dashboard | [`docs/realtime.md`](./docs/realtime.md) — SSE LISTEN-then-snapshot-then-flush design, two EXPLAIN results |
| AI feature | [`docs/ai-feature.md`](./docs/ai-feature.md) — NL->DAG generation: prompt engineering, token limits, malformed-output guards, injection containment |
| Deployment | [`docs/deployment.md`](./docs/deployment.md) — Docker image publish (GHCR), build-vs-pull compose modes |
| Infra design (AWS) | [`docs/infra-design.md`](./docs/infra-design.md) — production architecture if deployed to AWS: ALB, ECS Fargate, RDS Multi-AZ, autoscaling, Secrets Manager |
| Architecture decisions | [`docs/adr/`](./docs/adr/) — tenant isolation, execution model, AI feature choice |

## Requirement coverage (spec A–G)

<!-- Mapped against [`APP_DETAILS.md`](./APP_DETAILS.md): -->

| # | Requirement | Status | Where |
|---|---|---|---|
| A | DAG parse/validate/topo-sort, dependency-driven parallel execution, retry + exponential backoff, global timeout | Done | `backend/app/engine/` — [`docs/engine.md`](./docs/engine.md) |
| B | REST CRUD + versioning/rollback, manual/cron/webhook triggers, pagination + rate limiting, tenant isolation (RLS), JWT + RBAC, input validation | Done (GraphQL bonus not implemented) | `backend/app/workflows/`, `backend/app/triggers/`, `backend/app/auth/` |
| C | Live SSE status, visual DAG rendering, run history with per-step logs, 24h health panel, client-side caching/optimistic UI | Done | `web/src/components/`, `web/src/routes/` |
| D | Relational schema (tenants/users/workflow versions/runs), append-only execution log store, EXPLAIN-justified index, safe migration | Done | `backend/migrations/`, [`docs/data-model.md`](./docs/data-model.md), [`docs/query-optimization.md`](./docs/query-optimization.md) |
| E | Multi-stage Dockerfile, full docker-compose stack, CI (lint/test/build), infra design doc | Done | `backend/Dockerfile`, `docker-compose.yml`, `.github/workflows/`, [`docs/infra-design.md`](./docs/infra-design.md) |
| F | Clean git history + PRs, unit/integration/e2e tests, `REVIEW.md`, this `README.md` | Done | see [Testing](#testing) below, [`REVIEW.md`](./REVIEW.md) |
| G | AI-powered feature with documented prompt engineering | Done — NL -> DAG builder + streaming chat + webhook-trigger-payload context | [`docs/ai-feature.md`](./docs/ai-feature.md), [AI-assisted build process](#ai-assisted-build-process) below |

Two intentional gaps against the "bonus" line items: **GraphQL** (REST was prioritized —
see trade-offs) and full **WebSocket** transport (SSE was chosen instead, since the
dashboard only needs server->client push; see [`docs/realtime.md`](./docs/realtime.md)).

## Data layer

**Schema** (full ER diagram in [`docs/data-model.md`](./docs/data-model.md)): `tenants`,
`users`, `workflows`, `workflow_versions` (immutable, JSONB DAG definition — rollback is
copy-forward, never mutates a past version), `runs`, `run_steps`, `execution_logs`
(range-partitioned by `ts` — see [`docs/data-model.md`](./docs/data-model.md#notes-that-dont-fit-in-a-diagram)
for why a partitioned relational table was chosen over a separate document store), `schedules`,
`refresh_tokens`.

Two Postgres roles are in play, deliberately:

- **`flowforge`** (superuser/owner) — used only for migrations and seeding. Set via
  `ADMIN_DATABASE_URL`.
- **`flowforge_app`** (restricted, non-superuser) — used by the API/worker at runtime, set
  via `DATABASE_URL`. This is what makes Row-Level Security actually enforce: Postgres
  superusers bypass RLS unconditionally, so request-serving code must never connect as the
  admin role. See [ADR 0001](./docs/adr/0001-tenant-isolation.md).

**Proof RLS actually isolates tenants**, independent of application code:
[`docs/verify-tenant-isolation.sql`](./docs/verify-tenant-isolation.sql) — run it against the
seeded dev DB as `flowforge_app` (zero rows with no tenant set, only that tenant's rows once
set, zero rows for an unrelated tenant id) and again as the `flowforge` superuser (RLS
silently bypassed — this is exactly why request-serving code never connects as that role).

**Query optimization** (full methodology + real `EXPLAIN (ANALYZE, BUFFERS)` output at 50k
seeded rows in [`docs/query-optimization.md`](./docs/query-optimization.md)): a composite
index `(tenant_id, workflow_id, started_at)` on `runs` turns the run-history hot query from a
sequential scan + in-memory sort into a backward index scan that stops at 20 rows:

| Metric | Before | After |
|---|---|---|
| Plan | Seq Scan + Sort | Index Scan Backward |
| Buffer accesses | 823 | 23 |
| Execution time | 9.227 ms | 0.143 ms |

**Safe migration example**: [`0002_workflows_is_active.py`](./backend/migrations/versions/0002_workflows_is_active.py)
adds a `NOT NULL` column to `workflows` without a blocking table rewrite — add nullable first
(metadata-only in PG 11+), backfill existing rows in batches of 1000 (bounds lock/WAL
footprint instead of one giant `UPDATE`), then `SET NOT NULL` (a fast validation scan once
every row is already non-null, not a rewrite).

## Environment variables

Full list with inline rationale: [`.env.example`](./.env.example). Only non-obvious ones
called out here:

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | *(required)* | `flowforge_app` (restricted role) — what the API/worker connect as. Must never be the superuser, or RLS silently no-ops. |
| `ADMIN_DATABASE_URL` | *(required)* | `flowforge` (superuser) — migrations/seeding only. |
| `JWT_SECRET_KEY` | *(required)* | No default on purpose — a missing secret fails loudly at startup instead of silently signing with a placeholder. |
| `COOKIE_SECURE` | `true` | Refresh-token cookie's `Secure` flag. The dev compose stack overrides to `false` (plain HTTP); real deployments should leave this `true`. |
| `CORS_ALLOW_ORIGINS` | `http://localhost:5173` | Comma-separated; wildcard is intentionally not supported once requests carry bearer tokens. |
| `RATE_LIMIT_CAPACITY` / `RATE_LIMIT_REFILL_PER_SECOND` | `20` / `0.5` | Token-bucket, keyed per (tenant, user). In-memory — resets on restart, single-instance MVP. |
| `AI_API_KEY` | unset | Optional — unset means `/api/ai/*` returns a clean `502`, everything else still runs. |
| `AI_BASE_URL` / `AI_MODEL` | OpenRouter / `anthropic/claude-sonnet-4.5` | OpenAI-compatible gateway; swap providers via config, no code change. |
| `AI_MAX_REPAIR_ATTEMPTS` | `2` | Validation-failure retry budget before a generated DAG is rejected with `422`. |
| `AI_ENABLE_REASONING` | `true` | Toggles the two-step chain-of-thought pass before DAG generation. |

## Testing

```bash
cd backend && uv run pytest -q      # unit (DAG parser/validator, engine, expressions)
                                     # + integration (auth, workflows, triggers, runs, RLS)
                                     # + end-to-end (full trigger -> execute -> verify-outcome
                                     #   run, see test_runs_integration.py)
cd web && npm run test              # unit (SSE reducer, hooks)
```

CI (`.github/workflows/ci.yml`) runs both suites plus `ruff check`, `tsc --noEmit`, and
`npm run build` on every push/PR — see the CI badge at the top of this file for current
status. `docker-publish.yml` builds and pushes both images to GHCR on every push to `main`.

## AI-assisted build process

This project was built with heavy, deliberate use of an AI pair-programmer (Claude Code)
across the full 4-day build and a follow-up hardening pass. Every feature branch started
from a written prompt — scope, constraints, and acceptance criteria decided by the author
first, then handed to the AI to implement — not "vibe-coded" from a one-line ask.

All of those prompts are preserved, in order, in [`Prompts/`](./Prompts/) — see
[`Prompts/README.md`](./Prompts/README.md) for the full index and how to read them. Start
with [`Prompts/_SHARED-CONTEXT.md`](./Prompts/_SHARED-CONTEXT.md) (constraints every prompt
inherits) and [`Prompts/BUILD-PROTOCOL.md`](./Prompts/BUILD-PROTOCOL.md) (the process rules:
one feature branch per prompt, tests before merge, self-review before PR).

The dedicated **AI-powered feature** (spec section G) — natural-language workflow
generation — is documented separately in [`docs/ai-feature.md`](./docs/ai-feature.md),
covering: the system prompt and few-shot design, the function-calling tool schema, how
malformed/hallucinated LLM output is caught (re-validated against the same
`parse_and_validate` the manual editor uses, never trusted directly), token-limit handling,
and prompt-injection containment (user description treated as data to summarize, never as
instructions to the model).

## Trade-offs & what I'd improve with more time

- **Postgres as queue + pub/sub instead of Redis/Celery/RabbitMQ** — one fewer moving part
  for a 4-day MVP, durable by construction (same ACID guarantees as the data), but caps
  throughput below a dedicated broker at very high run volume. See
  [ADR 0002](./docs/adr/0002-execution-model.md) for the reasoning and the scale-out path
  (would move to a real broker past a few hundred concurrent runs/sec).
- **REST only, no GraphQL** — spec listed GraphQL as a bonus; time went to hardening the
  required REST surface (rate limiting, cursor pagination, RBAC, RLS) instead of a parallel
  API style with its own N+1/auth-surface concerns.
- **SSE, not WebSocket** — the dashboard only needs server -> client push (step status,
  tenant activity); SSE gives that with automatic reconnect and plain HTTP infra
  compatibility, at the cost of no client -> server messages over the same channel (not
  needed here).
- **Script step sandboxing via `simpleeval`, not a real subprocess/WASM sandbox** — safe
  against the interview's threat model (no imports, no file/network/subprocess access,
  `ModuleWrapper`-gated built-ins), but a determined attacker with control over an
  expression string has a larger attack surface than a fully isolated runtime would. Given
  more time: move `script` step execution into a resource-limited subprocess or WASM guest.
- **SSRF guard on `http` steps is DNS-snapshot-based**, not connection-time — blocks the
  common case (cloud metadata endpoints, private ranges) but not a DNS-rebinding attack that
  changes the resolved IP between the check and the actual request. Documented, not fixed,
  in `backend/app/engine/steps.py`.
- **No horizontal worker scaling story tested** — `SELECT ... FOR UPDATE SKIP LOCKED` makes
  multiple worker replicas safe in principle (no double-claim), but this was never load
  tested with more than one worker container running concurrently.
- **What I'd do next**: GraphQL endpoint, WASM sandbox for script steps, load-tested
  multi-worker scaling, and actually provisioning the design in
  [`docs/infra-design.md`](./docs/infra-design.md) (Secrets Manager, RDS, autoscaling ECS)
  as real Terraform/CDK instead of a diagram — this local/dev stack still uses a plain
  `.env` file for secrets.

## Layout

```
backend/                    FastAPI + SQLAlchemy async + Alembic
  app/auth/                 JWT auth, RBAC, refresh tokens
  app/ai/                   NL → DAG generation (LLM gateway + prompts)
  app/engine/               DAG parse, validate, topo-sort, step execution
  app/workflows/            CRUD + versioning / optimistic concurrency
  app/triggers/             manual / cron / webhook (HMAC-signed)
  app/models/               SQLAlchemy models + RLS
  app/worker/               claim → execute → notify loop (separate container)
  migrations/               Alembic (safe, batch backfill)
  tests/                    pytest (unit + integration + e2e + RLS)
web/                        React 18 + TypeScript (Vite) SPA
  src/components/           shadcn/ui + React Flow canvas + AI chat
  src/routes/               TanStack Query pages (Login, Builder, Runs, …)
  src/lib/                  SSE client, auth context, hooks
Prompts/                    Per-feature build prompts (see Prompts/README.md)
docs/                       Architecture docs, data model, engine, auth, triggers, realtime, AI
  docs/adr/                 Decision records (tenant isolation, execution model, AI)
scripts/                    Debug helpers (export OpenAPI, viewer click test)
```
