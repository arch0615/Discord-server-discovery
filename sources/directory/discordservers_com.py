"""Discordservers.com, browsed through its public category listings.

Checked before implementing (see docs/SOURCES.md):

* robots.txt permits `*`, disallowing only account, billing, and admin paths
  plus `/server/*/bump` and `/server/*/premium`. Category listings and community
  pages are not among them.
* It publishes `Content-Signal: search=yes,ai-train=no,use=reference`. Both are
  honoured: this catalogues, and nothing here trains a model on anything.
* Listing pages return 200 to an honestly identified client with no challenge.
  The page carries Cloudflare's passive script more than a megabyte in, well
  past where a challenge would announce itself, so it is correctly read as
  content rather than as a gate.
* It publishes a sitemap, and the category listing URLs below were taken from
  it rather than guessed — the site's own list of what it wants crawled.

A community's page is keyed by its Discord guild id rather than by a slug, so
the URL alone identifies the server. The pipeline still reads the page for the
invite, which is what actually has to be validated.
"""

from __future__ import annotations

import re

from sources.directory.base import DirectoryAdapter, DirectorySite

SITE = DirectorySite(
    name="discordservers_com",
    base_url="https://discordservers.com",
    listing_url="https://discordservers.com/search/{tag}?page={page}",
    # A community's page: /server/<guild id>. Excludes /server/<id>/bump and
    # /server/<id>/premium, which robots.txt disallows anyway.
    detail_path=re.compile(r"^/server/\d{15,25}$"),
    requires_rendering=True,
    # From the site's own sitemap. Its vocabulary is interest-led, so these are
    # the few categories where work communities actually appear.
    tags=(
        "community",
        "social",
        "chill",
        "hangout",
        "crypto",
        "music",
    ),
    max_pages=3,
)

#: Occupation keywords that suggest one of this site's categories. Small on
#: purpose: a category list built for hobbies has little to say about frontline
#: work, and pretending otherwise would only spend requests on bad listings.
_TAG_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"crypto|trading|invest|finance", re.I), "crypto"),
    (re.compile(r"music|dj|audio|sound", re.I), "music"),
)


class DiscordserversComDirectory(DirectoryAdapter):
    """Reads Discordservers.com category listings."""

    site = SITE

    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        """Pick this site's categories for an occupation's keywords.

        The general categories always run. This directory has no occupational
        vocabulary at all, so a work community here is one that filed itself
        under "community" — and reading only a keyword-matched category would
        find almost nothing.
        """
        matched: list[str] = []
        joined = " ".join(terms)

        for pattern, tag in _TAG_HINTS:
            if pattern.search(joined) and tag not in matched:
                matched.append(tag)

        for general in ("community", "social", "hangout"):
            if general not in matched:
                matched.append(general)

        return tuple(matched)
