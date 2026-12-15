"""Per-request FastAPI dependencies: verify the bearer token, bind its
tenant_id claim into TenantDB, and enforce RBAC. tenant_id is read ONLY from
the verified token here — never from the request body/params/query."""

import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.permissions import Permission, role_has_permission
from app.auth.security import TokenError, decode_access_token
from app.db import Database, TenantDB, get_current_db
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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_db() -> Database:
    return get_current_db()


async def get_tenant_db(
    principal: Principal = Depends(get_current_principal),
    db: Database = Depends(get_db),
) -> TenantDB:
    return TenantDB(db=db, tenant_id=principal.tenant_id)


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
