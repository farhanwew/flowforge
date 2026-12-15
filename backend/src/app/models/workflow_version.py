from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import load_json, parse_dt


@dataclass
class WorkflowVersion:
    id: uuid.UUID
    tenant_id: uuid.UUID
    workflow_id: uuid.UUID
    version_number: int
    dag_definition: dict[str, Any]
    created_by: uuid.UUID
    source_version_id: uuid.UUID | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> WorkflowVersion:
        created_at = parse_dt(row["created_at"])
        assert created_at is not None
        return cls(
            id=uuid.UUID(row["id"]),
            tenant_id=uuid.UUID(row["tenant_id"]),
            workflow_id=uuid.UUID(row["workflow_id"]),
            version_number=int(row["version_number"]),
            dag_definition=load_json(row["dag_definition"]),
            created_by=uuid.UUID(row["created_by"]),
            source_version_id=(
                uuid.UUID(row["source_version_id"]) if row.get("source_version_id") else None
            ),
            created_at=created_at,
        )
