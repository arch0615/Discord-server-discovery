"""Reading a source's content signals from wherever a community was found.

The directory adapters read `Content-Signal` from a site they are configured
for. This answers the same question for an arbitrary URL, which is what the
classification stage needs: a community's source URL can be any host on the
open web, not just a directory the project knows about.

Backed by the shared robots.txt cache, so asking costs nothing after the first
request per origin.
"""

from __future__ import annotations

from backend.core.config import Settings
from backend.core.logging import get_logger
from sources.crawler.robots import RobotsCache
from sources.directory.protections import ContentSignals, parse_content_signals

logger = get_logger(__name__)


class SignalReader:
    """Content signals by URL, cached per origin."""

    def __init__(
        self, *, settings: Settings | None = None, robots: RobotsCache | None = None
    ) -> None:
        self.robots = robots or RobotsCache(settings=settings)

    async def close(self) -> None:
        await self.robots.close()

    async def for_url(self, url: str | None) -> ContentSignals:
        """What the host of ``url`` says its content may be used for.

        A URL that cannot be read — absent, malformed, or an unreachable host —
        yields no signals, which the specification defines as neither granting
        nor restricting. Nothing is inferred from silence in either direction.
        """
        if not url:
            return ContentSignals()

        try:
            body = await self.robots.body_for(url)
        except Exception as error:  # Broad: a signal lookup must never fail a stage.
            logger.info(
                "Could not read content signals",
                extra={"page_url": url, "error_type": type(error).__name__},
            )
            return ContentSignals()

        return parse_content_signals(body)
