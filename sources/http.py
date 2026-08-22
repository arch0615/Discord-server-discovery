"""Shared HTTP client for outbound source requests.

Every request the system makes to an external service goes out through here, so
the identifying user agent and the timeout are applied in one place rather than
being remembered at each call site.
"""

from __future__ import annotations

import httpx

from backend.core.config import Settings, get_settings


#: Sent on every outbound request. It names the tool and carries a contact URL,
#: so a source operator who sees the traffic can reach someone about it. That is
#: the cheapest thing this project can do to be a good citizen.
def user_agent(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return settings.crawler_user_agent


def default_headers(settings: Settings | None = None) -> dict[str, str]:
    """Headers every outbound request carries.

    Returned per request rather than only set as client defaults: a caller may
    supply its own client, and the identifying User-Agent must not depend on
    which client happened to be constructed. Being reachable by a source
    operator is not optional.
    """
    return {
        "User-Agent": user_agent(settings),
        "Accept-Encoding": "gzip, deflate",
    }


def build_client(
    *,
    timeout_seconds: float | None = None,
    headers: dict[str, str] | None = None,
    settings: Settings | None = None,
) -> httpx.AsyncClient:
    """Create an HTTP client with the project's defaults applied."""
    settings = settings or get_settings()

    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds or settings.crawler_timeout_seconds),
        headers={**default_headers(settings), **(headers or {})},
        follow_redirects=True,
        # A modest connection pool: the rate limiter, not the pool, is what
        # governs how fast requests go out.
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
    )
