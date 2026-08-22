"""Database engine, session management, and health reporting.

One async engine is created per process and shared. Sessions are short-lived
and scoped to a request or a task; nothing holds a session across an await it
does not control.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine(settings: Settings | None = None) -> AsyncEngine:
    """Build the async engine.

    ``pool_pre_ping`` costs one cheap round trip per checkout and in exchange
    removes the class of failure where a connection dropped by the server (a
    restart, an idle timeout) surfaces as an error on the next real query.
    """
    settings = settings or get_settings()

    return create_async_engine(
        settings.sqlalchemy_url,
        echo=settings.db_echo_sql,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_recycle=settings.db_pool_recycle_seconds,
        pool_pre_ping=True,
        future=True,
    )


def get_engine() -> AsyncEngine:
    """Return the process-wide engine, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = create_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the process-wide session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    """Close all pooled connections. Called on shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        logger.info("Database engine disposed")
    _engine = None
    _session_factory = None


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Transactional scope for code outside a request, such as a worker task.

    Commits on success, rolls back on any exception, and always closes.
    """
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a session for one request.

    The request handler owns the transaction boundary: a handler that writes
    commits explicitly. This dependency guarantees rollback and close, so a
    failed request never leaks a connection or leaves a transaction open.
    """
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


@dataclass(frozen=True, slots=True)
class DatabaseHealth:
    """Outcome of a health probe."""

    reachable: bool
    latency_ms: float | None = None
    error: str | None = None
    pool: dict[str, Any] | None = None


async def check_database_health() -> DatabaseHealth:
    """Probe the database with a trivial query.

    Never raises: the readiness endpoint must be able to report that the
    database is down rather than failing itself (use case UC-99).
    """
    started = time.perf_counter()
    try:
        engine = get_engine()
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

        latency_ms = (time.perf_counter() - started) * 1000
        pool = engine.pool
        return DatabaseHealth(
            reachable=True,
            latency_ms=round(latency_ms, 2),
            pool={
                "size": getattr(pool, "size", lambda: None)(),
                "checked_out": getattr(pool, "checkedout", lambda: None)(),
            },
        )
    except Exception as exc:  # Broad by design: the probe must never raise.
        logger.warning(
            "Database health probe failed", extra={"error_type": type(exc).__name__}
        )
        # The message may name a host or user; the readiness payload gets a
        # generic string and the detail goes to the log only.
        return DatabaseHealth(reachable=False, error=type(exc).__name__)
