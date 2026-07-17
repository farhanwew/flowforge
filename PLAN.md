# FlowForge — Implementation Plan

> The one-page overview of the whole project. Read this first, then follow the links for
> detail. The authoritative spec is [`APP_DETAILS.md`](./APP_DETAILS.md); the build rules
> are [`Prompts/BUILD-PROTOCOL.md`](./Prompts/BUILD-PROTOCOL.md); domain terms are in
> [`CONTEXT.md`](./CONTEXT.md); per-feature build prompts are in [`Prompts/`](./Prompts/).

## 1. Tech stack (fit for a 4-day MVP, not resume-driven)

| Layer | Choice | Why |
|---|---|---|
| Backend | **Python 3.12 + FastAPI (async)** | Author's strongest language → velocity + confidence; pydantic validation, auto OpenAPI. |
| Engine runtime | **asyncio** in a **separate worker process** | Workflow steps are I/O-bound; `gather`/`wait_for`/`sleep` map cleanly to parallel/timeout/retry. |
| Queue + pub/sub | **PostgreSQL** (`SKIP LOCKED` + `LISTEN/NOTIFY`) | Durable run queue and SSE bus without adding Redis/Celery. See [ADR 0002](./docs/adr/0002-execution-model.md). |
| ORM / migrations | **SQLAlchemy 2.0 async + asyncpg / Alembic** | Async matches FastAPI; Alembic covers the required safe migration. |
| Database | **PostgreSQL** | JSONB for DAG defs; single dependency; shared-schema multi-tenancy + RLS. See [ADR 0001](./docs/adr/0001-tenant-isolation.md). |
| Log store | **Same Postgres, append-only time-partitioned table** | Hot/cold split without a second datastore; ClickHouse/S3 named as scale path. |
| Frontend | **React + TypeScript (Vite SPA)** | No SSR need; FastAPI is the only backend; TS types generated from OpenAPI. |
| UI / real-time | **Tailwind + shadcn/ui, TanStack Query, React Flow, SSE** | Polished dashboard fast; client caching + optimistic UI; DAG viz; one-way live updates. |
| AI feature | **Anthropic Claude — NL → DAG builder** | Strongest guardrail story: LLM output validated by the existing DAG validator. See [ADR 0003](./docs/adr/0003-ai-feature.md). |
| Infra | **Multi-stage Docker + docker-compose**, cloud-agnostic 12-factor | Runs anywhere (private machine / VPS / any cloud); AWS shown as a worked example. |

## 2. Architecture sketch (how A–G connect)

```
                    ┌─────────────── React SPA (Vite + shadcn) ───────────────┐
                    │  TanStack Query (REST cache)   React Flow (DAG viz)      │
                    │            EventSource (SSE: steps light up)             │
                    └──────────────┬───────────────────────────┬──────────────┘
                          REST/JSON │                    SSE     │ (snapshot + deltas)
                    ┌──────────────▼───────────────────────────▼──────────────┐
                    │                  FastAPI (API process)                    │
                    │  JWT auth + RBAC · tenant→RLS bridge · CRUD/versioning    │
                    │  triggers (manual/cron/webhook) · AI endpoint · enqueue   │
                    └───────┬───────────────────────┬──────────────────┬───────┘
                     enqueue│              LISTEN/NOTIFY                 │
                    ┌───────▼───────────────────────▼──────────┐        │
                    │              PostgreSQL                    │◄───────┘
                    │  metadata (tenants/users/workflows/        │
                    │  versions/runs/run_steps)  +  RLS          │
                    │  durable queue (SKIP LOCKED)               │
                    │  execution_logs (partitioned, append-only) │
                    └───────▲────────────────────────────────────┘
                     claim  │ writes run_steps + NOTIFY per transition
                    ┌───────┴────────────────────────────────────┐
                    │        Worker process (engine + scheduler)   │
                    │  parse → validate → topo-sort → execute      │
                    │  retry/backoff · step & global timeouts      │
                    │  cron scheduler (croniter poll)              │
                    └──────────────────────────────────────────────┘
```

**Key contracts between layers:**
- **API ↔ Engine:** an `enqueue(run)` interface (in-process/worker/broker interchangeable).
- **Engine ↔ Real-time:** `run_steps` status vocabulary + the `NOTIFY` payload shape.
- **API ↔ Frontend:** pydantic models → OpenAPI → generated TS types (single source of truth).
- **Auth ↔ Data:** `tenant_id` from the verified token → `SET LOCAL app.tenant_id` → RLS.

