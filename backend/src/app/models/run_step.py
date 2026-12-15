from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import load_json, parse_dt


class StepType(enum.StrEnum):
    HTTP = "http"
    SCRIPT = "script"
    DELAY = "delay"
    CONDITIONAL = "conditional"


class StepStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


@dataclass
class RunStep:
    id: uuid.UUID
    tenant_id: uuid.UUID
    run_id: uuid.UUID
    step_key: str
    type: StepType
    status: StepStatus
    attempts: int
    started_at: datetime | None
    finished_at: datetime | None
    output: dict[str, Any] | None
    error: str | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> RunStep:
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            run_id=uuid.UUID(row["run_id"]),
            step_key=row["step_key"],
            type=StepType(row["type"]),
            status=StepStatus(row["status"]),
            attempts=int(row["attempts"]),
            started_at=parse_dt(row.get("started_at")),
            finished_at=parse_dt(row.get("finished_at")),
            output=load_json(row.get("output")),
            error=row.get("error"),
        )
