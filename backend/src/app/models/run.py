from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import load_json, parse_dt


class RunStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class TriggerType(enum.StrEnum):
    MANUAL = "manual"
    SCHEDULE = "schedule"
    WEBHOOK = "webhook"


@dataclass
class Run:
    id: uuid.UUID
    tenant_id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_version_id: uuid.UUID
    status: RunStatus
    trigger_type: TriggerType
    trigger_payload: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    locked_at: datetime | None
    heartbeat_at: datetime | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Run:
        created_at = parse_dt(row["created_at"])
        assert created_at is not None
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            workflow_id=uuid.UUID(row["workflow_id"]),
            workflow_version_id=uuid.UUID(row["workflow_version_id"]),
            status=RunStatus(row["status"]),
            trigger_type=TriggerType(row["trigger_type"]),
            trigger_payload=load_json(row.get("trigger_payload")),
            started_at=parse_dt(row.get("started_at")),
            finished_at=parse_dt(row.get("finished_at")),
            error=row.get("error"),
            locked_at=parse_dt(row.get("locked_at")),
            heartbeat_at=parse_dt(row.get("heartbeat_at")),
            created_at=created_at,
        )
