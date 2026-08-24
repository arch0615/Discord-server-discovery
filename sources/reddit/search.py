"""Reddit discovery adapter.

Reddit is where invites to worker communities are most often shared publicly —
someone asks "is there a Discord for this job?" and someone answers with a
link. This reads public post listings through Reddit's documented API. It never
reads private subreddits, never messages anyone, and never acts as a user: the
client-credentials grant has no account behind it.

A post's own body usually carries the invite, so the body is returned as the
result's snippet. That lets the extraction stage find invites without fetching
reddit.com a second time — which matters more here than elsewhere, because
Reddit's rate limits are strict and its robots.txt is restrictive.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx

from backend.core.config import Settings, get_settings
from backend.core.enums import SourceStatus, SourceType
from backend.core.logging import get_logger
from sources.base import ProviderHealth, SearchProvider, SearchResultItem
from sources.errors import (
    ProviderAuthError,
    ProviderNotConfigured,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderUnavailable,
)
from sources.http import build_client
from sources.quota import DailyQuota
from sources.rate_limit import RateLimiter, RateLimitPolicy
from sources.reddit.auth import TokenProvider, user_agent

logger = get_logger(__name__)

API_BASE = "https://oauth.reddit.com"

#: Reddit caps a listing page at 100 items.
MAX_RESULTS_PER_REQUEST = 100

#: Reddit's own relevance ranking over all time. Discovery is not looking for
#: what is popular today; a two-year-old thread naming a community is still a
#: lead, and often a better one.
SORT = "relevance"
TIME_RANGE = "all"


class RedditSearchProvider(SearchProvider):
    """Searches public Reddit posts through the official API."""

    name = "reddit"
    source_type = SourceType.REDDIT

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
        token_provider: TokenProvider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.default_policy = RateLimitPolicy(
            requests_per_minute=self.settings.reddit_requests_per_minute,
            max_concurrent=self.settings.reddit_max_concurrent,
            max_retries=3,
            base_backoff=timedelta(seconds=2),
            max_backoff=timedelta(seconds=60),
        )
        super().__init__(rate_limiter)

        self.quota = DailyQuota(limit=self.settings.reddit_daily_request_limit)
        self.tokens = token_provider or TokenProvider(self.settings)
        self._client = client
        self._owns_client = client is None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.reddit_client_id and self.settings.reddit_client_secret)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=self.settings.reddit_timeout_seconds,
                settings=self.settings,
            )
        return self._client

    async def _headers(self) -> dict[str, str]:
        """Auth and identification, sent per request.

        Reddit's User-Agent requirement is its own — a generic agent is
        throttled harder — so this does not reuse the crawler's.
        """
        token = await self.tokens.token(self._http())
        return {
            "Authorization": f"Bearer {token}",
            "User-Agent": user_agent(self.settings),
            "Accept": "application/json",
        }

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
        return None

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    async def health_check(self) -> ProviderHealth:
        """Report state without spending a request against the listing budget."""
        if not self.is_configured:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DISABLED,
                detail="No REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET configured",
            )

        blocked = self.rate_limiter.blocked_for(self.target)
        if blocked > 0:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.RATE_LIMITED,
                detail=f"Rate limited for another {blocked:.0f}s",
            )

        if not self.quota.unlimited and self.quota.remaining() == 0:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.RATE_LIMITED,
                detail=f"Daily quota of {self.quota.limit} requests is spent",
            )

        failures = self.rate_limiter.failure_count(self.target)
        if failures >= 3:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DEGRADED,
                detail=f"{failures} consecutive failures",
            )

        remaining = self.quota.remaining()
        return ProviderHealth(
            name=self.name,
            status=SourceStatus.HEALTHY,
            detail=(
                "unlimited requests remaining today"
                if remaining < 0
                else f"{remaining} requests remaining today"
            ),
        )

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def normalise_result(self, raw: dict[str, Any], rank: int) -> SearchResultItem:
        """Map one Reddit post onto the common shape.

        The URL is the post's own permalink rather than whatever it links out
        to. A link post's target is usually the community's website, but the
        discussion is where the invite and the context are, and the discussion
        is what the pipeline should read.
        """
        permalink = raw.get("permalink")
        url = f"https://www.reddit.com{permalink}" if permalink else str(raw.get("url", ""))

        return SearchResultItem(
            title=raw.get("title"),
            url=url,
            # The post body carries the invite far more often than the title.
            snippet=_snippet(raw),
            rank=rank,
            source_type=self.source_type,
            raw=raw,
        )

    async def search(
        self, query: str, *, limit: int = 20, offset: int = 0
    ) -> list[SearchResultItem]:
        """Search public posts, paging by cursor until ``limit`` is reached.

        Reddit pages by an opaque `after` cursor rather than an offset, so a
        non-zero ``offset`` is honoured by walking forward — the interface is
        shared with offset-based providers and cannot assume either model.
        """
        if not self.is_configured:
            raise ProviderNotConfigured(
                "Reddit has no client credentials configured.", provider=self.name
            )

        subreddits = self.settings.reddit_default_subreddits
        path = f"/r/{'+'.join(subreddits)}/search" if subreddits else "/search"

        collected: list[SearchResultItem] = []
        cursor: str | None = None
        skipped = 0

        while len(collected) < limit + offset:
            wanted = min(MAX_RESULTS_PER_REQUEST, limit + offset - len(collected) - skipped)
            if wanted <= 0:
                break

            if self.quota.would_exceed():
                raise ProviderQuotaExceeded(
                    f"Daily limit of {self.quota.limit} Reddit requests reached.",
                    provider=self.name,
                )

            # Bind the loop variables explicitly rather than closing over them:
            # a bare closure reads whatever they hold when the call runs.
            async def fetch(
                count: int = wanted, after: str | None = cursor
            ) -> tuple[list[dict[str, Any]], str | None]:
                return await self._fetch_page(query, path=path, count=count, after=after)

            posts, cursor = await self._guarded("search", fetch)
            self.quota.consume()

            if not posts:
                break

            for raw in posts:
                if skipped < offset:
                    skipped += 1
                    continue
                collected.append(self.normalise_result(raw, len(collected) + offset + 1))

            # No cursor means Reddit has no more to give; asking again would
            # spend a request to receive the same page.
            if cursor is None:
                break

        return collected[:limit]

    async def _fetch_page(
        self, query: str, *, path: str, count: int, after: str | None
    ) -> tuple[list[dict[str, Any]], str | None]:
        """One listing request. Returns its posts and the next cursor."""
        params: dict[str, str | int] = {
            "q": query,
            "limit": count,
            "sort": SORT,
            "t": TIME_RANGE,
            "type": "link",
            # Without this a subreddit-scoped search silently searches all of
            # Reddit, which is not what the operator configured.
            "restrict_sr": "true" if path != "/search" else "false",
            # Reddit's own filter for adult content. Discovery is looking for
            # occupational communities; this is not the corpus to search.
            "include_over_18": "false",
        }
        if after:
            params["after"] = after

        try:
            response = await self._http().get(
                f"{API_BASE}{path}", headers=await self._headers(), params=params
            )
        except httpx.TimeoutException as error:
            raise ProviderUnavailable("Reddit timed out.", provider=self.name) from error
        except httpx.HTTPError as error:
            raise ProviderUnavailable("Could not reach Reddit.", provider=self.name) from error

        if response.status_code == 401:
            # The token was rejected, which normally means it was revoked or
            # rotated. Drop it so the retry authenticates afresh rather than
            # replaying a credential Reddit has already refused.
            self.tokens.invalidate()
            raise ProviderUnavailable("Reddit rejected the access token.", provider=self.name)
        if response.status_code == 403:
            raise ProviderAuthError(
                "Reddit refused the request; the app may lack the required scope.",
                provider=self.name,
            )
        if response.status_code == 429:
            raise ProviderRateLimited(
                "Reddit rate limit reached.",
                provider=self.name,
                retry_after=_rate_limit_reset(response),
            )
        if response.status_code >= 500:
            raise ProviderUnavailable(
                f"Reddit returned {response.status_code}.", provider=self.name
            )
        if response.status_code != 200:
            raise ProviderUnavailable(
                f"Reddit returned an unexpected {response.status_code}.", provider=self.name
            )

        return _listing(response)


def _listing(response: httpx.Response) -> tuple[list[dict[str, Any]], str | None]:
    """Unwrap Reddit's listing envelope, tolerating a shape that has changed."""
    try:
        payload = response.json()
    except ValueError:
        raise ProviderUnavailable(
            "Reddit returned a malformed response.", provider="reddit"
        ) from None

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return [], None

    children = data.get("children")
    if not isinstance(children, list):
        return [], None

    posts = [
        child["data"]
        for child in children
        if isinstance(child, dict) and isinstance(child.get("data"), dict)
    ]
    after = data.get("after")
    return posts, str(after) if after else None


def _snippet(raw: dict[str, Any]) -> str | None:
    """The post's text, or its outbound link when it has no text.

    A link post carries no body, and returning nothing would tell the
    classifier less than the destination URL does.
    """
    body = raw.get("selftext")
    if isinstance(body, str) and body.strip():
        return body.strip()

    outbound = raw.get("url_overridden_by_dest") or raw.get("url")
    return str(outbound) if outbound else None


def _rate_limit_reset(response: httpx.Response) -> timedelta | None:
    """Seconds until Reddit's limit resets, from its own headers.

    Reddit sends x-ratelimit-reset rather than Retry-After on a 429, but sends
    both in some paths, so both are read.
    """
    for header in ("retry-after", "x-ratelimit-reset"):
        raw = response.headers.get(header)
        if not raw:
            continue
        try:
            return timedelta(seconds=float(raw))
        except ValueError:
            continue
    return None
