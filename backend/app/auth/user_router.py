"""Admin user management: create, list, delete tenant users. Admin-only,
USER_MANAGE permission. Password set directly by the admin (no email/SMTP
infrastructure — consistent with app/seed.py). See
Prompts/08-workflow-completeness.md item 13."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal, get_tenant_db, require
from app.auth.permissions import Permission
from app.auth.security import hash_password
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
    db: AsyncSession = Depends(get_tenant_db),
) -> UserOut:
    existing = await db.scalar(
        select(User).where(User.tenant_id == principal.tenant_id, User.email == body.email)
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"a user with email '{body.email}' already exists in this tenant",
        )

    user = User(
        tenant_id=principal.tenant_id,
        email=body.email,
        password_hash=hash_password(body.password),
        role=body.role,
    )
    db.add(user)
    await db.flush()
    return _user_out(user)


@router.get("/users", response_model=list[UserOut])
async def list_users(
    principal: Principal = Depends(require(Permission.USER_MANAGE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[UserOut]:
    rows = (
        await db.scalars(
            select(User)
            .where(User.tenant_id == principal.tenant_id)
            .order_by(User.created_at.desc())
        )
    ).all()
    return [_user_out(u) for u in rows]


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: uuid.UUID,
    principal: Principal = Depends(require(Permission.USER_MANAGE)),
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    if user_id == principal.user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="cannot delete yourself")

    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user not found")

    # Prevent deleting the last admin
    admin_count = await db.scalar(
        select(User).where(
            User.tenant_id == principal.tenant_id,
            User.role == Role.ADMIN,
            User.id != user_id,
        )
    )
    if user.role == Role.ADMIN and admin_count is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="cannot delete the last admin user in this tenant",
        )

    await db.delete(user)
