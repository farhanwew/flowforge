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


settings = Settings()
