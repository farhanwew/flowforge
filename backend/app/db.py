import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings

# Runtime engine — connects as the restricted `flowforge_app` role, subject to
# RLS unconditionally (it's neither the table owner nor a superuser).
engine: AsyncEngine = create_async_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

# Admin engine — connects as the superuser/owner. Used only for migrations and
# seeding, never for request-serving code (that would bypass RLS entirely).
admin_engine: AsyncEngine = create_async_engine(settings.admin_database_url, pool_pre_ping=True)
AdminSessionLocal = async_sessionmaker(admin_engine, expire_on_commit=False)


@asynccontextmanager
async def tenant_scoped_session(tenant_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
    """A session whose transaction has `app.tenant_id` set, activating the RLS
    policies. `SET LOCAL` only affects the current transaction, so every query
    made through the yielded session — using the app runtime engine — is scoped.

    This is the mechanism branch 03's per-request dependency wraps; it lives
    here because it's fundamentally a data-layer/RLS concern, not an auth one.
    """
    async with SessionLocal() as session:
        async with session.begin():
            # `SET LOCAL x = $1` is rejected by Postgres — SET is a utility
            # statement that doesn't accept bind parameters over the extended
            # query protocol (asyncpg/psycopg both hit this). set_config(...)
            # is a normal function call and does the same job (third arg
            # `true` = local to the transaction, same as SET LOCAL).
            await session.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(tenant_id)},
            )
            yield session
