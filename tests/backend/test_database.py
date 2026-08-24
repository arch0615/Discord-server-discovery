"""Database configuration and health probing."""

from __future__ import annotations

from backend.core.config import Settings
from backend.core.database import DatabaseHealth, check_database_health


def test_url_is_assembled_from_parts_when_no_url_is_given() -> None:
    settings = Settings(
        postgres_host="db.internal",
        postgres_port=6543,
        postgres_db="discovery",
        postgres_user="app",
        postgres_password="secret",
    )

    assert settings.sqlalchemy_url == (
        "postgresql+asyncpg://app:secret@db.internal:6543/discovery"
    )


def test_explicit_database_url_wins() -> None:
    settings = Settings(
        postgres_host="ignored",
        database_url="postgresql+asyncpg://u:p@elsewhere:5432/other",
    )

    assert settings.sqlalchemy_url == "postgresql+asyncpg://u:p@elsewhere:5432/other"


def test_credentials_with_reserved_characters_are_escaped() -> None:
    """An unescaped '@' or '/' in a password silently corrupts the URL."""
    settings = Settings(postgres_user="a@b", postgres_password="p@ss/word:1")

    url = settings.sqlalchemy_url
    assert "a%40b" in url
    assert "p%40ss%2Fword%3A1" in url
    # The host separator must remain the last '@' in the URL.
    assert url.count("@") == 1


async def test_health_probe_reports_unreachable_rather_than_raising(
    monkeypatch: object,
) -> None:
    """A failing probe must return a result, not propagate an exception.

    The readiness endpoint depends on this: it has to be able to report that
    the database is down instead of failing itself.
    """
    import backend.core.database as database_module

    def _explode() -> None:
        raise ConnectionRefusedError("connection refused to db.internal:5432")

    original = database_module.get_engine
    database_module.get_engine = _explode  # type: ignore[assignment]
    try:
        health = await check_database_health()
    finally:
        database_module.get_engine = original  # type: ignore[assignment]

    assert isinstance(health, DatabaseHealth)
    assert health.reachable is False
    assert health.latency_ms is None


async def test_health_probe_does_not_leak_connection_details() -> None:
    """The error field carries a type name, never a host, user, or password."""
    import backend.core.database as database_module

    def _explode() -> None:
        raise ConnectionRefusedError(
            "could not connect to postgres://app:hunter2@db.internal:5432/prod"
        )

    original = database_module.get_engine
    database_module.get_engine = _explode  # type: ignore[assignment]
    try:
        health = await check_database_health()
    finally:
        database_module.get_engine = original  # type: ignore[assignment]

    assert health.error == "ConnectionRefusedError"
    assert "hunter2" not in str(health.error)
    assert "db.internal" not in str(health.error)


# ---------------------------------------------------------------------------
# Connection pooling and event loops
# ---------------------------------------------------------------------------


def test_a_worker_does_not_pool_connections() -> None:
    """An asyncpg connection belongs to the event loop that opened it.

    The Celery workers run each task in a fresh loop, deliberately, so that one
    task cannot leave a loop in a state that breaks the next. A pooled
    connection handed to a later task in a different loop fails with "got
    Future attached to a different loop" — and it does not resolve on retry,
    because the pool keeps handing back the same dead connections. Twenty-two
    tasks failed that way the first time real workers were run.
    """
    from sqlalchemy.pool import NullPool

    import backend.core.database as database

    original = database._pooling_enabled
    try:
        database.use_short_lived_loops()
        engine = database.create_engine(Settings())
        assert isinstance(engine.pool, NullPool)
    finally:
        database._pooling_enabled = original
        database._engine = None
        database._session_factory = None


def test_the_api_still_pools() -> None:
    """It runs one loop for its lifetime, which is what a pool is for."""
    from sqlalchemy.pool import NullPool

    import backend.core.database as database

    assert database._pooling_enabled is True
    assert not isinstance(database.create_engine(Settings()).pool, NullPool)


def test_switching_to_short_lived_loops_drops_the_existing_engine() -> None:
    """Otherwise the pooled engine built at import time would survive."""
    import backend.core.database as database

    original = database._pooling_enabled
    try:
        database._engine = database.create_engine(Settings())
        database.use_short_lived_loops()
        assert database._engine is None
        assert database._session_factory is None
    finally:
        database._pooling_enabled = original
        database._engine = None
        database._session_factory = None
