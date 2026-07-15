"""Per-request FastAPI dependencies: verify the bearer token, bridge its
tenant_id claim into RLS via tenant_scoped_session, and enforce RBAC.
tenant_id is read ONLY from the verified token here — never from the request
body/params/query — that's the single invariant this whole module exists to
guarantee."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.permissions import Permission, role_has_permission
from app.auth.security import TokenError, decode_access_token
from app.db import tenant_scoped_session
from app.models import Role

_bearer_scheme = HTTPBearer()


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: Role


async def get_current_principal(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
) -> Principal:
    try:
        claims = decode_access_token(credentials.credentials)
        return Principal(
            user_id=uuid.UUID(claims["sub"]),
            tenant_id=uuid.UUID(claims["tenant_id"]),
            role=Role(claims["role"]),
        )
    except (TokenError, ValueError) as exc:
        # ValueError covers malformed UUIDs / an unrecognized role value in
        # the claims — both mean "don't trust this token", same as TokenError.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_tenant_db(
    principal: Principal = Depends(get_current_principal),
) -> AsyncIterator[AsyncSession]:
    async with tenant_scoped_session(principal.tenant_id) as session:
        yield session


def require(permission: Permission):
    """Route dependency factory: `Depends(require(Permission.WORKFLOW_WRITE))`.
    Server-side only — the API must 403 regardless of what the UI shows."""

    async def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not role_has_permission(principal.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role '{principal.role.value}' lacks permission '{permission.value}'",
            )
        return principal

    return _check
