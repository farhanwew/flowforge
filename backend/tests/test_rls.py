"""RLS isolation — the edge case Prompts/01-data-layer.md calls out as the
classic leak. Two variants, both required:

  (a) app.tenant_id set to tenant A while tenant B's rows exist — only A's
      rows come back (cross-tenant isolation).
  (b) app.tenant_id never set at all — zero rows come back, not an error and
      not everyone's rows (fail-closed). This is what actually proves FORCE
      ROW LEVEL SECURITY and the two-arg current_setting() are wired
      correctly; a test that only checks "no error" or that only exercises
      the app-layer-filtered path proves nothing about the policy itself.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def test_rls_isolates_by_tenant(app_engine: AsyncEngine, two_tenants_with_users):
    tenant_a_id, tenant_b_id = two_tenants_with_users

    async with app_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tenant_a_id)},
            )
            rows = (await conn.execute(text("SELECT email FROM users"))).fetchall()

    emails = {r[0] for r in rows}
    assert emails == {"user@a.test"}, "tenant A's session must see only tenant A's rows"


async def test_rls_fails_closed_when_tenant_id_unset(
    app_engine: AsyncEngine, two_tenants_with_users
):
    # app.tenant_id is deliberately never set on this connection/transaction.
    async with app_engine.connect() as conn:
        async with conn.begin():
            rows = (await conn.execute(text("SELECT email FROM users"))).fetchall()

    assert rows == [], (
        "an unscoped connection must see ZERO rows (fail closed), not everyone's "
        "rows and not an error — this is the test that actually proves FORCE ROW "
        "LEVEL SECURITY is doing something, since a superuser/owner session or a "
        "missing FORCE would silently return all rows here instead."
    )


async def test_rls_write_requires_matching_tenant_id(
    app_engine: AsyncEngine, two_tenants_with_users
):
    """The WITH CHECK half of the policy: an insert claiming tenant A's id
    while app.tenant_id is set to tenant B must be rejected, not silently
    written under the wrong tenant."""
    tenant_a_id, tenant_b_id = two_tenants_with_users

    async with app_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tenant_b_id)},
            )
            try:
                await conn.execute(
                    text(
                        "INSERT INTO users (id, tenant_id, email, password_hash, role) "
                        "VALUES (:id, :tenant_id, 'sneaky@x.test', 'x', 'admin')"
                    ),
                    {"id": str(uuid.uuid4()), "tenant_id": str(tenant_a_id)},
                )
                raised = False
            except Exception:
                raised = True
                await conn.rollback()

    assert raised, (
        "inserting a row tagged tenant A while app.tenant_id=B must violate the "
        "policy's WITH CHECK clause, not succeed"
    )
