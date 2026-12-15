"""Admin user management: create, list, delete tenant users."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.auth.security import hash_password
from app.db import TenantDB, format_dt, utc_now
from app.models import Role, User

router = APIRouter(tags=["users"])


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=200)
    role: Role = Field(default=Role.EDITOR)


class UserOut(BaseModel):
    id: str
    email: str
    role: str
    created_at: datetime


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=str(user.id),
        email=user.email,
        role=user.role.value,
        created_at=user.created_at,
    )


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: CreateUserRequest,
    principal: Principal = Depends(require(Permission.USER_MANAGE)),
    db: TenantDB = Depends(get_tenant_db),
) -> UserOut:
    existing = await db.fetch_one(
        "SELECT id FROM users WHERE tenant_id = ? AND email = ?",
        (db.tenant_id_str, body.email),
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"a user with email '{body.email}' already exists in this tenant",
        )

    user_id = uuid.uuid4()
    now = utc_now()
    pw_hash = await hash_password(body.password)
    await db.execute(
        """
        INSERT INTO users (id, tenant_id, email, password_hash, role, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (str(user_id), db.tenant_id_str, body.email, pw_hash, body.role.value, format_dt(now)),
    )
    user = User(
        id=user_id,
        tenant_id=principal.tenant_id,
        email=body.email,
        password_hash=pw_hash,
        role=body.role,
        created_at=now,
    )
    return _user_out(user)


@router.get("/users", response_model=list[UserOut])
async def list_users(
    principal: Principal = Depends(require(Permission.USER_MANAGE)),
    db: TenantDB = Depends(get_tenant_db),
) -> list[UserOut]:
    rows = await db.fetch_all(
        "SELECT * FROM users WHERE tenant_id = ? ORDER BY created_at DESC",
        (db.tenant_id_str,),
    )
    return [_user_out(User.from_row(r)) for r in rows]


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.USER_MANAGE)),
    db: TenantDB = Depends(get_tenant_db),
) -> None:
    if user_id == principal.user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="cannot delete yourself")

    row = await db.fetch_one(
        "SELECT * FROM users WHERE id = ? AND tenant_id = ?",
        (str(user_id), db.tenant_id_str),
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user not found")
    user = User.from_row(row)

    if user.role == Role.ADMIN:
        other_admin = await db.fetch_one(
            "SELECT id FROM users WHERE tenant_id = ? AND role = ? AND id != ? LIMIT 1",
            (db.tenant_id_str, Role.ADMIN.value, str(user_id)),
        )
        if other_admin is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                detail="cannot delete the last admin user in this tenant",
            )

    await db.execute(
        "DELETE FROM users WHERE id = ? AND tenant_id = ?",
        (str(user_id), db.tenant_id_str),
    )
