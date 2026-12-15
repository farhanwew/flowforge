from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import parse_dt


@dataclass
class Workflow:
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    description: str | None
    current_version_id: uuid.UUID | None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    is_active: bool
    lock_version: int
    webhook_token: uuid.UUID | None
    webhook_secret: str | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Workflow:
        created_at = parse_dt(row["created_at"])
        updated_at = parse_dt(row["updated_at"])
        assert created_at is not None and updated_at is not None
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            name=row["name"],
            description=row.get("description"),
            current_version_id=(
                uuid.UUID(row["current_version_id"]) if row.get("current_version_id") else None
            ),
            created_by=uuid.UUID(row["created_by"]),
            created_at=created_at,
            updated_at=updated_at,
            deleted_at=parse_dt(row.get("deleted_at")),
            is_active=bool(row["is_active"]),
            lock_version=int(row["lock_version"]),
            webhook_token=(
                uuid.UUID(row["webhook_token"]) if row.get("webhook_token") else None
            ),
            webhook_secret=row.get("webhook_secret"),
        )
