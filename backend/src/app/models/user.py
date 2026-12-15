from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import parse_dt


class Role(enum.StrEnum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


@dataclass
class User:
    id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    password_hash: str
    role: Role
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> User:
        dt = parse_dt(row["created_at"])
        assert dt is not None
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            email=row["email"],
            password_hash=row["password_hash"],
            role=Role(row["role"]),
            created_at=dt,
        )
