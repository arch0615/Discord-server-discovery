"""OAuth2 for Reddit's API.

Reddit's documented programmatic access is OAuth2. The client-credentials
grant fits this application: it reads public listings and acts as no user, so
there is no account to authorise and no user data in scope.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta

import httpx

from backend.core.config import Settings
from backend.core.logging import get_logger
from sources.errors import ProviderAuthError, ProviderRateLimited, ProviderUnavailable

logger = get_logger(__name__)

# The suppression below is for ruff's hardcoded-credential check, which
# matches on the name. This is Reddit's documented public token endpoint.
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"  # noqa: S105

#: Refresh this many seconds before the token actually expires, so a request is
#: never sent with a token that lapses mid-flight.
EXPIRY_MARGIN_SECONDS = 60


@dataclass(frozen=True, slots=True)
class Token:
    """An access token and the moment it stops being usable."""

    value: str
    expires_at: float

    def is_usable(self, *, now: float | None = None) -> bool:
        return (now or time.monotonic()) < self.expires_at - EXPIRY_MARGIN_SECONDS


def user_agent(settings: Settings) -> str:
    """Reddit's required User-Agent format.

    Reddit asks for platform, app id, version, and a way to reach the author,
    and throttles generic agents harder. The username is included when set;
    without it the agent is still specific, which is the part that matters most.
    """
    base = "python:discord-workforce-discovery:0.1"
    return f"{base} (by /u/{settings.reddit_username})" if settings.reddit_username else base


class TokenProvider:
    """Fetches and caches an application access token.

    The token is held in memory rather than in Redis: it is per-process, cheap
    to re-obtain, and putting a credential in a shared cache buys little.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token: Token | None = None

    def invalidate(self) -> None:
        """Discard the held token so the next call fetches a fresh one.

        Called when Reddit rejects a token it previously issued, which happens
        when an app's credentials are rotated or revoked.
        """
        self._token = None

    async def token(self, client: httpx.AsyncClient) -> str:
        """Return a usable token, fetching one if the held token has lapsed."""
        if self._token is not None and self._token.is_usable():
            return self._token.value

        self._token = await self._fetch(client)
        return self._token.value

    async def _fetch(self, client: httpx.AsyncClient) -> Token:
        try:
            response = await client.post(
                TOKEN_URL,
                data={"grant_type": "client_credentials"},
                # Credentials are passed per request rather than held on the
                # client: a caller may inject its own client, and auth that
                # lived in that client's defaults would be silently dropped
                # (docs/CONVENTIONS.md section 12).
                auth=(self.settings.reddit_client_id, self.settings.reddit_client_secret),
                headers={"User-Agent": user_agent(self.settings)},
            )
        except httpx.TimeoutException as error:
            raise ProviderUnavailable(
                "Reddit timed out issuing a token.", provider="reddit"
            ) from error
        except httpx.HTTPError as error:
            raise ProviderUnavailable(
                "Could not reach Reddit to authenticate.", provider="reddit"
            ) from error

        if response.status_code in {401, 403}:
            raise ProviderAuthError(
                "Reddit rejected the client credentials.", provider="reddit"
            )
        if response.status_code == 429:
            raise ProviderRateLimited(
                "Reddit rate limited the token request.",
                provider="reddit",
                retry_after=_retry_after(response),
            )
        if response.status_code != 200:
            raise ProviderUnavailable(
                f"Reddit returned {response.status_code} for a token.", provider="reddit"
            )

        payload = response.json()
        value = payload.get("access_token")
        if not value:
            raise ProviderAuthError("Reddit returned no access token.", provider="reddit")

        # Reddit issues hour-long tokens; the default is a floor, not a guess
        # at what it will send.
        lifetime = float(payload.get("expires_in") or 3600)
        logger.info("Obtained a Reddit access token", extra={"lifetime_seconds": lifetime})

        return Token(value=str(value), expires_at=time.monotonic() + lifetime)


def _retry_after(response: httpx.Response) -> timedelta | None:
    """Read Reddit's own retry instruction, when it gave one."""
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return timedelta(seconds=float(raw))
    except ValueError:
        # An HTTP-date form falls back to our own backoff rather than a guess.
        return None
