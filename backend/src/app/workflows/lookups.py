"""Shared lookup helpers for workflows and schedules routers."""

import uuid

from fastapi import HTTPException, status

from app.db import TenantDB
from app.models import Workflow


async def get_active_workflow_or_404(db: TenantDB, workflow_id: uuid.UUID) -> Workflow:
    row = await db.fetch_one(
        "SELECT * FROM workflows WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL",
        (str(workflow_id), db.tenant_id_str),
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="workflow not found")
    return Workflow.from_row(row)


async def get_user_emails(db: TenantDB, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    id_list = [str(uid) for uid in user_ids]
    placeholders = ",".join("?" for _ in id_list)
    rows = await db.fetch_all(
        f"SELECT id, email FROM users WHERE tenant_id = ? AND id IN ({placeholders})",
        (db.tenant_id_str, *id_list),
    )
    return {uuid.UUID(row["id"]): row["email"] for row in rows}


async def get_active_schedule_flags(
    db: TenantDB, workflow_ids: set[uuid.UUID]
) -> dict[uuid.UUID, bool]:
    flags, _ = await get_schedule_status_flags(db, workflow_ids)
    return flags


async def get_schedule_status_flags(
    db: TenantDB, workflow_ids: set[uuid.UUID]
) -> tuple[dict[uuid.UUID, bool], dict[uuid.UUID, bool]]:
    if not workflow_ids:
        return {}, {}
    id_list = [str(wid) for wid in workflow_ids]
    placeholders = ",".join("?" for _ in id_list)
    rows = await db.fetch_all(
        f"""
        SELECT workflow_id, active
        FROM schedules
        WHERE tenant_id = ? AND workflow_id IN ({placeholders})
        """,
        (db.tenant_id_str, *id_list),
    )
    any_schedule: set[uuid.UUID] = set()
    any_active: set[uuid.UUID] = set()
    for row in rows:
        wid = uuid.UUID(row["workflow_id"])
        any_schedule.add(wid)
        if bool(row["active"]):
            any_active.add(wid)
    paused_only = any_schedule - any_active
    active_flags = {wid: wid in any_active for wid in workflow_ids}
    paused_flags = {wid: wid in paused_only for wid in workflow_ids}
    return active_flags, paused_flags
