"""Application configuration.

Every runtime value the backend needs is read from the environment through this
module. Nothing else in the codebase may call ``os.environ`` directly — that
keeps configuration typed, validated at startup, and documented in one place
alongside ``.env.example``.
"""

from __future__ import annotations

import functools
import secrets
from typing import Literal
from urllib.parse import quote_plus

from pydantic import field_validator, model_validator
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

    # ---------- Authentication ----------
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_token_ttl_minutes: int = 60
    jwt_refresh_token_ttl_days: int = 14

    auth_cookie_name: str = "wfi_session"
    # Must be true wherever the site is served over HTTPS. Left false by
    # default so local development over http still works.
    auth_cookie_secure: bool = False
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # ---------- Crawler etiquette ----------
    # Identifies this tool to source operators, with a reachable contact.
    crawler_user_agent: str = "discord-workforce-discovery/0.1 (+https://example.com/crawler)"
    crawler_requests_per_minute: int = 20
    crawler_timeout_seconds: int = 20
    crawler_respect_robots_txt: bool = True

    # Browser rendering for pages that need JavaScript. Off by default: it is
    # an order of magnitude slower and heavier than an HTTP fetch, and most
    # pages do not need it.
    crawler_browser_enabled: bool = False
    crawler_browser_timeout_seconds: int = 25
    # Pages rendered concurrently. Each is a browser tab holding real memory.
    crawler_browser_concurrency: int = 2

    # ---------- Search providers ----------
    search_provider_default: str = "brave"
    brave_search_api_key: str = ""
    serper_api_key: str = ""
    google_cse_api_key: str = ""
    google_cse_engine_id: str = ""

    # Requests per minute per provider. Brave's free tier allows roughly one
    # per second; the default here stays under that.
    search_requests_per_minute: int = 50
    search_max_concurrent: int = 2
    search_timeout_seconds: int = 20
    # Daily request ceiling, so a runaway job cannot spend a month's quota in
    # an afternoon (use case UC-93). Zero disables the check.
    search_daily_request_limit: int = 1000

    # ---------- Discord directories ----------
    # Directories are browsed, not queried, and are read politely: one request
    # at a time, well under a rate a person browsing would produce. A directory
    # that serves an anti-abuse challenge is not read at all, and no setting
    # here turns that off (docs/CONVENTIONS.md section 9).
    directory_requests_per_minute: int = 10
    #: Community pages collected per directory per discovery run.
    directory_max_results: int = 60

    # ---------- Reddit ----------
    # Reddit's documented API, reached with OAuth2 client credentials. There is
    # an unauthenticated JSON endpoint, but using it programmatically is
    # outside what Reddit supports, so the adapter reports itself unconfigured
    # rather than falling back to it (docs/CONVENTIONS.md section 9).
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    # Reddit asks that a script identify its author so they can make contact
    # before taking action against it. Sent as part of the User-Agent.
    reddit_username: str = ""

    # Reddit permits 100 requests per minute averaged over a ten-minute window
    # for OAuth clients. The default leaves headroom for that average.
    reddit_requests_per_minute: int = 60
    reddit_max_concurrent: int = 2
    reddit_timeout_seconds: int = 20
    reddit_daily_request_limit: int = 2000
    # Subreddits searched when a query does not name one. Occupation-specific
    # communities are where invites are actually shared.
    reddit_default_subreddits: list[str] = []

    # ---------- Redis ----------
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = ""
    redis_url: str = ""
    redis_max_connections: int = 20
    redis_socket_timeout_seconds: int = 5
    # Default lifetime for cached values. Short: this cache exists to avoid
    # repeating work within a job, not to serve stale answers for hours.
    cache_default_ttl_seconds: int = 300

    # ---------- Background workers ----------
    # Broker and result backend. Both default to the Redis instance above.
    celery_broker_url: str = ""
    #: Transport-specific broker options, as JSON. Every kombu transport takes
    #: its own — Redis Sentinel needs its master name, SQS its region — and
    #: there is no way to express them through the URL alone.
    celery_broker_transport_options: str = ""
    celery_result_backend: str = ""
    # How long a task result is kept. Long enough to inspect a failure, short
    # enough that a large job does not fill Redis with dead results.
    celery_result_ttl_seconds: int = 86_400
    # Hard ceiling on a single task, so a hung request cannot occupy a worker
    # slot indefinitely.
    celery_task_time_limit_seconds: int = 600
    celery_task_soft_time_limit_seconds: int = 540
    # Tasks a worker takes at once. One means a slow task cannot starve the
    # ones queued behind it on the same worker.
    celery_prefetch_multiplier: int = 1
    celery_task_max_retries: int = 3

    # Scheduled work, in minutes.
    schedule_revalidate_invites_minutes: int = 60
    schedule_retry_failed_minutes: int = 30
    schedule_maintenance_minutes: int = 1440

    # ---------- AI classification ----------
    ai_provider: str = "anthropic"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    # Only candidates scoring at or above this keyword score are sent to the
    # classifier. The stage below it is free and deterministic; the stage above
    # costs money per call, so this is the line between them.
    ai_min_keyword_score: int = 30

    # Model used for classification. This is short-text classification over a
    # few hundred words, which a small fast model handles well; the setting
    # exists so that is a deployment decision rather than a code one.
    anthropic_model: str = "claude-haiku-4-5"
    openai_model: str = "gpt-4o-mini"
    ai_max_output_tokens: int = 512
    ai_timeout_seconds: int = 30
    ai_max_retries: int = 2
    # Classifications per day, so a runaway job cannot spend a month's budget
    # in an afternoon (use case UC-94).
    ai_daily_limit: int = 2000

    # ---------- Discord invite validation ----------
    discord_api_base_url: str = "https://discord.com/api/v10"
    # Deliberately conservative. Discord rate limits aggressively and this is
    # the single largest operational risk in the system: at ten thousand
    # communities on a recurring schedule, an over-eager setting is what turns
    # a working tool into a blocked IP.
    discord_validation_requests_per_minute: int = 30
    discord_validation_max_concurrent: int = 1
    discord_validation_timeout_seconds: int = 15
    # Ceiling per day, so a revalidation sweep cannot run away.
    discord_validation_daily_limit: int = 5000
    # Optional bot token. Not required — invite lookup is a public endpoint —
    # but a token raises the rate limit ceiling.
    discord_bot_token: str = ""

    # Revalidation cadence, in days, by current invite state. Valid invites are
    # rechecked rarely because most stay valid; unknown ones are retried soon
    # because the answer is probably transient.
    revalidate_valid_after_days: int = 14
    revalidate_expired_after_days: int = 30
    revalidate_unknown_after_days: int = 1
    revalidate_invalid_max_attempts: int = 3

    # ---------- Sign-in throttling ----------
    # A second line of defence behind the proxy's own rate limit, so the
    # control does not depend on a particular proxy being in front.
    #
    # The per-address limit is tight: a person does not make twenty attempts in
    # five minutes. The per-account one is deliberately loose and long, because
    # a tight per-account limit is itself an attack — anyone could lock a known
    # operator out by failing to sign in as them.
    # Whether X-Forwarded-For may be believed. Off by default: a client can
    # send that header itself, and trusting it unconditionally would let an
    # attacker defeat the per-address counter by varying it — which is worse
    # than having no counter. Turn it on only when a proxy that overwrites the
    # header is genuinely in front.
    trust_proxy_headers: bool = False

    login_max_attempts_per_address: int = 20
    login_address_window_seconds: int = 300
    login_max_attempts_per_account: int = 50
    login_account_window_seconds: int = 3600

    # ---------- Observability ----------
    log_level: str = "INFO"
    log_format: LogFormat = "console"

    # Error monitoring is optional. With no DSN nothing is initialised and
    # nothing is sent — a self-hosted deployment must be able to run without
    # reporting anywhere, and the test suite without an account.
    sentry_dsn: str = ""
    sentry_environment: str = ""
    sentry_release: str = ""
    # Errors are always sent; performance traces are sampled. A discovery run
    # is thousands of near-identical spans and storing them all buys nothing
    # the job counters do not already say.
    sentry_traces_sample_rate: float = 0.0

    @model_validator(mode="after")
    def _ensure_signing_key(self) -> Settings:
        """Guarantee a usable signing key, or refuse to start.

        Outside production, an unset key is filled in with a random one so a
        fresh checkout works without configuration. The trade-off is stated
        rather than hidden: the key changes on every restart, so sessions do
        not survive one. Without this, an empty key surfaces as an opaque 500
        at the first login attempt.
        """
        if not self.is_production and not self.jwt_secret_key:
            object.__setattr__(self, "jwt_secret_key", secrets.token_hex(32))
        return self

    @model_validator(mode="after")
    def _require_a_real_jwt_secret_in_production(self) -> Settings:
        """Refuse to start in production without a proper signing key.

        A placeholder or short secret means every session token in the
        deployment is forgeable. Failing at start-up is the only safe response;
        the alternative is a service that looks healthy and authenticates
        anyone.
        """
        if not self.is_production:
            return self

        placeholder = "generate-a-32-byte-hex-secret-do-not-use-this-value"
        if not self.jwt_secret_key or self.jwt_secret_key == placeholder:
            msg = (
                "JWT_SECRET_KEY must be set in production. "
                "Generate one with: openssl rand -hex 32"
            )
            raise ValueError(msg)
        if len(self.jwt_secret_key) < 32:
            msg = "JWT_SECRET_KEY must be at least 32 characters in production."
            raise ValueError(msg)
        if not self.auth_cookie_secure:
            msg = "AUTH_COOKIE_SECURE must be true in production."
            raise ValueError(msg)
        return self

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
    def redis_dsn(self) -> str:
        """Redis connection URL.

        REDIS_URL wins when set, so a managed instance can supply a single
        string. Otherwise one is assembled, with the password percent-encoded —
        an unescaped character in a password silently corrupts the URL exactly
        as it does for PostgreSQL.
        """
        if self.redis_url:
            return self.redis_url

        auth = f":{quote_plus(self.redis_password)}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def broker_url(self) -> str:
        """Celery broker. Falls back to the configured Redis instance."""
        return self.celery_broker_url or self.redis_dsn

    @property
    def result_backend(self) -> str:
        """Celery result backend.

        Uses a different Redis database than the broker so a queue flush during
        an incident does not also discard every task result.
        """
        if self.celery_result_backend:
            return self.celery_result_backend
        if self.celery_broker_url:
            return self.celery_broker_url
        auth = f":{quote_plus(self.redis_password)}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db + 1}"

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
