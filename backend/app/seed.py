"""Seed script: one tenant, three users (one per role), one sample workflow + version.

Deliberately runs through the app role (SessionLocal / tenant_scoped_session),
not the admin role — the same path production code uses. This exercises the
FORCE-RLS trap documented in Prompts/01-data-layer.md: `tenants` has no RLS
policy (it IS the isolation boundary, not a tenant-owned resource), so it can
be inserted into directly, but every other table requires `app.tenant_id` to
be SET LOCAL first or the RLS policy's WITH CHECK silently rejects the insert.

Run with: uv run python -m app.seed
"""

import asyncio

from sqlalchemy import select

from app.auth.security import hash_password
from app.db import SessionLocal, tenant_scoped_session
from app.models import Role, User, Workflow, WorkflowVersion
from app.models.tenant import Tenant

# Real argon2 hash of a known dev password so the seeded users are actually
# usable for local login/E2E testing (feat/api-auth). Dev-only credential —
# never used outside local/demo environments.
SEED_PASSWORD = "flowforge-dev-password"  # noqa: S105 — dev-only seed credential
SEED_PASSWORD_HASH = hash_password(SEED_PASSWORD)

SAMPLE_DAG = {
    "name": "sample-workflow",
    "timeout_ms": 60000,
    "steps": [
        {
            "id": "fetch",
            "type": "http",
            "depends_on": [],
            "config": {"method": "GET", "url": "https://example.com/api"},
            "retry": {"max_attempts": 3, "backoff": "exponential", "initial_delay_ms": 1000},
            "timeout_ms": 10000,
        },
        {
            "id": "wait",
            "type": "delay",
            "depends_on": ["fetch"],
            "config": {"duration_ms": 5000},
        },
    ],
}


async def seed() -> None:
    # tenants has no RLS policy — it's the isolation boundary itself, not a
    # tenant-owned resource — so this insert needs no app.tenant_id set.
    async with SessionLocal() as session:
        async with session.begin():
            existing = await session.scalar(select(Tenant).where(Tenant.slug == "acme"))
            if existing is not None:
                print(f"Tenant 'acme' already exists ({existing.id}) — skipping seed.")
                return
            tenant = Tenant(name="Acme Corp", slug="acme")
            session.add(tenant)
            await session.flush()
            tenant_id = tenant.id

    # Every table below IS tenant-owned; app.tenant_id must be SET LOCAL for
    # this transaction or the RLS policy's WITH CHECK rejects the insert.
    async with tenant_scoped_session(tenant_id) as session:
        admin = User(
            tenant_id=tenant_id,
            email="admin@acme.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.ADMIN,
        )
        editor = User(
            tenant_id=tenant_id,
            email="editor@acme.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.EDITOR,
        )
        viewer = User(
            tenant_id=tenant_id,
            email="viewer@acme.test",
            password_hash=SEED_PASSWORD_HASH,
            role=Role.VIEWER,
        )
        session.add_all([admin, editor, viewer])
        await session.flush()

        workflow = Workflow(
            tenant_id=tenant_id,
            name="Sample Workflow",
            description="Seeded example: fetch then wait.",
            created_by=admin.id,
        )
        session.add(workflow)
        await session.flush()

        version = WorkflowVersion(
            tenant_id=tenant_id,
            workflow_id=workflow.id,
            version_number=1,
            dag_definition=SAMPLE_DAG,
            created_by=admin.id,
        )
        session.add(version)
        await session.flush()

        workflow.current_version_id = version.id

    print(f"Seeded tenant '{tenant_id}' (acme) with 3 users and 1 workflow.")


if __name__ == "__main__":
    asyncio.run(seed())
