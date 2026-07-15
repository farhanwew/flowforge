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


settings = Settings()
