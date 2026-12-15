from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import load_json, parse_dt


class LogLevel(enum.StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass
class ExecutionLog:
    id: uuid.UUID
    ts: datetime
    tenant_id: uuid.UUID
    run_id: uuid.UUID
    step_key: str
    level: LogLevel
    message: str
    log_metadata: dict[str, Any] | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ExecutionLog:
        ts = parse_dt(row["ts"])
        assert ts is not None
        return cls(
            id=uuid.UUID(row["id"]),
            ts=ts,
            tenant_id=uuid.UUID(row["tenant_id"]),
            run_id=uuid.UUID(row["run_id"]),
            step_key=row["step_key"],
            level=LogLevel(row["level"]),
            message=row["message"],
            log_metadata=load_json(row.get("metadata")),
        )
