from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App configuration, sourced from environment variables (12-factor)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required, no default: a missing DATABASE_URL should fail loudly at startup,
    # not silently fall back to a hardcoded connection string.
    #
    # DATABASE_URL: the app runtime connects as `flowforge_app` — a non-superuser,
    # non-owner role. This matters for RLS: Postgres superusers ALWAYS bypass row
    # security regardless of FORCE ROW LEVEL SECURITY (only owner-bypass is what
    # FORCE addresses). If the API connected as the same superuser that owns the
    # tables (the default docker Postgres POSTGRES_USER), RLS would silently do
    # nothing — no error, no warning, just unfiltered rows. Migrations and seeding
    # use ADMIN_DATABASE_URL (the superuser) instead; see migrations/versions/0001_*.
    database_url: str
    admin_database_url: str
    app_version: str = "0.1.0"

    # JWT signing secret — required, no default, same "fail loudly" rule as the
    # DB URLs above. A dev value lives in .env.example only.
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    # The refresh token cookie's Secure flag. Defaults True (production
    # posture); the dev docker stack is plain HTTP and relies on browsers'
    # localhost-only exception for Secure cookies over http:// -- not
    # guaranteed for every deployment target, so this is overridable
    # rather than hardcoded, per Prompts/20-httponly-refresh-cookie.md.
    cookie_secure: bool = True

    # Frontend origin for CORS. "*" was a walking-skeleton convenience
    # (see TODO(03) that used to sit in main.py); now that auth exists,
    # requests carry bearer tokens, so a wildcard origin is no longer
    # acceptable — browsers block credentialed wildcard responses, and even
    # for bearer-token APIs a wildcard needlessly widens the CSRF/token-theft
    # surface for any page that can trick a user's browser into calling us.
    cors_allow_origins: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    # Token-bucket rate limiting, keyed per (tenant, user) — see
    # Prompts/04-workflow-crud.md. In-memory, single-instance MVP.
    rate_limit_capacity: int = 20
    rate_limit_refill_per_second: float = 0.5

    # NL -> DAG builder (branch 07). Called via the OpenAI SDK pointed at an
    # OpenAI-compatible gateway (OpenRouter by default) rather than a
    # provider-native SDK -- lets the underlying model (still Anthropic
    # Claude, per ADR 0003) be swapped via config without a code change.
    # Optional with no default, not required: CI never touches the real
    # provider (tests override the FastAPI dependency with a mock), so the
    # app must still start without this set. Only the real
    # OpenAICompatibleDagProvider path needs it, and that's instantiated
    # lazily per-request, not at import time.
    ai_api_key: str | None = None
    ai_base_url: str = "https://openrouter.ai/api/v1"
    ai_model: str = "anthropic/claude-sonnet-4.5"
    ai_max_repair_attempts: int = 2
    ai_timeout_seconds: int = 60
    ai_enable_reasoning: bool = True


settings = Settings()
