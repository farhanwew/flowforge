from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import parse_dt


@dataclass
class Schedule:
    id: uuid.UUID
    tenant_id: uuid.UUID
    workflow_id: uuid.UUID
    cron_expr: str
    timezone: str
    active: bool
    last_fired_at: datetime | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Schedule:
        created_at = parse_dt(row["created_at"])
        assert created_at is not None
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            workflow_id=uuid.UUID(row["workflow_id"]),
            cron_expr=row["cron_expr"],
            timezone=row["timezone"],
            active=bool(row["active"]),
            last_fired_at=parse_dt(row.get("last_fired_at")),
            created_at=created_at,
        )
