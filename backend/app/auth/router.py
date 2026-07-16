"""Login/refresh/logout run their credential/token lookups on the ADMIN
connection deliberately — before a tenant is known (login) or before the
token has been resolved to one (refresh), a `flowforge_app` connection with
no app.tenant_id set would see zero rows under RLS (fail-closed, branch 01's
whole point) and every login would silently fail. See
Prompts/03-api-auth.md. Every other endpoint in this app uses
get_tenant_db / tenant_scoped_session instead."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal, get_tenant_db
from app.auth.schemas import LoginRequest, MeResponse, RefreshRequest, TokenResponse
from app.auth.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.config import settings
from app.db import AdminSessionLocal
from app.models import RefreshToken, Role, User
from app.models.tenant import Tenant

router = APIRouter(prefix="/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials"
)


async def _issue_tokens(*, user_id, tenant_id, role: Role) -> TokenResponse:
    access = create_access_token(user_id=user_id, tenant_id=tenant_id, role=role)
    refresh = generate_refresh_token()
    async with AdminSessionLocal() as session:
        async with session.begin():
            session.add(
                RefreshToken(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    token_hash=hash_refresh_token(refresh),
                    expires_at=datetime.now(UTC)
                    + timedelta(days=settings.refresh_token_expire_days),
                )
            )
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    async with AdminSessionLocal() as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.slug == body.tenant_slug))
        if tenant is None:
            raise _INVALID_CREDENTIALS
        user = await session.scalar(
            select(User).where(User.tenant_id == tenant.id, User.email == body.email)
        )
        if user is None or not verify_password(body.password, user.password_hash):
            raise _INVALID_CREDENTIALS
    return await _issue_tokens(user_id=user.id, tenant_id=tenant.id, role=user.role)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest) -> TokenResponse:
    token_hash = hash_refresh_token(body.refresh_token)
    async with AdminSessionLocal() as session:
        async with session.begin():
            row = await session.scalar(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash)
            )
            now = datetime.now(UTC)
            if row is None or row.revoked_at is not None or row.expires_at < now:
                raise _INVALID_CREDENTIALS
            # Rotation: this token is single-use. Revoke it now, inside the
            # same transaction that validated it, so a replayed old refresh
            # token can never succeed even under a race.
            row.revoked_at = now
            user = await session.get(User, row.user_id)
            if user is None:
                raise _INVALID_CREDENTIALS
            user_id, tenant_id, role = user.id, user.tenant_id, user.role
    return await _issue_tokens(user_id=user_id, tenant_id=tenant_id, role=role)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: RefreshRequest) -> None:
    token_hash = hash_refresh_token(body.refresh_token)
    async with AdminSessionLocal() as session:
        async with session.begin():
            row = await session.scalar(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash)
            )
            if row is not None and row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
    # Always 204, even if the token was already invalid/unknown — logout is
    # idempotent and shouldn't leak whether a given token exists.


@router.get("/me", response_model=MeResponse)
async def me(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_tenant_db),
) -> MeResponse:
    # Goes through get_tenant_db (tenant_scoped_session), not the admin
    # connection, unlike login/refresh/logout above — by the time we're here
    # the token's tenant_id is verified, so this is the normal RLS-scoped
    # path every other authenticated endpoint in the app will use.
    user = await db.get(User, principal.user_id)
    if user is None:
        raise _INVALID_CREDENTIALS
    return MeResponse(
        user_id=str(principal.user_id),
        tenant_id=str(principal.tenant_id),
        email=user.email,
        role=principal.role.value,
    )
