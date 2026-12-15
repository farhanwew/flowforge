from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import parse_dt


@dataclass
class RefreshToken:
    id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    token_hash: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> RefreshToken:
        expires_at = parse_dt(row["expires_at"])
        created_at = parse_dt(row["created_at"])
        assert expires_at is not None and created_at is not None
        return cls(
            id=uuid.UUID(row["id"]),
            user_id=uuid.UUID(row["user_id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            token_hash=row["token_hash"],
            expires_at=expires_at,
            revoked_at=parse_dt(row.get("revoked_at")),
            created_at=created_at,
        )
