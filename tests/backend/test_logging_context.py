"""Correlation identifiers on every log line (specification section 61).

Structured fields are only half an answer. The question an operator asks is
"what happened during job 7", and these are the tests that keep it answerable.
"""

from __future__ import annotations

import json
import logging
from io import StringIO

import pytest
from httpx import AsyncClient

from backend.core.context import (
    CorrelationFilter,
    current,
    job_context,
    job_id_var,
    new_request_id,
    request_context,
)
from backend.core.logging import ConsoleFormatter, JsonFormatter, get_logger


def _capture(formatter: logging.Formatter) -> tuple[logging.Logger, StringIO]:
    """A logger writing to a buffer, filtered exactly as the real one is."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    handler.addFilter(CorrelationFilter())

    logger = logging.getLogger(f"test.correlation.{id(stream)}")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger, stream


# ---------------------------------------------------------------------------
# The filter
# ---------------------------------------------------------------------------


def test_a_bound_job_id_reaches_the_line() -> None:
    logger, stream = _capture(JsonFormatter())

    with job_context(7):
        logger.info("Crawled a page")

    assert json.loads(stream.getvalue())["job_id"] == 7


def test_an_unbound_identifier_is_absent_rather_than_null() -> None:
    """A null field in every line is noise; an absent one is a fact."""
    logger, stream = _capture(JsonFormatter())

    logger.info("Nothing bound")

    assert "job_id" not in json.loads(stream.getvalue())


def test_a_library_line_is_correlated_too() -> None:
    """The filter is on the handler, so httpx and SQLAlchemy lines get it."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(CorrelationFilter())

    library = logging.getLogger("httpx.test-double")
    library.handlers = [handler]
    library.setLevel(logging.INFO)
    library.propagate = False

    with job_context(11):
        library.info("HTTP Request: GET https://example.test")

    assert json.loads(stream.getvalue())["job_id"] == 11


def test_an_explicit_value_wins_over_the_ambient_one() -> None:
    """A caller naming a job has more specific knowledge than the context."""
    logger, stream = _capture(JsonFormatter())
    adapter = get_logger(logger.name)

    with job_context(7):
        adapter.info("Classified", extra={"job_id": 99})

    assert json.loads(stream.getvalue())["job_id"] == 99


def test_the_console_format_shows_them_too() -> None:
    logger, stream = _capture(ConsoleFormatter())

    with request_context("abc123"), job_context(4):
        logger.info("Started")

    line = stream.getvalue()
    assert "request_id='abc123'" in line
    assert "job_id=4" in line


def test_context_does_not_leak_out_of_its_block() -> None:
    """A recycled worker process must not mislabel the next task."""
    with job_context(5):
        assert job_id_var.get() == 5

    assert job_id_var.get() is None
    assert current() == {}


def test_nested_contexts_restore_the_outer_value() -> None:
    with job_context(1):
        with job_context(2):
            assert job_id_var.get() == 2
        assert job_id_var.get() == 1


def test_generated_ids_are_short_and_unique() -> None:
    ids = {new_request_id() for _ in range(200)}

    assert len(ids) == 200
    assert all(len(value) == 12 for value in ids)


# ---------------------------------------------------------------------------
# The HTTP edge
# ---------------------------------------------------------------------------


async def test_a_response_carries_its_request_id(api_client: AsyncClient) -> None:
    """The one string a person reporting a problem can hand over."""
    response = await api_client.get("/api/health")

    assert response.headers["X-Request-ID"]


async def test_an_inbound_request_id_is_adopted(api_client: AsyncClient) -> None:
    """A trace started by a proxy or a client survives into these logs."""
    response = await api_client.get("/api/health", headers={"X-Request-ID": "trace-abc-123"})

    assert response.headers["X-Request-ID"] == "trace-abc-123"


async def test_a_hostile_request_id_is_stripped(api_client: AsyncClient) -> None:
    """It reaches log files, so it cannot be allowed to forge fields in them."""
    response = await api_client.get(
        "/api/health",
        headers={"X-Request-ID": 'evil" job_id="99\nFAKE LINE'},
    )

    echoed = response.headers["X-Request-ID"]
    assert '"' not in echoed
    assert "\n" not in echoed
    assert " " not in echoed


async def test_an_overlong_request_id_is_bounded(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/health", headers={"X-Request-ID": "a" * 500})

    assert len(response.headers["X-Request-ID"]) == 64


async def test_each_request_gets_its_own_id(api_client: AsyncClient) -> None:
    first = await api_client.get("/api/health")
    second = await api_client.get("/api/health")

    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


# ---------------------------------------------------------------------------
# Database errors
# ---------------------------------------------------------------------------


def test_an_integrity_error_names_the_constraint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The constraint that rejected a write is almost always the answer."""
    from sqlalchemy.exc import IntegrityError

    from backend.core.database import _log_database_error

    class _Diag:
        constraint_name = "uq_discord_servers_guild_id"
        table_name = "discord_servers"

    class _Original(Exception):
        diag = _Diag()

    error = IntegrityError("INSERT ...", {}, _Original("duplicate key"))

    with caplog.at_level(logging.WARNING):
        _log_database_error(error)

    record = caplog.records[-1]
    assert record.constraint == "uq_discord_servers_guild_id"
    assert record.table == "discord_servers"


def test_an_unreachable_database_is_logged_as_an_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A different problem from a rejected write, with a different fix."""
    from sqlalchemy.exc import OperationalError

    from backend.core.database import _log_database_error

    error = OperationalError("SELECT 1", {}, Exception("connection refused"))

    with caplog.at_level(logging.WARNING):
        _log_database_error(error)

    assert caplog.records[-1].levelno == logging.ERROR
    assert "unreachable" in caplog.records[-1].getMessage()


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------


def test_a_task_binds_the_job_it_was_given() -> None:
    """Read from the task's own arguments rather than threaded through calls."""
    from workers.app import _bind_task_context, _clear_task_context
    from workers.discovery.search import run_query

    try:
        _bind_task_context(task_id="t-1", task=run_query, args=(), kwargs={"job_id": 12})
        assert current()["job_id"] == 12
        assert current()["task_id"] == "t-1"
        assert current()["task_name"] == "workers.discovery.search.run_query"
    finally:
        _clear_task_context()


def test_a_positional_job_id_is_found_too() -> None:
    """Stages are called positionally as often as not."""
    from workers.app import _bind_task_context, _clear_task_context
    from workers.discovery.search import run_query

    try:
        # run_query(self, query_id, job_id)
        _bind_task_context(task_id="t-2", task=run_query, args=(None, 5, 12), kwargs={})
        assert current()["job_id"] == 12
    finally:
        _clear_task_context()


def test_a_task_without_a_job_binds_none() -> None:
    """A maintenance task belongs to no run and must not claim one."""
    from workers.app import _bind_task_context, _clear_task_context
    from workers.maintenance import tasks

    try:
        _bind_task_context(task_id="t-3", task=tasks.prune_old_logs, args=(), kwargs={})
        assert "job_id" not in current()
        assert current()["task_id"] == "t-3"
    finally:
        _clear_task_context()


def test_clearing_leaves_nothing_behind() -> None:
    """Celery recycles processes; a stale job id would mislabel the next task."""
    from workers.app import _bind_task_context, _clear_task_context
    from workers.discovery.search import run_query

    _bind_task_context(task_id="t-4", task=run_query, args=(), kwargs={"job_id": 3})
    _clear_task_context()

    assert current() == {}
