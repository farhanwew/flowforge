"""App configuration sourced from Cloudflare Worker env bindings (or OS env
variables when running locally / in pytest).

Unlike the old Postgres version, Settings is never instantiated eagerly at
import time with required secrets, because Cloudflare Worker secrets live on
`self.env` (passed per-request / per-scheduled invocation), not in `os.environ`
at module import time (when the deployment memory snapshot is taken).
"""

from __future__ import annotations

import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any


def _read_env(env: Any, key: str, default: str | None = None) -> str | None:
    if env is not None:
        val = getattr(env, key, None)
        if val is not None:
            s = str(val)
            if s != "":
                return s
    val_os = os.environ.get(key)
    if val_os is not None and val_os != "":
        return val_os
    return default


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_int(raw: str | None, default: int) -> int:
    if raw is None:
        return default
    return int(raw)


def _parse_float(raw: str | None, default: float) -> float:
    if raw is None:
        return default
    return float(raw)


@dataclass(frozen=True)
class Settings:
    app_version: str = "0.1.0-cf"

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    cookie_secure: bool = True
    cors_allow_origins: str = "http://localhost:5173,http://localhost:8787"

    rate_limit_capacity: int = 20
    rate_limit_refill_per_second: float = 0.5

    ai_api_key: str | None = None
    ai_base_url: str = "https://openrouter.ai/api/v1"
    ai_model: str = "anthropic/claude-sonnet-4.5"
    ai_max_repair_attempts: int = 2
    ai_timeout_seconds: int = 60
    ai_enable_reasoning: bool = True

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    @classmethod
    def from_env(cls, env: Any = None) -> Settings:
        return cls(
            app_version=_read_env(env, "APP_VERSION", "0.1.0-cf") or "0.1.0-cf",
            jwt_secret_key=_read_env(env, "JWT_SECRET_KEY", "") or "",
            jwt_algorithm=_read_env(env, "JWT_ALGORITHM", "HS256") or "HS256",
            access_token_expire_minutes=_parse_int(
                _read_env(env, "ACCESS_TOKEN_EXPIRE_MINUTES"), 15
            ),
            refresh_token_expire_days=_parse_int(_read_env(env, "REFRESH_TOKEN_EXPIRE_DAYS"), 30),
            cookie_secure=_parse_bool(_read_env(env, "COOKIE_SECURE"), True),
            cors_allow_origins=_read_env(
                env, "CORS_ALLOW_ORIGINS", "http://localhost:5173,http://localhost:8787"
            )
            or "",
            rate_limit_capacity=_parse_int(_read_env(env, "RATE_LIMIT_CAPACITY"), 20),
            rate_limit_refill_per_second=_parse_float(
                _read_env(env, "RATE_LIMIT_REFILL_PER_SECOND"), 0.5
            ),
            ai_api_key=_read_env(env, "AI_API_KEY"),
            ai_base_url=_read_env(env, "AI_BASE_URL", "https://openrouter.ai/api/v1")
            or "https://openrouter.ai/api/v1",
            ai_model=_read_env(env, "AI_MODEL", "anthropic/claude-sonnet-4.5")
            or "anthropic/claude-sonnet-4.5",
            ai_max_repair_attempts=_parse_int(_read_env(env, "AI_MAX_REPAIR_ATTEMPTS"), 2),
            ai_timeout_seconds=_parse_int(_read_env(env, "AI_TIMEOUT_SECONDS"), 60),
            ai_enable_reasoning=_parse_bool(_read_env(env, "AI_ENABLE_REASONING"), True),
        )


_current_settings: ContextVar[Settings | None] = ContextVar("_current_settings", default=None)


def set_current_settings(cfg: Settings):
    return _current_settings.set(cfg)


def reset_current_settings(token) -> None:
    _current_settings.reset(token)


def get_settings() -> Settings:
    cfg = _current_settings.get()
    if cfg is not None:
        return cfg
    return Settings.from_env()
