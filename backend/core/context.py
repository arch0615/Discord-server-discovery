"""Correlation identifiers carried alongside the work, not through it.

Structured logs are only half of an answer. The question an operator actually
asks is "what happened during job 7?" or "why did that request fail?", and
answering it means every line emitted anywhere in the stack has to name the
request or job it belongs to.

Threading an id through every function signature would reach into the crawler,
the parser, the rate limiter, and the classifier — none of which have any
business knowing about jobs. Context variables carry it out of band instead:
set once at the edge, read by a logging filter, attached to every record.

Context variables are per-task in asyncio and per-thread otherwise, so a
concurrent request or a parallel worker never sees another's identifiers.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

#: Set at the HTTP edge, one per request.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

#: Set when a discovery job's work is running, in the API and in workers alike,
#: so a line written by the crawler can be traced back to the run that caused it.
job_id_var: ContextVar[int | None] = ContextVar("job_id", default=None)

#: Set by the Celery wrapper, so a task's lines can be found from a task id.
task_id_var: ContextVar[str | None] = ContextVar("task_id", default=None)
task_name_var: ContextVar[str | None] = ContextVar("task_name", default=None)


def new_request_id() -> str:
    """A short, unique-enough id for one request.

    Twelve hex characters: long enough that a collision within a log retention
    window is not a concern, short enough to be read aloud and grepped for.
    """
    return uuid.uuid4().hex[:12]


@contextmanager
def request_context(request_id: str | None = None) -> Iterator[str]:
    """Bind a request id for the duration of a block."""
    value = request_id or new_request_id()
    token = request_id_var.set(value)
    try:
        yield value
    finally:
        request_id_var.reset(token)


@contextmanager
def job_context(job_id: int | None) -> Iterator[None]:
    """Bind a discovery job id for the duration of a block."""
    token = job_id_var.set(job_id)
    try:
        yield
    finally:
        job_id_var.reset(token)


@contextmanager
def task_context(task_id: str | None, task_name: str | None) -> Iterator[None]:
    """Bind a Celery task's identity for the duration of a block."""
    id_token = task_id_var.set(task_id)
    name_token = task_name_var.set(task_name)
    try:
        yield
    finally:
        task_id_var.reset(id_token)
        task_name_var.reset(name_token)


def current() -> dict[str, str | int]:
    """The identifiers currently in scope, omitting any that are unset."""
    values: dict[str, str | int] = {}
    for key, var in (
        ("request_id", request_id_var),
        ("job_id", job_id_var),
        ("task_id", task_id_var),
        ("task_name", task_name_var),
    ):
        value = var.get()
        if value is not None:
            values[key] = value
    return values


class CorrelationFilter(logging.Filter):
    """Attaches the identifiers in scope to every record passing through.

    A filter rather than an adapter: this has to reach records emitted by
    libraries — SQLAlchemy, httpx, uvicorn — that know nothing about this
    project's loggers, and a filter on the handler sees all of them.

    An explicit value on the call site wins. A caller that names a job id has
    more specific knowledge than the ambient context does.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in current().items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True
