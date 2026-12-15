"""D1-backed SSE streams for live run progress and tenant-wide activity.

Replaces Postgres LISTEN/NOTIFY with lightweight bounded polling against D1.
Each stream stays open for up to `_MAX_STREAM_SECONDS` (default 25s) and closes
cleanly so Cloudflare Workers never hit request limits; `@microsoft/fetch-event-source`
on the frontend automatically reconnects and receives a fresh snapshot.
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator

from fastapi import Request

from app.db import Database

_TERMINAL_RUN_STATUSES = {"succeeded", "failed", "timed_out", "cancelled", "interrupted"}
_MAX_CONCURRENT_STREAMS = 100
_RUN_POLL_INTERVAL_SECONDS = 0.5
_TENANT_POLL_INTERVAL_SECONDS = 2.0
_MAX_STREAM_SECONDS = 25.0

_active_streams = 0


class TooManyStreamsError(Exception):
    pass


def check_stream_capacity() -> None:
    if _active_streams >= _MAX_CONCURRENT_STREAMS:
        raise TooManyStreamsError()


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _fetch_snapshot(db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID) -> dict:
    run_row = await db.fetch_one(
        "SELECT status FROM runs WHERE id = ? AND tenant_id = ?",
        (str(run_id), str(tenant_id)),
    )
    step_rows = await db.fetch_all(
        """
        SELECT step_key, status, attempts
        FROM run_steps
        WHERE run_id = ? AND tenant_id = ?
        ORDER BY step_key
        """,
        (str(run_id), str(tenant_id)),
    )
    return {
        "run_id": str(run_id),
        "run_status": run_row["status"] if run_row else None,
        "steps": [
            {
                "step_key": s["step_key"],
                "status": s["status"],
                "attempts": int(s["attempts"]),
            }
            for s in step_rows
        ],
    }


async def stream_run_events(
    request: Request, db: Database, tenant_id: uuid.UUID, run_id: uuid.UUID
) -> AsyncIterator[str]:
    global _active_streams
    _active_streams += 1
    deadline = time.monotonic() + _MAX_STREAM_SECONDS
    try:
        snapshot = await _fetch_snapshot(db, tenant_id, run_id)
        yield _sse_event("snapshot", snapshot)

        last_run_status = snapshot["run_status"]
        last_steps = {s["step_key"]: (s["status"], s["attempts"]) for s in snapshot["steps"]}

        if last_run_status in _TERMINAL_RUN_STATUSES:
            return

        last_keepalive = time.monotonic()
        while time.monotonic() < deadline:
            if await request.is_disconnected():
                return
            await asyncio.sleep(_RUN_POLL_INTERVAL_SECONDS)

            current = await _fetch_snapshot(db, tenant_id, run_id)
            emitted = False

            for step in current["steps"]:
                key = step["step_key"]
                sig = (step["status"], step["attempts"])
                if last_steps.get(key) != sig:
                    last_steps[key] = sig
                    yield _sse_event(
                        "delta",
                        {
                            "run_id": str(run_id),
                            "step_key": key,
                            "status": step["status"],
                            "attempts": step["attempts"],
                        },
                    )
                    emitted = True

            cur_run_status = current["run_status"]
            if cur_run_status != last_run_status:
                last_run_status = cur_run_status
                yield _sse_event(
                    "delta",
                    {"run_id": str(run_id), "run_status": cur_run_status},
                )
                emitted = True
                if cur_run_status in _TERMINAL_RUN_STATUSES:
                    return

            if not emitted and time.monotonic() - last_keepalive >= 15.0:
                last_keepalive = time.monotonic()
                yield ": keep-alive\n\n"
    finally:
        _active_streams -= 1


async def _tenant_activity_fingerprint(db: Database, tenant_id: uuid.UUID) -> tuple:
    row = await db.fetch_one(
        """
        SELECT
            COUNT(*) AS cnt,
            SUM(CASE WHEN status IN ('pending', 'running') THEN 1 ELSE 0 END) AS active_cnt,
            MAX(created_at) AS max_created,
            MAX(started_at) AS max_started,
            MAX(finished_at) AS max_finished
        FROM runs
        WHERE tenant_id = ?
        """,
        (str(tenant_id),),
    )
    if row is None:
        return (0, 0, None, None, None)
    return (
        int(row["cnt"] or 0),
        int(row["active_cnt"] or 0),
        row["max_created"],
        row["max_started"],
        row["max_finished"],
    )


async def stream_tenant_activity(
    request: Request, db: Database, tenant_id: uuid.UUID
) -> AsyncIterator[str]:
    global _active_streams
    _active_streams += 1
    deadline = time.monotonic() + _MAX_STREAM_SECONDS
    try:
        last_fp = await _tenant_activity_fingerprint(db, tenant_id)
        last_keepalive = time.monotonic()

        while time.monotonic() < deadline:
            if await request.is_disconnected():
                return
            await asyncio.sleep(_TENANT_POLL_INTERVAL_SECONDS)

            fp = await _tenant_activity_fingerprint(db, tenant_id)
            if fp != last_fp:
                last_fp = fp
                yield "event: activity\ndata: {}\n\n"
            elif time.monotonic() - last_keepalive >= 15.0:
                last_keepalive = time.monotonic()
                yield ": keep-alive\n\n"
    finally:
        _active_streams -= 1
