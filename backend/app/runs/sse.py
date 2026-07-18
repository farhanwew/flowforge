"""SSE stream for a single run: LISTEN-then-snapshot-then-flush, on a
dedicated raw asyncpg connection kept outside the SQLAlchemy pool.

Why a raw connection: a multi-minute SSE stream holding a pooled SQLAlchemy
connection would exhaust the pool after a handful of concurrent viewers.
`asyncpg.connect()` opens one connection per stream, released in `finally`
regardless of how the stream ends.

Why LISTEN before snapshot: snapshotting first and then LISTEN-ing leaves a
gap where a NOTIFY fired between the two is silently lost. Listening first
(buffering into a queue) and only then reading the snapshot means nothing
in that gap is dropped -- it's just replayed after the snapshot instead.

Terminal step statuses win over a late non-terminal event for the same
step_key when flushing the buffer -- otherwise a buffered stale "running"
notification could visually regress a step the snapshot already shows as
"succeeded". See Prompts/06-realtime-dashboard.md edge case 1.

There is no NOTIFY replay log (Postgres NOTIFY is fire-and-forget), so a
mid-stream reconnect is handled identically to a fresh connect: the client
just calls this endpoint again and gets a fresh LISTEN-then-snapshot-then-
flush sequence. `Last-Event-ID` is deliberately not used."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator

import asyncpg
from fastapi import Request
from sqlalchemy import select

from app.config import settings
from app.db import tenant_scoped_session
from app.models import Run, RunStep

_TERMINAL_RUN_STATUSES = {"succeeded", "failed", "timed_out", "cancelled", "interrupted"}
_TERMINAL_STEP_STATUSES = {"succeeded", "failed", "skipped", "timed_out"}

# In-process cap on concurrent SSE streams -- this is a single-instance MVP
# (same caveat as the rate limiter); a shared counter would be needed across
# replicas. Prevents an unbounded number of LISTEN connections under a
# fan-out of viewers. See Prompts/06-realtime-dashboard.md edge case 3.
_MAX_CONCURRENT_STREAMS = 100
_active_streams = 0


class TooManyStreamsError(Exception):
    pass


def check_stream_capacity() -> None:
    """Synchronous pre-check, called from the router BEFORE constructing the
    StreamingResponse. stream_run_events is an async generator -- its body,
    including the capacity increment below, doesn't execute until something
    actually iterates it, so a capacity error raised from inside it can't be
    caught by the route handler; this check has to happen outside."""
    if _active_streams >= _MAX_CONCURRENT_STREAMS:
        raise TooManyStreamsError()


def _asyncpg_dsn() -> str:
    # asyncpg.connect() doesn't understand the "+asyncpg" SQLAlchemy dialect
    # suffix -- strip it back to a plain postgresql:// DSN.
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def tenant_activity_channel(tenant_id: uuid.UUID) -> str:
    """Single source of truth for the tenant-wide NOTIFY channel name --
    imported by every notify call site (enqueue.py, worker/claim.py,
    worker/runner.py) and this module's own listener below, so they can't
    drift apart. Distinct from the per-run `run_{run_id.hex}` channel: this
    one fires once per run-lifecycle transition (created / running /
    finalized), never per step, and carries no payload -- it's a pure
    "something changed, refetch" signal for the list views
    (HealthPanelPage, RunHistoryPage), not a replacement for the per-run
    detail stream."""
    return f"tenant_{tenant_id.hex}_activity"


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _fetch_snapshot(tenant_id: uuid.UUID, run_id: uuid.UUID) -> dict:
    async with tenant_scoped_session(tenant_id) as db:
        run = await db.get(Run, run_id)
        steps = (
            (await db.execute(select(RunStep).where(RunStep.run_id == run_id)))
            .scalars()
            .all()
        )
        return {
            "run_id": str(run_id),
            "run_status": run.status.value if run else None,
            "steps": [
                {"step_key": s.step_key, "status": s.status.value, "attempts": s.attempts}
                for s in steps
            ],
        }


async def stream_run_events(
    request: Request, tenant_id: uuid.UUID, run_id: uuid.UUID
) -> AsyncIterator[str]:
    global _active_streams
    channel = f"run_{run_id.hex}"
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def _on_notify(_conn, _pid, _channel, payload: str) -> None:
        queue.put_nowait(json.loads(payload))

    _active_streams += 1
    conn: asyncpg.Connection | None = None
    try:
        conn = await asyncpg.connect(_asyncpg_dsn())
        await conn.add_listener(channel, _on_notify)

        snapshot = await _fetch_snapshot(tenant_id, run_id)
        yield _sse_event("snapshot", snapshot)

        terminal_step_keys = {
            s["step_key"] for s in snapshot["steps"] if s["status"] in _TERMINAL_STEP_STATUSES
        }
        if snapshot["run_status"] in _TERMINAL_RUN_STATUSES:
            return

        # Flush anything buffered during the snapshot read. A buffered
        # step-level event for a step the snapshot already shows terminal is
        # dropped if it would regress the step to a non-terminal status.
        while not queue.empty():
            buffered = queue.get_nowait()
            if (
                "step_key" in buffered
                and buffered["step_key"] in terminal_step_keys
                and buffered.get("status") not in _TERMINAL_STEP_STATUSES
            ):
                continue
            yield _sse_event("delta", buffered)
            if buffered.get("run_status") in _TERMINAL_RUN_STATUSES:
                return

        while True:
            if await request.is_disconnected():
                return
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15.0)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield _sse_event("delta", event)
            if event.get("run_status") in _TERMINAL_RUN_STATUSES:
                return
    finally:
        _active_streams -= 1
        if conn is not None:
            await conn.close()


async def stream_tenant_activity(request: Request, tenant_id: uuid.UUID) -> AsyncIterator[str]:
    """Signal-only tenant-wide stream -- no snapshot (there's nothing to
    snapshot for a pure "something changed" signal), no payload parsing
    (the notify payload is empty; the callback ignores it entirely). Every
    received notification just emits one `event: activity` with no data;
    the frontend's only reaction is to invalidate its own React Query keys
    and let the normal GET hooks refetch."""
    global _active_streams
    channel = tenant_activity_channel(tenant_id)
    queue: asyncio.Queue[None] = asyncio.Queue()

    def _on_notify(_conn, _pid, _channel, _payload: str) -> None:
        queue.put_nowait(None)

    _active_streams += 1
    conn: asyncpg.Connection | None = None
    try:
        conn = await asyncpg.connect(_asyncpg_dsn())
        await conn.add_listener(channel, _on_notify)

        while True:
            if await request.is_disconnected():
                return
            try:
                await asyncio.wait_for(queue.get(), timeout=15.0)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield "event: activity\ndata: {}\n\n"
    finally:
        _active_streams -= 1
        if conn is not None:
            await conn.close()
