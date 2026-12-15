"""Unified async SQLite/D1 database layer.

- In Cloudflare Workers, `D1Database` wraps the `env.DB` D1 binding via Pyodide FFI.
- In local pytest / CLI scripts, `SqliteDatabase` wraps Python's stdlib `sqlite3`
  using the exact same SQL dialect and `migrations_d1/0001_initial_schema.sql`.
- `TenantDB` pairs a `Database` with the verified `tenant_id` from the JWT so
  every tenant-scoped handler enforces explicit tenant isolation.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

IS_PYODIDE = sys.platform == "emscripten"


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_dt(dt: datetime | None) -> str | None:
    """Fixed-width UTC ISO-8601 string (27 chars) so SQLite lexicographical
    comparisons (`<`, `>`, `ORDER BY`) match chronological order exactly."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_dt(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    s = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def dump_json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value)


def load_json(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return json.loads(value)
    return value


def _normalize_param(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return format_dt(value)
    return value


def _to_py(obj: Any) -> Any:
    if obj is None:
        return None
    to_py = getattr(obj, "to_py", None)
    if callable(to_py):
        return to_py()
    return obj


class Database(Protocol):
    async def fetch_one(
        self, sql: str, params: Sequence[Any] = ()
    ) -> dict[str, Any] | None: ...

    async def fetch_all(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]: ...

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int: ...

    async def batch(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None: ...


class D1Database:
    """Cloudflare D1 binding adapter."""

    def __init__(self, binding: Any) -> None:
        self._binding = binding

    def _prepare(self, sql: str, params: Sequence[Any] = ()) -> Any:
        stmt = self._binding.prepare(sql)
        if params:
            norm = [_normalize_param(p) for p in params]
            stmt = stmt.bind(*norm)
        return stmt

    async def fetch_one(
        self, sql: str, params: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        raw = await self._prepare(sql, params).first()
        row = _to_py(raw)
        if row is None:
            return None
        return dict(row)

    async def fetch_all(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        res = await self._prepare(sql, params).all()
        res_py = _to_py(res)
        if isinstance(res_py, dict):
            rows = res_py.get("results") or []
        else:
            rows = _to_py(getattr(res, "results", None)) or []
        return [dict(r) for r in rows]

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        res = await self._prepare(sql, params).run()
        res_py = _to_py(res)
        if isinstance(res_py, dict):
            meta = res_py.get("meta") or {}
            return int(meta.get("changes", 0))
        meta = _to_py(getattr(res, "meta", None)) or {}
        if isinstance(meta, dict):
            return int(meta.get("changes", 0))
        return 0

    async def batch(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
        if not statements:
            return
        prepared = [self._prepare(sql, params) for sql, params in statements]
        await self._binding.batch(prepared)


class SqliteDatabase:
    """Local stdlib sqlite3 adapter for pytest and offline tooling."""

    def __init__(self, path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")

    def exec_script(self, sql: str) -> None:
        self._conn.executescript(sql)
        self._conn.commit()

    def apply_migrations(self, migrations_dir: Path | None = None) -> None:
        if migrations_dir is None:
            migrations_dir = Path(__file__).resolve().parents[2] / "migrations_d1"
        for sql_file in sorted(migrations_dir.glob("*.sql")):
            self.exec_script(sql_file.read_text(encoding="utf-8"))

    async def fetch_one(
        self, sql: str, params: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        cur = self._conn.execute(sql, [_normalize_param(p) for p in params])
        row = cur.fetchone()
        return dict(row) if row is not None else None

    async def fetch_all(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        cur = self._conn.execute(sql, [_normalize_param(p) for p in params])
        return [dict(r) for r in cur.fetchall()]

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        cur = self._conn.execute(sql, [_normalize_param(p) for p in params])
        self._conn.commit()
        return cur.rowcount

    async def batch(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
        if not statements:
            return
        with self._conn:
            for sql, params in statements:
                self._conn.execute(sql, [_normalize_param(p) for p in params])

    def close(self) -> None:
        self._conn.close()


class TenantDB:
    """Tenant-scoped wrapper around a Database. Every query executed for an
    authenticated user carries the verified JWT tenant_id."""

    def __init__(self, db: Database, tenant_id: uuid.UUID) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.tenant_id_str = str(tenant_id)

    async def fetch_one(
        self, sql: str, params: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        return await self.db.fetch_one(sql, params)

    async def fetch_all(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        return await self.db.fetch_all(sql, params)

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        return await self.db.execute(sql, params)

    async def batch(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
        await self.db.batch(statements)


_current_db: ContextVar[Database | None] = ContextVar("_current_db", default=None)
_background_scheduler: ContextVar[Callable[[Awaitable[Any]], None] | None] = ContextVar(
    "_background_scheduler", default=None
)


def set_current_db(db: Database):
    return _current_db.set(db)


def reset_current_db(token) -> None:
    _current_db.reset(token)


def get_current_db() -> Database:
    db = _current_db.get()
    if db is None:
        raise RuntimeError("Database is not bound in the current request/worker context")
    return db


def set_background_scheduler(fn: Callable[[Awaitable[Any]], None] | None):
    return _background_scheduler.set(fn)


def reset_background_scheduler(token) -> None:
    _background_scheduler.reset(token)


def schedule_background(coro: Awaitable[Any]) -> None:
    """Schedule async background work (e.g. executing a newly triggered run)
    so it completes after the HTTP response returns.

    - In Cloudflare Workers, delegates to `workers.wait_until(run_in_background(coro))`.
    - In pytest, callers can override via `set_background_scheduler` (or no-op /
      run eagerly) so tests remain deterministic.
    """
    custom = _background_scheduler.get()
    if custom is not None:
        custom(coro)
        return

    if IS_PYODIDE:
        from workers import wait_until  # noqa: PLC0415
        from workers.asgi import run_in_background  # noqa: PLC0415

        wait_until(run_in_background(coro))
        return

    asyncio.create_task(coro)
