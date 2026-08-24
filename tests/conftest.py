"""Shared pytest fixtures."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.core.config import Settings, get_settings
from backend.main import create_app
from backend.models import Base

# Integration tests need a real PostgreSQL: the schema uses JSONB, partial
# uniqueness, and CHECK constraints that SQLite cannot express, so testing
# against SQLite would validate a different schema than the one that ships.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://discovery:devpassword@localhost:55432/discord_discovery_test",
)


@pytest.fixture(autouse=True, scope="session")
def _isolate_from_dotenv() -> Iterator[None]:
    """Stop tests reading the developer's local configuration.

    Two separate leaks, and blocking only the first is not enough:

    * The .env file, which pydantic-settings reads by default.
    * The process environment. Anyone who has run `set -a && . ./.env` in the
      shell before running pytest — which is how the application is started
      locally — exports every one of those values, and environment variables
      take *higher* precedence than the file. That is not hypothetical: it
      made the URL-assembly assertions fail with a password containing '@',
      for reasons that had nothing to do with the code.

    Anything the suite genuinely needs is set by a later fixture. Variables
    that are not settings fields — TEST_DATABASE_URL among them — are left
    alone.
    """
    original = Settings.model_config.get("env_file")
    Settings.model_config["env_file"] = None

    owned = {name.upper() for name in Settings.model_fields}
    removed = {name: os.environ.pop(name) for name in list(os.environ) if name in owned}

    get_settings.cache_clear()
    yield

    Settings.model_config["env_file"] = original
    os.environ.update(removed)
    get_settings.cache_clear()


@pytest.fixture
def app() -> Iterator[FastAPI]:
    """A fresh application instance per test."""
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP client bound to the app in-process — no network, no live server."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest.fixture(scope="session")
async def db_engine() -> AsyncIterator[object]:
    """Session-scoped engine with the schema built once from the models."""
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=None)
    try:
        async with engine.begin() as connection:
            # The search indexes are trigram GIN indexes, so the extension has
            # to exist before the schema is created. The migration does this
            # too; create_all does not run migrations, so it is repeated here
            # rather than assumed.
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        await engine.dispose()
        pytest.skip(f"Test database unavailable ({type(exc).__name__}): {exc}")

    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: object) -> AsyncIterator[AsyncSession]:
    """A session wrapped in a transaction that is rolled back after each test.

    Each test therefore sees a clean database without paying to recreate the
    schema, and tests cannot leak rows into one another.
    """
    connection = await db_engine.connect()  # type: ignore[attr-defined]
    transaction = await connection.begin()
    factory = async_sessionmaker(bind=connection, expire_on_commit=False)
    session = factory()

    try:
        yield session
    finally:
        # Roll the session back first: a test that deliberately triggers an
        # IntegrityError leaves the session in a failed state, and closing it
        # without rolling back leaves the outer transaction deassociated.
        await session.rollback()
        await session.close()
        if transaction.is_active:
            await transaction.rollback()
        await connection.close()


@pytest.fixture
async def api_client(app: FastAPI, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Client whose requests run inside the test's rolled-back transaction."""
    from backend.api.deps import db_session as db_session_dep

    async def _override() -> AsyncSession:
        return db_session

    app.dependency_overrides[db_session_dep] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
async def admin_user(db_session: AsyncSession) -> object:
    """A signed-in-capable admin account."""
    from backend.core.security import hash_password
    from backend.models.user import User, UserRole

    user = User(
        email="admin@test.local",
        password_hash=hash_password("correct-horse-battery-staple"),
        full_name="Test Admin",
        role=UserRole.ADMIN,
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.fixture
async def admin_client(
    api_client: AsyncClient, admin_user: object
) -> AsyncIterator[AsyncClient]:
    """Client carrying a valid admin session cookie."""
    from backend.core.security import TokenType, create_token

    settings = get_settings()
    token = create_token(
        admin_user.id,  # type: ignore[attr-defined]
        token_type=TokenType.ACCESS,
        role="admin",
        settings=settings,
    )
    api_client.cookies.set(settings.auth_cookie_name, token)
    yield api_client


@pytest.fixture
def celery_eager() -> Iterator[object]:
    """Run Celery tasks inline, without a broker.

    Celery's own supported testing mode. It verifies task logic, routing
    configuration, and how a task handles failure — but not the broker round
    trip or genuine concurrency, which need a running Redis.
    """
    # Importing the task modules is what registers them. A worker does this
    # through autodiscovery on boot; in-process there is no boot.
    import workers.classification.classify
    import workers.crawler.crawl
    import workers.discord.extract
    import workers.discord.validate
    import workers.discovery.deduplicate
    import workers.discovery.search  # noqa: F401
    from workers.app import celery_app

    previous = {
        "task_always_eager": celery_app.conf.task_always_eager,
        "task_eager_propagates": celery_app.conf.task_eager_propagates,
        "broker_url": celery_app.conf.broker_url,
        "result_backend": celery_app.conf.result_backend,
    }

    celery_app.conf.update(
        task_always_eager=True,
        task_eager_propagates=True,
        broker_url="memory://",
        result_backend="cache+memory://",
    )
    yield celery_app
    celery_app.conf.update(**previous)


@pytest.fixture
def no_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop pipeline stages queueing the next one.

    Each stage queues its successor in production. Under Celery's eager mode
    that would run the entire chain inline, so a test of one stage would
    silently exercise all of them. Tests that want the chain drive it
    explicitly.
    """
    from workers.classification import classify
    from workers.crawler import crawl
    from workers.discord import extract, validate
    from workers.discovery import directories, search

    for task in (
        crawl.fetch_page,
        extract.extract_from_result,
        validate.validate_invite,
        classify.classify_server,
        search.run_query,
        directories.browse_directory,
    ):
        monkeypatch.setattr(task, "delay", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def _sources_configured(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make the search sources look configured.

    A discovery job now refuses to start when none of its sources have
    credentials, which is right in production and would otherwise make every
    pipeline test assert on that refusal instead of on the pipeline. Nothing
    here reaches the network — the adapters themselves are stubbed per test.
    """
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")
    monkeypatch.setenv("REDDIT_CLIENT_ID", "test-id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "test-secret")
    # Pinned so that a test clearing the settings cache to change a source's
    # configuration does not also rotate the signing key and invalidate the
    # session cookie it is authenticating with.
    monkeypatch.setenv("JWT_SECRET_KEY", "test-signing-key-not-used-anywhere-real")

    from backend.core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
