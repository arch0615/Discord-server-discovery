"""Application configuration.

Every runtime value the backend needs is read from the environment through this
module. Nothing else in the codebase may call ``os.environ`` directly — that
keeps configuration typed, validated at startup, and documented in one place
alongside ``.env.example``.
"""

from __future__ import annotations

import functools
from typing import Literal
from urllib.parse import quote_plus

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "staging", "production"]
LogFormat = Literal["console", "json"]


class Settings(BaseSettings):
    """Typed view of the process environment.

    Validation failures raise at import time rather than at first use, so a
    misconfigured deployment fails fast and loudly instead of halfway through a
    discovery job.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- Application ----------
    app_env: Environment = "development"
    app_debug: bool = True
    app_name: str = "discord-workforce-discovery"
    app_base_url: str = "http://localhost:8000"

    # ---------- Server ----------
    backend_host: str = "0.0.0.0"  # noqa: S104 - bind address is deployment config
    backend_port: int = 8000
    backend_cors_origins: str = "http://localhost:3000"

    # ---------- Database ----------
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "discord_discovery"
    postgres_user: str = "discovery"
    postgres_password: str = ""
    database_url: str = ""

    # Connection pool. Sized for an API process plus a handful of workers, not
    # for a large fleet — the external rate limits bind long before the pool.
    db_pool_size: int = 10
    db_max_overflow: int = 5
    db_pool_timeout_seconds: int = 30
    db_pool_recycle_seconds: int = 1800
    db_echo_sql: bool = False

    # ---------- Observability ----------
    log_level: str = "INFO"
    log_format: LogFormat = "console"
    sentry_dsn: str = ""

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
        if level not in allowed:
            msg = f"LOG_LEVEL must be one of {sorted(allowed)}, got {value!r}"
            raise ValueError(msg)
        return level

    @property
    def sqlalchemy_url(self) -> str:
        """Async SQLAlchemy URL.

        ``DATABASE_URL`` wins when set, so a deployment can supply a single
        connection string. Otherwise one is assembled from the parts, which is
        what makes local setup a matter of a host and a password.
        """
        if self.database_url:
            return self.database_url
        password = quote_plus(self.postgres_password)
        user = quote_plus(self.postgres_user)
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def cors_origins(self) -> list[str]:
        """CORS origins as a list, parsed from the comma-separated variable."""
        return [
            origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()
        ]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_url(self) -> str | None:
        """Interactive API docs, disabled in production."""
        return None if self.is_production else "/docs"

    @property
    def openapi_url(self) -> str | None:
        return None if self.is_production else "/openapi.json"


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton.

    Cached so the environment is read and validated once. Tests clear the cache
    with ``get_settings.cache_clear()`` when they need a different environment.
    """
    return Settings()


settings = get_settings()
