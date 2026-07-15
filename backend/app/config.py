from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App configuration, sourced from environment variables (12-factor)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required, no default: a missing DATABASE_URL should fail loudly at startup,
    # not silently fall back to a hardcoded connection string.
    database_url: str
    app_version: str = "0.1.0"


settings = Settings()
