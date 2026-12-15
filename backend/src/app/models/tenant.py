from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import parse_dt


@dataclass
class Tenant:
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Tenant:
        dt = parse_dt(row["created_at"])
        assert dt is not None
        return cls(
            id=uuid.UUID(row["id"]),
            name=row["name"],
            slug=row["slug"],
            created_at=dt,
        )