## 3. Data model

Relational (low-volume, all tenant-scoped, RLS-protected): `tenants`, `users`,
`workflows`, `workflow_versions` (immutable, copy-forward rollback), `runs`, `run_steps`.
Plus `schedules` for cron. High-volume: `execution_logs` — append-only, time-partitioned,
BRIN index. Full schema + the EXPLAIN-proven index + the safe migration live in
[`Prompts/01-data-layer.md`](./Prompts/01-data-layer.md).

## 4. Scope decisions (build / stub / cut)

**Fully built:** DAG engine (all 4 step types, retry, timeouts), multi-tenant REST with
JWT+RBAC, versioning + rollback, all three triggers, real-time dashboard, NL→DAG AI feature,
Docker/compose/CI, migrations.

**Stubbed (with comment):** partition auto-rollover, mid-DAG crash resume, access-token
denylist, multi-instance scheduler leader-election, log virtualization.

**Cut (documented as scale path / out-of-scope):** arbitrary OS script execution (RCE risk —
sandboxed transform only), second log datastore (ClickHouse/S3), Redis (rate-limit/broker),
GraphQL endpoint (bonus, only if required sections finish first), real cloud deployment +
Terraform (infra doc is paper-only).

## 5. Risk register (top 5)

| # | Risk | Likelihood | Mitigation |
|---|---|---|---|
| 1 | **Concurrency bugs in the engine** (timeout-during-retry, partial failure) | High | These are the named unit tests in branch 02; design for cancellation propagation from the start. |
| 2 | **Tenant isolation leak** | Med | RLS as a database-enforced backstop (ADR 0001); a falsifying isolation test in branches 01 & 03. |
| 3 | **Frontend unfamiliarity** (author new to TS) | Med | shadcn/ui templates + React Flow reduce hand-written code; TS types auto-generated. |
| 4 | **Real-time correctness** (mid-run connect, reconnect, fan-out) | Med | SSE snapshot-then-delta design; event coalescing; connection cleanup (branch 06). |
| 5 | **Scope creep eating the 4-day budget** | High | Walking-skeleton first; explicit build/stub/cut fences in every prompt; bonus work gated. |

## 6. Four-day sequencing (walking-skeleton first)

| Day | Ships | Branches |
|---|---|---|
| **Day 1** | Walking skeleton (compose up → dashboard reads DB) + data layer + auth foundation | 00, 01, 03 |
| **Day 2** | DAG engine (parse/validate/execute/retry/timeout) + worker/queue | 02 |
| **Day 3** | Workflow CRUD + versioning + triggers + real-time dashboard (vertical slice) | 04, 05, 06 |
| **Day 4** | AI feature + interactive builder (grew beyond original scope during real browser testing) + workflow-management completeness gaps (rollback UI, per-step run history, execution logging, edit-existing-workflow, retry/timeout config) + infra/CI hardening + docs (README, infra design, REVIEW.md) + review pass | 07, 08, 09 |

Each branch = a feature branch + small atomic commits + a self-authored PR, run through the
[review pass](./Prompts/BUILD-PROTOCOL.md) before it's called done. Branch 07
(`feat/workflow-builder`, renamed from `feat/ai-feature`) grew large enough mid-build that
what was originally planned as "07 + 08" split into three: 07 (as shipped), a new 08
(workflow-management completeness — gaps found by re-checking the spec against the actual
UI), and the original infra/CI/docs plan renumbered to 09.

## Where everything lives

- **Build rules / protocol:** [`Prompts/BUILD-PROTOCOL.md`](./Prompts/BUILD-PROTOCOL.md)
- **Shared build context:** [`Prompts/_SHARED-CONTEXT.md`](./Prompts/_SHARED-CONTEXT.md)
- **Per-feature build prompts:** [`Prompts/00`–`09`](./Prompts/)
- **Architecture decisions:** [`docs/adr/`](./docs/adr/) (0001 tenancy, 0002 execution, 0003 AI)
- **Domain glossary:** [`CONTEXT.md`](./CONTEXT.md)
- **Code review deliverable:** [`REVIEW.md`](./REVIEW.md) (pending the flawed snippet)
