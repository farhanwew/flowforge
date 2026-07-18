-- Manual proof that Row-Level Security actually isolates tenants at the
-- database level, independent of any application code. Run this against a
-- seeded dev database (docker compose exec api python -m app.seed) as the
-- restricted `flowforge_app` role -- NOT the `flowforge` superuser, which
-- always bypasses RLS regardless of policy (see backend/app/config.py and
-- backend/app/db.py's tenant_scoped_session).
--
--   docker compose exec db psql -U flowforge_app -d flowforge

-- 1. With no tenant context set, RLS-scoped tables return zero rows, not an
--    error -- the policy has nothing to match against, which is the correct
--    fail-closed behavior (a forgotten SET LOCAL must never leak all tenants'
--    data, only show none).
SELECT count(*) AS visible_with_no_tenant_set FROM workflows;
-- expect: 0

-- 2. Set the session to tenant A (see `select id, slug from tenants;` for
--    real ids from your seed) and confirm only that tenant's rows are
--    visible.
SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants WHERE slug = 'flowforge'), true);
SELECT count(*) AS visible_as_flowforge FROM workflows;
-- expect: > 0 (the seeded flowforge workflow)

-- 3. Switch to a tenant that has no data and confirm isolation -- zero rows,
--    not an error, not another tenant's rows.
SELECT set_config('app.tenant_id', gen_random_uuid()::text, true);
SELECT count(*) AS visible_as_unknown_tenant FROM workflows;
-- expect: 0

-- 4. The same policy applies to every RLS-scoped table -- runs, run_steps,
--    execution_logs, schedules, users, workflow_versions. Spot-check a
--    second one:
SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants WHERE slug = 'flowforge'), true);
SELECT count(*) AS runs_visible_as_flowforge FROM runs;

-- 5. Confirm superuser bypass is real (this is *why* the app must never
--    connect as `flowforge`/POSTGRES_USER for request-serving code) --
--    reconnect as the superuser and note RLS is silently ignored:
--
--   docker compose exec db psql -U flowforge -d flowforge
--   SELECT count(*) FROM workflows;   -- returns ALL tenants' rows, no SET needed
