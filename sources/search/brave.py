"""Brave Search adapter.

Brave is the first provider because it publishes a free tier, so a new
installation can run real discovery without a billing relationship. The
abstraction exists precisely so this is a replaceable choice
(specification section 32).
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
from sources.http import build_client, default_headers
from sources.quota import DailyQuota
from sources.rate_limit import RateLimiter, RateLimitPolicy

logger = get_logger(__name__)

API_URL = "https://api.search.brave.com/res/v1/web/search"

#: Brave caps a single response at 20 results, so deeper coverage means paging.
MAX_RESULTS_PER_REQUEST = 20


class BraveSearchProvider(SearchProvider):
    """Queries the Brave Search API."""

    name = "brave"
    source_type = SourceType.SEARCH_ENGINE

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.default_policy = RateLimitPolicy(
            requests_per_minute=self.settings.search_requests_per_minute,
            max_concurrent=self.settings.search_max_concurrent,
            max_retries=3,
            base_backoff=timedelta(seconds=2),
            max_backoff=timedelta(seconds=30),
        )
        super().__init__(rate_limiter)

        self.quota = DailyQuota(limit=self.settings.search_daily_request_limit)
        self._client = client
        self._owns_client = client is None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.brave_search_api_key)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=self.settings.search_timeout_seconds,
                settings=self.settings,
            )
        return self._client

    def _headers(self) -> dict[str, str]:
        """Auth headers, sent per request rather than baked into the client.

        A caller may supply its own client — for connection pooling, or a mock
        in a test — and if authentication lived only in that client's defaults
        it would be silently dropped on every injected client.
        """
        return {
            **default_headers(self.settings),
            "Accept": "application/json",
            "X-Subscription-Token": self.settings.brave_search_api_key,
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
        """Report state without spending a request.

        Deliberately does not issue a live query: a health check that costs
        quota is one an operator learns to avoid running.
        """
        if not self.is_configured:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DISABLED,
                detail="No BRAVE_SEARCH_API_KEY configured",
            )

        blocked = self.rate_limiter.blocked_for(self.name)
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

        failures = self.rate_limiter.failure_count(self.name)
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
        """Map one Brave result onto the common shape."""
        return SearchResultItem(
            title=raw.get("title"),
            url=str(raw.get("url", "")),
            snippet=raw.get("description"),
            rank=rank,
            source_type=self.source_type,
            raw=raw,
        )

    async def search(
        self, query: str, *, limit: int = 20, offset: int = 0
    ) -> list[SearchResultItem]:
        """Run one query, paging until ``limit`` results are collected.

        Pages are fetched sequentially rather than concurrently: they share one
        rate limit, so firing them together would only queue inside the limiter
        while making the burst look worse from the provider's side.
        """
        if not self.is_configured:
            raise ProviderNotConfigured(
                "Brave Search has no API key configured.", provider=self.name
            )

        collected: list[SearchResultItem] = []
        page_offset = offset

        while len(collected) < limit:
            wanted = min(MAX_RESULTS_PER_REQUEST, limit - len(collected))

            if self.quota.would_exceed():
                raise ProviderQuotaExceeded(
                    f"Daily limit of {self.quota.limit} search requests reached.",
                    provider=self.name,
                )

            # Bind the loop variables explicitly: a bare closure over them
            # would read whatever they hold when the call finally runs, which
            # is a bug waiting for the day this stops being awaited inline.
            async def fetch(
                count: int = wanted, page: int = page_offset
            ) -> list[dict[str, Any]]:
                return await self._fetch_page(query, count=count, offset=page)

            page_results = await self._guarded("search", fetch)
            self.quota.consume()

            if not page_results:
                break

            start_rank = offset + len(collected) + 1
            collected.extend(
                self.normalise_result(raw, start_rank + index)
                for index, raw in enumerate(page_results)
            )

            # A short page means the provider has no more to give; asking again
            # would spend a request to receive nothing.
            if len(page_results) < wanted:
                break

            page_offset += 1

        return collected[:limit]

    async def _fetch_page(
        self, query: str, *, count: int, offset: int
    ) -> list[dict[str, Any]]:
        """One API call. Translates transport and status codes into our errors."""
        try:
            response = await self._http().get(
                API_URL,
                headers=self._headers(),
                params={
                    "q": query,
                    "count": count,
                    # Brave pages by result-set index, not by result number.
                    "offset": offset,
                    "safesearch": "off",
                    "result_filter": "web",
                },
            )
        except httpx.TimeoutException as error:
            raise ProviderUnavailable("Brave Search timed out.", provider=self.name) from error
        except httpx.HTTPError as error:
            raise ProviderUnavailable(
                "Could not reach Brave Search.", provider=self.name
            ) from error

        if response.status_code == 429:
            raise ProviderRateLimited(
                "Brave Search rate limit reached.",
                provider=self.name,
                retry_after=_retry_after(response),
            )
        if response.status_code in {401, 403}:
            raise ProviderAuthError("Brave Search rejected the API key.", provider=self.name)
        if response.status_code == 422:
            # A malformed query is our bug, not an outage; do not retry it.
            raise ProviderAuthError(
                "Brave Search rejected the request parameters.", provider=self.name
            )
        if response.status_code >= 500:
            raise ProviderUnavailable(
                f"Brave Search returned {response.status_code}.", provider=self.name
            )
        if response.status_code != 200:
            raise ProviderUnavailable(
                f"Unexpected status {response.status_code} from Brave Search.",
                provider=self.name,
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise ProviderUnavailable(
                "Brave Search returned a malformed response.", provider=self.name
            ) from error

        results = payload.get("web", {}).get("results", [])
        if not isinstance(results, list):
            return []
        return [entry for entry in results if isinstance(entry, dict)]


def _retry_after(response: httpx.Response) -> timedelta | None:
    """Read the provider's own retry instruction, when it gave one."""
    header = response.headers.get("Retry-After")
    if not header:
        return None
    try:
        return timedelta(seconds=float(header))
    except ValueError:
        # The header may be an HTTP date; falling back to None lets our own
        # backoff apply rather than guessing at a parse.
        return None
