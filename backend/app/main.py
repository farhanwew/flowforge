from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.ai.router import router as ai_router
from app.auth.router import router as auth_router
from app.auth.user_router import router as users_router
from app.config import settings
from app.db import engine
from app.runs.router import router as runs_router
from app.triggers.schedules_router import router as schedules_router
from app.triggers.webhooks_router import router as webhooks_router
from app.workflows.router import router as workflows_router

app = FastAPI(title="FlowForge API", version=settings.app_version)

# Origins tightened to CORS_ALLOW_ORIGINS (comma-separated, default
# localhost:5173 dev) now that auth lands — see REVIEW.md finding #1 and the
# TODO(03) this replaces. A wildcard is no longer acceptable once requests
# carry bearer tokens: it widens the token-theft surface to any page that can
# trick a user's browser into calling this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api")
app.include_router(users_router, prefix="/api")
app.include_router(workflows_router, prefix="/api")
app.include_router(runs_router, prefix="/api")
app.include_router(schedules_router, prefix="/api")
app.include_router(webhooks_router, prefix="/api")
app.include_router(ai_router, prefix="/api")


@app.get("/api/health")
async def health() -> dict[str, str]:
    """Walking-skeleton health check: proves API -> DB connectivity end to end."""
    db_status = "ok"
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 — skeleton: report unhealthy, don't crash
        db_status = "error"
    return {"status": "ok", "db": db_status, "version": settings.app_version}
