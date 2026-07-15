import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings
from app.models import Role, User
from app.models.tenant import Tenant


@pytest_asyncio.fixture
async def admin_session() -> AsyncIterator[AsyncSession]:
    """Connects as the superuser/owner — bypasses RLS unconditionally. Used
    only to arrange cross-tenant fixture data; never to assert isolation
    (that would prove nothing, since RLS wouldn't be in effect)."""
    engine = create_async_engine(settings.admin_database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def app_engine():
    """The restricted `flowforge_app` role — the same one the API and this
    test's assertions must go through for an RLS test to mean anything."""
    engine = create_async_engine(settings.database_url)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def two_tenants_with_users(admin_session: AsyncSession):
    """Two tenants, each with one user, created via the admin (RLS-bypassing)
    connection — the correct way to arrange fixture data that spans tenants,
    since no single app.tenant_id could see both while scoped."""
    tenant_a = Tenant(name="Tenant A", slug=f"tenant-a-{uuid.uuid4().hex[:8]}")
    tenant_b = Tenant(name="Tenant B", slug=f"tenant-b-{uuid.uuid4().hex[:8]}")
    admin_session.add_all([tenant_a, tenant_b])
    await admin_session.flush()

    user_a = User(
        tenant_id=tenant_a.id,
        email="user@a.test",
        password_hash="x",
        role=Role.ADMIN,
    )
    user_b = User(
        tenant_id=tenant_b.id,
        email="user@b.test",
        password_hash="x",
        role=Role.ADMIN,
    )
    admin_session.add_all([user_a, user_b])
    await admin_session.commit()

    return tenant_a.id, tenant_b.id
