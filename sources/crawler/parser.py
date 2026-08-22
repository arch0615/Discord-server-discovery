"""Turning a fetched page into the facts the pipeline needs.

Three things come out of a page:

* **Structure** — title, description, headings — used as classification input.
* **Text** — the readable body, used for keyword scoring and as context for the
  classifier.
* **Links** — every anchor, so Discord invites can be found in href attributes
  as well as in visible text.

The parser is deliberately tolerant. Real pages are malformed, and a crawl that
raises on bad markup stops finding communities.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from backend.core.logging import get_logger

logger = get_logger(__name__)

#: Elements whose text is never page content.
_NON_CONTENT_TAGS = (
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "iframe",
    "nav",
    "footer",
    "header",
    "form",
)

#: Cap on extracted text. Beyond this the tail is navigation and boilerplate,
#: and it would only inflate what gets sent to the classifier.
MAX_TEXT_CHARS = 20_000

_WHITESPACE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n{3,}")


@dataclass(frozen=True, slots=True)
class PageContent:
    """Everything the pipeline reads from one page."""

    url: str
    title: str | None = None
    description: str | None = None
    #: og:site_name, useful when a directory page describes a community.
    site_name: str | None = None
    language: str | None = None
    text: str = ""
    headings: list[str] = field(default_factory=list)
    #: Absolute URLs of every anchor, de-duplicated, order preserved.
    links: list[str] = field(default_factory=list)
    #: Anchor text keyed by URL, so a link's label can be used as context.
    link_text: dict[str, str] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not self.text and not self.title and not self.links


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    collapsed = _WHITESPACE.sub(" ", value).strip()
    return collapsed or None


def _meta(
    soup: BeautifulSoup, *, name: str | None = None, prop: str | None = None
) -> str | None:
    """Read a meta tag's content by name or by property."""
    # find() takes a broad attrs mapping; a plain dict[str, str] is invariant
    # against it, so the key is passed positionally by name instead.
    tag = (
        soup.find("meta", attrs={"name": name})
        if name
        else soup.find("meta", attrs={"property": prop or ""})
    )
    if isinstance(tag, Tag):
        content = tag.get("content")
        if isinstance(content, str):
            return _clean(content)
    return None


def parse_page(html: str, url: str) -> PageContent:
    """Extract structure, text, and links from a page.

    Never raises: malformed markup is normal on the open web, and a crawl that
    stops on it stops finding communities.
    """
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception as error:  # Broad: any parser failure must degrade, not stop.
        logger.info(
            "Falling back to the built-in HTML parser",
            extra={"url": url, "error_type": type(error).__name__},
        )
        try:
            soup = BeautifulSoup(html, "html.parser")
        except Exception:
            logger.warning("Could not parse page at all", extra={"url": url})
            return PageContent(url=url)

    title = _clean(soup.title.string if soup.title and soup.title.string else None)
    if not title:
        title = _meta(soup, prop="og:title")

    description = _meta(soup, name="description") or _meta(soup, prop="og:description")
    site_name = _meta(soup, prop="og:site_name")

    language = None
    html_tag = soup.find("html")
    if isinstance(html_tag, Tag):
        lang = html_tag.get("lang")
        if isinstance(lang, str):
            # "en-GB" and "en" are the same language for our purposes.
            language = _clean(lang.split("-")[0].lower())

    headings = [
        cleaned
        for tag in soup.find_all(["h1", "h2", "h3"], limit=40)
        if (cleaned := _clean(tag.get_text(" ", strip=True)))
    ]

    # Links are collected before non-content elements are stripped: a Discord
    # invite in a page footer is still a Discord invite.
    links: list[str] = []
    link_text: dict[str, str] = {}
    seen: set[str] = set()

    for anchor in soup.find_all("a", href=True, limit=2000):
        href = anchor.get("href")
        if not isinstance(href, str):
            continue

        absolute = _absolutise(href, url)
        if absolute is None or absolute in seen:
            continue

        seen.add(absolute)
        links.append(absolute)
        label = _clean(anchor.get_text(" ", strip=True))
        if label:
            link_text[absolute] = label[:200]

    for tag in soup.find_all(_NON_CONTENT_TAGS):
        tag.decompose()

    raw_text = soup.get_text("\n", strip=True)
    text = _BLANK_LINES.sub("\n\n", _WHITESPACE.sub(" ", raw_text))[:MAX_TEXT_CHARS]

    return PageContent(
        url=url,
        title=title,
        description=description,
        site_name=site_name,
        language=language,
        text=text,
        headings=headings,
        links=links,
        link_text=link_text,
    )


def _absolutise(href: str, base_url: str) -> str | None:
    """Resolve a href against the page URL, dropping what cannot be fetched."""
    href = href.strip()
    if not href or href.startswith("#"):
        return None

    lowered = href.lower()
    # mailto:, javascript:, data: and friends are not pages.
    if lowered.startswith(("javascript:", "mailto:", "tel:", "data:", "about:")):
        return None

    try:
        absolute = urljoin(base_url, href)
    except ValueError:
        return None

    parsed = urlparse(absolute)
    if parsed.scheme not in {"http", "https"}:
        return None
    if not parsed.netloc:
        return None

    return absolute


def context_around(text: str, needle: str, *, window: int = 400) -> str:
    """Text surrounding a match, used as classification context.

    A Discord invite on its own says nothing about who a community is for. The
    words around it are the actual evidence, so they travel with it.
    """
    index = text.find(needle)
    if index == -1:
        return text[:window]

    start = max(0, index - window // 2)
    end = min(len(text), index + len(needle) + window // 2)
    return text[start:end].strip()
