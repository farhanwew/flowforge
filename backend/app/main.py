from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import settings
from app.db import engine

app = FastAPI(title="FlowForge API", version=settings.app_version)

# Permissive CORS for local dev. In production the frontend is served same-origin
# via the nginx reverse proxy (see web/nginx.conf), so this is only a dev convenience.
# TODO(03): tighten allowed origins once auth lands.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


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
