"""Authentication endpoints: register, login, refresh, logout, me."""

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth.dependencies import Principal, get_current_principal, get_db, get_tenant_db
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
from app.config import get_settings
from app.db import Database, TenantDB, format_dt, utc_now
from app.models import RefreshToken, Role, Tenant, User

router = APIRouter(prefix="/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials"
)

_REFRESH_COOKIE_NAME = "refresh_token"
_REFRESH_COOKIE_PATH = "/api/auth"
_REFRESH_GRACE_PERIOD = timedelta(seconds=10)


def _set_refresh_cookie(response: Response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key=_REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite="strict",
        path=_REFRESH_COOKIE_PATH,
        max_age=cfg.refresh_token_expire_days * 86400,
    )


async def _issue_tokens(
    db: Database, *, user_id: uuid.UUID, tenant_id: uuid.UUID, role: Role
) -> TokenResponse:
    cfg = get_settings()
    access = create_access_token(user_id=user_id, tenant_id=tenant_id, role=role)
    refresh = generate_refresh_token()
    now = utc_now()
    expires_at = now + timedelta(days=cfg.refresh_token_expire_days)
    await db.execute(
        """
        INSERT INTO refresh_tokens (id, user_id, tenant_id, token_hash, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            str(user_id),
            str(tenant_id),
            hash_refresh_token(refresh),
            format_dt(expires_at),
            format_dt(now),
        ),
    )
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.post("/register", response_model=AccessTokenOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    response: Response,
    db: Database = Depends(get_db),
) -> AccessTokenOut:
    existing = await db.fetch_one(
        "SELECT id FROM tenants WHERE slug = ?",
        (body.tenant_slug,),
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tenant slug already taken",
        )

    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    now_str = format_dt(utc_now())
    pw_hash = await hash_password(body.admin_password)

    await db.batch(
        [
            (
                "INSERT INTO tenants (id, name, slug, created_at) VALUES (?, ?, ?, ?)",
                (str(tenant_id), body.tenant_name, body.tenant_slug, now_str),
            ),
            (
                """
                INSERT INTO users (id, tenant_id, email, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(user_id),
                    str(tenant_id),
                    body.admin_email,
                    pw_hash,
                    Role.ADMIN.value,
                    now_str,
                ),
            ),
        ]
    )

    tokens = await _issue_tokens(db, user_id=user_id, tenant_id=tenant_id, role=Role.ADMIN)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


@router.post("/login", response_model=AccessTokenOut)
async def login(
    body: LoginRequest,
    response: Response,
    db: Database = Depends(get_db),
) -> AccessTokenOut:
    tenant_row = await db.fetch_one(
        "SELECT * FROM tenants WHERE slug = ?",
        (body.tenant_slug,),
    )
    if tenant_row is None:
        raise _INVALID_CREDENTIALS
    tenant = Tenant.from_row(tenant_row)

    user_row = await db.fetch_one(
        "SELECT * FROM users WHERE tenant_id = ? AND email = ?",
        (str(tenant.id), body.email),
    )
    if user_row is None:
        raise _INVALID_CREDENTIALS
    user = User.from_row(user_row)
    if not await verify_password(body.password, user.password_hash):
        raise _INVALID_CREDENTIALS

    tokens = await _issue_tokens(db, user_id=user.id, tenant_id=tenant.id, role=user.role)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


def _require_refresh_cookie(request: Request) -> str:
    token = request.cookies.get(_REFRESH_COOKIE_NAME)
    if not token:
        raise _INVALID_CREDENTIALS
    return token


@router.post("/refresh", response_model=AccessTokenOut)
async def refresh(
    request: Request,
    response: Response,
    db: Database = Depends(get_db),
) -> AccessTokenOut:
    token_hash = hash_refresh_token(_require_refresh_cookie(request))
    row_dict = await db.fetch_one(
        "SELECT * FROM refresh_tokens WHERE token_hash = ?",
        (token_hash,),
    )
    now = utc_now()
    if row_dict is None:
        raise _INVALID_CREDENTIALS
    row = RefreshToken.from_row(row_dict)
    if row.expires_at < now:
        raise _INVALID_CREDENTIALS

    within_grace = (
        row.revoked_at is not None and now - row.revoked_at < _REFRESH_GRACE_PERIOD
    )
    if row.revoked_at is not None and not within_grace:
        raise _INVALID_CREDENTIALS

    if row.revoked_at is None:
        await db.execute(
            "UPDATE refresh_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (format_dt(now), str(row.id)),
        )

    user_row = await db.fetch_one(
        "SELECT * FROM users WHERE id = ?",
        (str(row.user_id),),
    )
    if user_row is None:
        raise _INVALID_CREDENTIALS
    user = User.from_row(user_row)

    tokens = await _issue_tokens(db, user_id=user.id, tenant_id=user.tenant_id, role=user.role)
    _set_refresh_cookie(response, tokens.refresh_token)
    return AccessTokenOut(access_token=tokens.access_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    db: Database = Depends(get_db),
) -> None:
    token = request.cookies.get(_REFRESH_COOKIE_NAME)
    if token:
        token_hash = hash_refresh_token(token)
        now_str = format_dt(utc_now())
        await db.execute(
            """
            UPDATE refresh_tokens
            SET revoked_at = ?, expires_at = ?
            WHERE token_hash = ? AND revoked_at IS NULL
            """,
            (now_str, now_str, token_hash),
        )
    cfg = get_settings()
    response.delete_cookie(
        key=_REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite="strict",
    )


@router.get("/me", response_model=MeResponse)
async def me(
    principal: Principal = Depends(get_current_principal),
    db: TenantDB = Depends(get_tenant_db),
) -> MeResponse:
    row = await db.fetch_one(
        "SELECT * FROM users WHERE id = ? AND tenant_id = ?",
        (str(principal.user_id), db.tenant_id_str),
    )
    if row is None:
        raise _INVALID_CREDENTIALS
    user = User.from_row(row)
    return MeResponse(
        user_id=str(principal.user_id),
        tenant_id=str(principal.tenant_id),
        email=user.email,
        role=principal.role.value,
    )
