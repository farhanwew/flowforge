"""Shared pytest fixtures for the Cloudflare Workers + D1 (SQLite) backend.

Every test gets an isolated in-memory SqliteDatabase initialized with
`migrations_d1/0001_initial_schema.sql` and a deterministic Settings instance.
"""

from collections.abc import Iterator

import pytest

from app.config import Settings, reset_current_settings, set_current_settings
from app.db import (
    SqliteDatabase,
    reset_background_scheduler,
    reset_current_db,
    set_background_scheduler,
    set_current_db,
)


@pytest.fixture(autouse=True)
def test_env_and_db() -> Iterator[SqliteDatabase]:
    db = SqliteDatabase(":memory:")
    db.apply_migrations()
    cfg = Settings(
        jwt_secret_key="test-secret-key-at-least-32-bytes-long-for-hs256",
        cookie_secure=False,
        ai_enable_reasoning=False,
    )
    settings_tok = set_current_settings(cfg)
    db_tok = set_current_db(db)
    # By default in tests, background run execution is captured cleanly rather
    # than racing the test assertions; tests that want execution call
    # claim_and_execute_run / run_cron_tick directly.
    pending_coros: list = []

    def _capture(coro) -> None:
        coro.close()
        pending_coros.append(coro)

    bg_tok = set_background_scheduler(_capture)
    try:
        yield db
    finally:
        reset_background_scheduler(bg_tok)
        reset_current_db(db_tok)
        reset_current_settings(settings_tok)
        db.close()
