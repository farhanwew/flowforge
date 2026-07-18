"""Login/refresh/logout run their credential/token lookups on the ADMIN
connection deliberately — before a tenant is known (login) or before the
token has been resolved to one (refresh), a `flowforge_app` connection with
no app.tenant_id set would see zero rows under RLS (fail-closed, branch 01's
whole point) and every login would silently fail. See
Prompts/03-api-auth.md. Every other endpoint in this app uses
get_tenant_db / tenant_scoped_session instead."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_current_principal, get_tenant_db
from app.auth.schemas import (
    AccessTokenOut,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
)
from app.auth.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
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

# Name and Path shared by every set_cookie/delete_cookie call below --
# Path=/api/auth scopes the cookie to only the three endpoints that need
# it (refresh, logout, and the browser attaching it on those requests),
# not every API call. See Prompts/20-httponly-refresh-cookie.md.
_REFRESH_COOKIE_NAME = "refresh_token"
_REFRESH_COOKIE_PATH = "/api/auth"


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=_REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=_REFRESH_COOKIE_PATH,
        max_age=settings.refresh_token_expire_days * 86400,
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


@router.post("/register", response_model=AccessTokenOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, response: Response) -> AccessTokenOut:
    async with AdminSessionLocal() as session:
        existing = await session.scalar(
            select(Tenant).where(Tenant.slug == body.tenant_slug)
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Tenant slug already taken",
            )
        async with session.begin():
            tenant = Tenant(name=body.tenant_name, slug=body.tenant_slug)
            session.add(tenant)
            await session.flush()
            admin = User(
                tenant_id=tenant.id,
                email=body.admin_email,
                password_hash=hash_password(body.admin_password),
                role=Role.ADMIN,
            )
            session.add(admin)
            await session.flush()
            tenant_id, user_id, role = tenant.id, admin.id, admin.role
    tokens = await _issue_tokens(user_id=user_id, tenant_id=tenant_id, role=role)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


@router.post("/login", response_model=AccessTokenOut)
async def login(body: LoginRequest, response: Response) -> AccessTokenOut:
    async with AdminSessionLocal() as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.slug == body.tenant_slug))
        if tenant is None:
            raise _INVALID_CREDENTIALS
        user = await session.scalar(
            select(User).where(User.tenant_id == tenant.id, User.email == body.email)
        )
        if user is None or not verify_password(body.password, user.password_hash):
            raise _INVALID_CREDENTIALS
    tokens = await _issue_tokens(user_id=user.id, tenant_id=tenant.id, role=user.role)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


# A rotated-away token still authenticates for this long after its own
# rotation -- covers the legitimate race where a client's own reload
# destroys the JS context between "server committed the rotation" and
# "client persisted the new token to localStorage" (e.g. rapid repeated
# hard refreshes), which otherwise reads back the now-revoked old token on
# the next load and force-logs-out a still-valid session. Single-digit
# seconds, not minutes: wide enough for a network round trip, narrow
# enough that a genuinely stolen old token is only usable for a few
# seconds after the legitimate client rotated away from it.
_REFRESH_GRACE_PERIOD = timedelta(seconds=10)


def _require_refresh_cookie(request: Request) -> str:
    token = request.cookies.get(_REFRESH_COOKIE_NAME)
    if not token:
        raise _INVALID_CREDENTIALS
    return token


@router.post("/refresh", response_model=AccessTokenOut)
async def refresh(request: Request, response: Response) -> AccessTokenOut:
    token_hash = hash_refresh_token(_require_refresh_cookie(request))
    async with AdminSessionLocal() as session:
        async with session.begin():
            row = await session.scalar(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash)
            )
            now = datetime.now(UTC)
            if row is None or row.expires_at < now:
                raise _INVALID_CREDENTIALS
            within_grace = (
                row.revoked_at is not None and now - row.revoked_at < _REFRESH_GRACE_PERIOD
            )
            if row.revoked_at is not None and not within_grace:
                raise _INVALID_CREDENTIALS
            if row.revoked_at is None:
                # First use of this token: rotate it now, same as before.
                # A replay within the grace window skips this -- it's
                # already revoked, re-setting revoked_at would just move
                # the grace window forward on every replay.
                row.revoked_at = now
            user = await session.get(User, row.user_id)
            if user is None:
                raise _INVALID_CREDENTIALS
            user_id, tenant_id, role = user.id, user.tenant_id, user.role
    tokens = await _issue_tokens(user_id=user_id, tenant_id=tenant_id, role=role)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response) -> None:
    token = request.cookies.get(_REFRESH_COOKIE_NAME)
    if token:
        token_hash = hash_refresh_token(token)
        async with AdminSessionLocal() as session:
            async with session.begin():
                row = await session.scalar(
                    select(RefreshToken).where(RefreshToken.token_hash == token_hash)
                )
                if row is not None and row.revoked_at is None:
                    now = datetime.now(UTC)
                    row.revoked_at = now
                    # Also backdate expires_at -- /refresh's grace-period
                    # check (_REFRESH_GRACE_PERIOD) only looks at
                    # revoked_at recency, which exists to tolerate a
                    # client's own reload race, not to give a logged-out
                    # token extra life. Setting expires_at here makes
                    # /refresh's unconditional `expires_at < now` check
                    # reject it regardless of the grace period -- an
                    # explicit logout is immediate and final.
                    row.expires_at = now
    response.delete_cookie(
        key=_REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    # Always 204, even if the token was already invalid/unknown/absent --
    # logout is idempotent and shouldn't leak whether a given token exists.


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
