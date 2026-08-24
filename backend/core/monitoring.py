"""Error monitoring.

Optional by construction: with no DSN configured, nothing is initialised and
every function here is a no-op. A self-hosted deployment must be able to run
without sending anything anywhere, and a developer must be able to run the test
suite without a monitoring account.

Two things matter more than the wiring.

**Nothing personal leaves.** This application holds operator accounts and reads
public pages about real communities. An error report is a place PII escapes by
accident — in a cookie, a header, a query string, a form body, an exception
message. Everything is scrubbed on the way out, and `send_default_pii` stays
off regardless of what is configured.

**Reports carry the correlation ids.** An exception that names its request and
its discovery job can be matched to the log lines around it; one that does not
is a traceback with no context.
"""

from __future__ import annotations

import re
from typing import Any

from backend.core.config import Settings
from backend.core.context import current
from backend.core.logging import get_logger

logger = get_logger(__name__)

#: Header, cookie, and field names whose values never leave this process. The
#: match is on the name, case-insensitively, and by substring so that
#: "x-api-key", "api_key" and "apiKey" are all caught.
_SENSITIVE = (
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "secret",
    "password",
    "passwd",
    "api-key",
    "api_key",
    "apikey",
    "session",
    "csrf",
    "email",
    "x-subscription-token",
)

REDACTED = "[redacted]"

#: Values worth scrubbing wherever they appear, including inside a message
#: string where no field name protects them.
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Email addresses: operator accounts are keyed by them.
    (
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[email]",
    ),
    # A bearer token or an API key that made it into a message.
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+"), "bearer [redacted]"),
    # A credential passed in a query string or a connection URL. Discord
    # invite codes are public and deliberately not matched here.
    (
        re.compile(r"(?i)\b(token|secret|password|api_key)=[^\s&\"']+"),
        r"\1=[redacted]",
    ),
)


def _is_sensitive(name: object) -> bool:
    lowered = str(name).lower()
    return any(marker in lowered for marker in _SENSITIVE)


def scrub(value: Any, *, depth: int = 0) -> Any:
    """Recursively redact anything that should not leave this process.

    Depth-limited: an event is arbitrary nested data, and a cyclic or very deep
    structure must not turn error reporting into the outage.
    """
    if depth > 12:
        return value

    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive(key) else scrub(item, depth=depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [scrub(item, depth=depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(scrub(item, depth=depth + 1) for item in value)
    if isinstance(value, str):
        return _scrub_text(value)
    return value


def _scrub_text(text: str) -> str:
    """Redact values that carry no field name to protect them."""
    if len(text) > 20_000:
        # Beyond this it is a page body or a dump, not a message. Truncating
        # keeps the report readable and bounds what can escape in it.
        text = text[:20_000] + " …[truncated]"

    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def before_send(event: Any, _hint: dict[str, Any]) -> Any:
    """Scrub an event and attach this project's correlation ids.

    Runs on every event, including ones the integrations produce, so nothing
    reaches the wire without passing through here.
    """
    event.pop("user", None)
    request = event.get("request")
    if isinstance(request, dict):
        # A query string can carry a token; the body can carry a password.
        request.pop("cookies", None)
        request.pop("data", None)
        request["query_string"] = ""

    scrubbed: dict[str, Any] = scrub(event)

    identifiers = current()
    if identifiers:
        tags = scrubbed.setdefault("tags", {})
        if isinstance(tags, dict):
            tags.update({key: str(value) for key, value in identifiers.items()})

    return scrubbed


def configure_sentry(settings: Settings, *, component: str) -> bool:
    """Initialise error monitoring, if a DSN is configured.

    Returns whether it was enabled, so a caller can log the fact once rather
    than leaving an operator guessing whether reports are actually going out.
    """
    if not settings.sentry_dsn:
        logger.info("Error monitoring is not configured", extra={"component": component})
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.celery import CeleryIntegration
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
    except ImportError:
        logger.warning(
            "SENTRY_DSN is set but the SDK is not installed", extra={"component": component}
        )
        return False

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment or settings.app_env,
        release=settings.sentry_release or None,
        # Never on, whatever is configured. The integrations would otherwise
        # attach usernames, IP addresses, and request bodies.
        send_default_pii=False,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        # Errors are always sent; performance data is sampled. A discovery run
        # is thousands of similar spans, and paying to store all of them buys
        # nothing the counters do not already say.
        sample_rate=1.0,
        before_send=before_send,
        integrations=[
            StarletteIntegration(),
            FastApiIntegration(),
            CeleryIntegration(),
            SqlalchemyIntegration(),
        ],
        # Local variables can hold a password mid-authentication.
        include_local_variables=False,
        max_request_body_size="never",
    )
    sentry_sdk.set_tag("component", component)

    logger.info(
        "Error monitoring enabled",
        extra={
            "component": component,
            "environment": settings.sentry_environment or settings.app_env,
        },
    )
    return True
