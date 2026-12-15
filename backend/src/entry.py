"""Cloudflare Python Worker entrypoint for FlowForge.

- `fetch()` delegates `/api/*` requests to FastAPI via `workers.asgi.fetch`,
  and falls back to Workers Static Assets (`self.env.ASSETS`) for everything
  else (with `not_found_handling: "single-page-application"` configured in
  `wrangler.jsonc`, Cloudflare serves static frontend assets directly from the
  edge without invoking Python for non-`/api/*` routes).
- `scheduled()` handles Cloudflare Cron Triggers (`* * * * *`) to fire due
  schedules, sweep stale runs, and drain any remaining pending runs.
"""

from workers import WorkerEntrypoint, asgi

from app.config import Settings, reset_current_settings, set_current_settings
from app.db import D1Database, reset_current_db, set_current_db
from app.main import app
from app.worker.main import run_cron_tick


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        return await asgi.fetch(app, request, self.env, self.ctx)

    async def scheduled(self, controller, env=None, ctx=None):
        effective_env = env if env is not None else self.env
        settings_token = set_current_settings(Settings.from_env(effective_env))
        db = D1Database(effective_env.DB)
        db_token = set_current_db(db)
        try:
            await run_cron_tick(db)
        finally:
            reset_current_db(db_token)
            reset_current_settings(settings_token)
