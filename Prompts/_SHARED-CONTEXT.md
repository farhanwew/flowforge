# FlowForge — Shared Build Context

> Every feature-branch prompt in this folder references this file. It captures the
> locked, project-wide decisions so each build session starts with full context.
> `APP_DETAILS.md` remains the authoritative spec; this file records *how* we chose
> to satisfy it.

## Locked stack decisions

| Layer | Choice | One-line rationale |
|---|---|---|
| Backend language | **Python 3.12** | Primary language of the author — max velocity + confidence on a 4-day clock. |
| API framework | **FastAPI (async)** | pydantic validation, auto OpenAPI, DI, native async for the engine. |
| ORM / migrations | **SQLAlchemy 2.0 async + asyncpg / Alembic** | Async matches FastAPI; Alembic covers the required safe-migration script. |
| Relational DB | **PostgreSQL** | JSONB for DAG definitions, mature, single dependency. |
| Log store | **Same Postgres, separate append-only time-partitioned table** *(see 01)* | Hot/cold split without operating a second datastore; migration path documented. |
| Tenancy | **Shared DB / shared schema, `tenant_id` on every row + Postgres RLS** | App-layer scoping for correctness, RLS for defense-in-depth. See ADR 0001. |
| Frontend | **React + TypeScript (Vite SPA)** | Plain client-side SPA (not Next.js — no SSR need, FastAPI is the only backend). TS types generated from FastAPI OpenAPI → single-sourced contract. |
| UI kit | **Tailwind + shadcn/ui**, TanStack Query, React Flow | shadcn = polished dashboard fast (copy-in, no lock-in); TanStack Query = caching+optimistic UI; React Flow = DAG viz. |
| Real-time transport | **SSE (Server-Sent Events)** | One-way server→client push; plain HTTP, auto-reconnect, no extra infra. |
| Repo shape | **Monorepo** (`backend/`, `web/`, `infra/`, `Prompts/`) | One repo, docker-compose spins up the whole stack. |

⚠ = decision still being finalized during planning; the owning branch prompt carries the detail.

## The API contract rule

pydantic models are the **single source of truth**. The frontend's TypeScript types are
**generated** from FastAPI's OpenAPI schema (`openapi-typescript`). Never hand-write a
type on the frontend that duplicates a backend model.

## Cross-cutting non-negotiables (apply to every branch)

- **Tenant scoping on *every* query** — no query touches a table without a tenant filter.
- **Authorization server-side** — RBAC enforced at the API layer, never UI-only.
- **Input validated + sanitized** — pydantic at the boundary; parameterized SQL only.
- **Scope discipline** — for each concern, decide *build now / stub with comment /
  out-of-scope* and state why. This is a 4-day MVP, not Google scale.

## Git workflow (section F)

- One feature branch per prompt file, atomic commits, a self-authored PR with a real
  description (context, what changed, how tested, trade-offs).
- Use `rtk` prefix on git/test/build commands per author's global convention.

## Review pass — run before calling any slice done

- [ ] **Correctness**: happy path + the 3 nastiest edge cases for *this* component.
- [ ] **Failure modes**: on error/timeout/partial state — recoverable?
- [ ] **Security**: authz server-side? Tenant scoping on every query? Input validated?
- [ ] **Data**: any N+1? `EXPLAIN` on hot queries? Indexes where they matter?
- [ ] **Contracts**: does this break assumptions other components make?
- [ ] **Tests**: does a test actually fail if the core behavior breaks?
- [ ] **Scope sanity**: MVP-right amount of engineering, or gold-plating?

Skip a check *explicitly* (one-line reason) when it doesn't apply.
