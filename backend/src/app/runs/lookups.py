"""Shared run lookup helper — always filters by tenant_id, 404 never 403."""

import uuid

from fastapi import HTTPException, status

from app.db import TenantDB
from app.models import Run


async def get_visible_run_or_404(db: TenantDB, run_id: uuid.UUID) -> Run:
    row = await db.fetch_one(
        "SELECT * FROM runs WHERE id = ? AND tenant_id = ?",
        (str(run_id), db.tenant_id_str),
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return Run.from_row(row)
