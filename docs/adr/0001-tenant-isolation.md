# Tenant isolation: shared schema with `tenant_id` + Postgres RLS

**Status:** accepted

We isolate tenants using a **single shared database and schema**, where every
tenant-owned table carries a `tenant_id` column and every query filters on it. As
defense-in-depth we enable **Postgres Row-Level Security (RLS)**, with policies keyed off
a per-request `SET LOCAL app.tenant_id`, so a forgotten application-layer filter cannot
leak data across tenants.

## Why

The spec requires strict tenant separation on a 4-day MVP budget. Shared-schema is the
fastest to build and migrate (one set of tables, one Alembic history), and RLS turns the
"every query must be scoped" rule from a discipline the developer must never violate into
a database-enforced invariant. This gives a demonstrable, testable isolation story without
operational overhead.

## Considered and rejected

- **Schema-per-tenant** — better blast-radius isolation, but migrations must fan out across
  N schemas and provisioning grows heavy. Over-engineered for the MVP.
- **Database-per-tenant** — strongest isolation, heaviest ops. Out of scope.

Both are recorded as the **scale-up path** if per-tenant blast radius or noisy-neighbor
concerns ever justify the operational cost.

## Consequences

- Every tenant-owned table must have `tenant_id NOT NULL` and an RLS policy.
- Each request must set `app.tenant_id` inside its transaction before touching data.
- Cross-tenant admin/reporting queries (if ever needed) must explicitly bypass RLS via a
  privileged role — a deliberate, auditable exception rather than the default.
