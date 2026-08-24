"""Discords.com, browsed through its public tag listings.

Checked before implementing (see docs/SOURCES.md):

* robots.txt permits `*`, disallowing only `/api/`, `/api-v2/`, `/auth`, `/rpc`
  and a couple of internal paths. The tag listings are not among them, and the
  internal API is — so this reads the pages a visitor sees and leaves the API
  alone even though it would be far more convenient.
* The listing pages return 200 to an honestly identified client with no
  challenge of any kind.

The listings are client-rendered, so the links are not in the initial HTML.
That is a rendering problem, not a permission problem — the site puts no gate in
front of them — and the project already has a renderer for exactly this shape of
page. The site's own search endpoint returns nothing without a session, so this
browses tags instead of pretending to search.
"""

from __future__ import annotations

import re

from sources.directory.base import DirectoryAdapter, DirectorySite

SITE = DirectorySite(
    name="discords_com",
    base_url="https://discords.com",
    listing_url="https://discords.com/servers/tag/{tag}?page={page}",
    # A community's own page. Excludes /servers/tag/... and /servers/search,
    # which are listings rather than communities.
    detail_path=re.compile(r"^/servers/(?!tag/|search)[A-Za-z0-9_-]{3,}$"),
    requires_rendering=True,
    # The directory's own vocabulary, not ours. It categorises by interest, so
    # only a few of its tags contain work communities at all — naming them
    # beats reading every listing the site has.
    tags=(
        "Business",
        "Community",
        "Learning",
        "Support",
        "Technology",
        "Programming",
        "Money",
        "Career",
    ),
    max_pages=3,
)

#: Occupation keywords that suggest a directory tag. Deliberately small: a
#: directory's tags describe interests, and most occupations map to the same
#: few general ones rather than to something specific.
_TAG_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"nurse|nursing|care|health|medical|cna", re.I), "Support"),
    (re.compile(r"driver|delivery|truck|courier|logistics", re.I), "Business"),
    (re.compile(r"warehouse|packag|forklift|material", re.I), "Business"),
    (re.compile(r"retail|cashier|sales|grocer", re.I), "Business"),
    (re.compile(r"cook|chef|kitchen|restaurant|server|barista", re.I), "Community"),
    (re.compile(r"clean|janitor|housekeep|maintenance", re.I), "Support"),
    (re.compile(r"security|guard", re.I), "Support"),
    (re.compile(r"teach|tutor|train|apprentice|student", re.I), "Learning"),
    (re.compile(r"tech|it |support|help ?desk|develop", re.I), "Technology"),
    (re.compile(r"pay|wage|salary|union|job|career|hiring", re.I), "Career"),
)


class DiscordsComDirectory(DirectoryAdapter):
    """Reads Discords.com tag listings."""

    site = SITE

    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        """Pick the directory's tags that suit an occupation's keywords.

        Always includes the general tags: a niche occupation is more likely to
        appear in a broad community than to have a tag of its own, and reading
        only a matched tag would miss most of what is there.
        """
        matched: list[str] = []
        joined = " ".join(terms)

        for pattern, tag in _TAG_HINTS:
            if pattern.search(joined) and tag not in matched:
                matched.append(tag)

        for fallback in ("Career", "Business", "Community"):
            if fallback not in matched:
                matched.append(fallback)

        return tuple(matched)
