"""Structured logging setup.

Console format for local work, JSON for deployed environments so logs can be
shipped and queried. Log records carry the fields the specification asks for:
timestamp, level, logger, and whatever structured context the call site
attaches via ``extra``.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import MutableMapping
from typing import Any

from backend.core.config import Settings
from backend.core.context import CorrelationFilter

# Attributes present on every LogRecord; anything else was attached by a call
# site through ``extra`` and belongs in the structured payload.
_RESERVED = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


class JsonFormatter(logging.Formatter):
    """Renders records as single-line JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


class ConsoleFormatter(logging.Formatter):
    """Compact human-readable format, with structured context appended."""

    def format(self, record: logging.LogRecord) -> str:
        base = (
            f"{self.formatTime(record, '%H:%M:%S')} "
            f"{record.levelname:<8} {record.name:<32} {record.getMessage()}"
        )

        context = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _RESERVED and not key.startswith("_")
        }
        if context:
            rendered = " ".join(f"{k}={v!r}" for k, v in context.items())
            base = f"{base}  [{rendered}]"

        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"

        return base


def configure_logging(settings: Settings) -> None:
    """Install the root handler. Safe to call more than once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter() if settings.log_format == "json" else ConsoleFormatter()
    )
    # On the handler, not on a logger: this has to reach records emitted by
    # SQLAlchemy, httpx and uvicorn, which know nothing about this project's
    # loggers but whose lines are exactly the ones worth correlating.
    handler.addFilter(CorrelationFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    # Uvicorn installs its own handlers; route them through ours instead.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True


class SafeExtraLogger(logging.LoggerAdapter[logging.Logger]):
    """Logger that will not crash on a colliding ``extra`` key.

    Python raises ``KeyError: Attempt to overwrite 'name' in LogRecord`` when
    ``extra`` carries a key that shadows a built-in record attribute — and
    ``name``, ``module``, ``filename``, and ``message`` are all natural things
    to want to log. Raising from a log call means a logging mistake takes down
    the request it was describing. Colliding keys are renamed instead.
    """

    def process(
        self, msg: object, kwargs: MutableMapping[str, Any]
    ) -> tuple[object, MutableMapping[str, Any]]:
        extra = kwargs.get("extra")
        if extra:
            kwargs["extra"] = {
                (f"ctx_{key}" if key in _RESERVED else key): value
                for key, value in extra.items()
            }
        return msg, kwargs


def get_logger(name: str) -> SafeExtraLogger:
    """Return a module logger. Prefer ``get_logger(__name__)``."""
    return SafeExtraLogger(logging.getLogger(name), {})
