"""FlowForge FastAPI application — runs inside Cloudflare Python Workers
(via `src/entry.py` + `workers.asgi`) or locally under pytest/ASGI."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.ai.router import router as ai_router
from app.auth.router import router as auth_router
from app.auth.user_router import router as users_router
from app.config import (
    Settings,
    get_settings,
    reset_current_settings,
    set_current_settings,
)
from app.db import D1Database, get_current_db, reset_current_db, set_current_db
from app.runs.router import router as runs_router
from app.triggers.schedules_router import router as schedules_router
from app.triggers.webhooks_router import router as webhooks_router
from app.workflows.router import router as workflows_router

_boot_settings = Settings.from_env()

app = FastAPI(title="FlowForge API", version=_boot_settings.app_version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_boot_settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def bind_worker_env(request: Request, call_next):
    """Per-request binding of Cloudflare Worker `env` (D1 `DB` binding +
    secrets/vars) into ContextVars. Safe across concurrent requests with zero
    module-level mutable state. When running under pytest, `scope["env"]` is
    absent and fixtures bind the test SqliteDatabase + Settings directly."""
    env = request.scope.get("env")
    if env is None:
        return await call_next(request)

    settings_token = set_current_settings(Settings.from_env(env))
    db_token = None
    d1_binding = getattr(env, "DB", None)
    if d1_binding is not None:
        db_token = set_current_db(D1Database(d1_binding))
    try:
        return await call_next(request)
    finally:
        if db_token is not None:
            reset_current_db(db_token)
        reset_current_settings(settings_token)


app.include_router(auth_router, prefix="/api")
app.include_router(users_router, prefix="/api")
app.include_router(workflows_router, prefix="/api")
app.include_router(runs_router, prefix="/api")
app.include_router(schedules_router, prefix="/api")
app.include_router(webhooks_router, prefix="/api")
app.include_router(ai_router, prefix="/api")


@app.get("/api/health")
async def health() -> dict[str, str]:
    """Health check: proves Worker -> D1 connectivity end to end."""
    db_status = "ok"
    try:
        db = get_current_db()
        await db.fetch_one("SELECT 1 AS ok")
    except Exception:  # noqa: BLE001
        db_status = "error"
    return {"status": "ok", "db": db_status, "version": get_settings().app_version}
