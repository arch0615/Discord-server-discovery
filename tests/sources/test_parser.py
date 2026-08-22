"""HTML parsing.

Real pages are malformed, truncated, and full of boilerplate. A parser that
raises on any of it stops the crawl finding communities, so tolerance is the
property under test as much as correctness.
"""

from __future__ import annotations

import pytest

from sources.crawler.parser import MAX_TEXT_CHARS, context_around, parse_page

FULL_PAGE = """
<!doctype html>
<html lang="en-GB">
<head>
  <title>  Warehouse   Workers Hub  </title>
  <meta name="description" content="A community for warehouse staff.">
  <meta property="og:site_name" content="Worker Forums">
</head>
<body>
  <nav><a href="/about">About us</a></nav>
  <h1>Warehouse Workers</h1>
  <h2>Join us</h2>
  <p>We run a Discord for night shift staff.</p>
  <a href="https://discord.gg/example123">Join our Discord</a>
  <a href="/local/page">Relative link</a>
  <script>var tracking = "should not appear";</script>
  <style>.hidden { display: none }</style>
  <footer><a href="https://discord.com/invite/footer99">Footer invite</a></footer>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------------


def test_title_is_extracted_and_whitespace_collapsed() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert page.title == "Warehouse Workers Hub"


def test_description_and_site_name_are_read_from_meta() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert page.description == "A community for warehouse staff."
    assert page.site_name == "Worker Forums"


def test_language_is_reduced_to_its_base_tag() -> None:
    """en-GB and en are the same language for classification purposes."""
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert page.language == "en"


def test_headings_are_collected() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert page.headings == ["Warehouse Workers", "Join us"]


def test_og_title_is_used_when_there_is_no_title_tag() -> None:
    html = '<html><head><meta property="og:title" content="Fallback"></head></html>'

    assert parse_page(html, "https://example.test/").title == "Fallback"


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------


def test_script_and_style_content_is_excluded() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert "should not appear" not in page.text
    assert "display: none" not in page.text


def test_readable_body_text_is_kept() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert "night shift staff" in page.text


def test_text_is_capped() -> None:
    """Beyond the cap it is boilerplate, and it would only inflate AI input."""
    html = f"<html><body><p>{'word ' * 20000}</p></body></html>"

    assert len(parse_page(html, "https://example.test/").text) <= MAX_TEXT_CHARS


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


def test_links_are_absolutised_against_the_page_url() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/dir/hub")

    assert "https://example.test/local/page" in page.links


def test_discord_links_are_found_in_hrefs() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert "https://discord.gg/example123" in page.links


def test_links_in_stripped_regions_are_still_collected() -> None:
    """An invite in a footer is still an invite."""
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert "https://discord.com/invite/footer99" in page.links


def test_anchor_text_is_kept_as_context() -> None:
    page = parse_page(FULL_PAGE, "https://example.test/hub")

    assert page.link_text["https://discord.gg/example123"] == "Join our Discord"


def test_duplicate_links_are_collapsed() -> None:
    html = """
    <html><body>
      <a href="https://example.test/a">One</a>
      <a href="https://example.test/a">Again</a>
    </body></html>
    """

    assert parse_page(html, "https://example.test/").links == ["https://example.test/a"]


@pytest.mark.parametrize(
    "href",
    ["#section", "javascript:void(0)", "mailto:a@b.test", "tel:+1234", "data:text/html,x"],
)
def test_non_page_hrefs_are_dropped(href: str) -> None:
    html = f'<html><body><a href="{href}">x</a></body></html>'

    assert parse_page(html, "https://example.test/").links == []


def test_link_order_is_preserved() -> None:
    """Order carries meaning: earlier links are usually more prominent."""
    html = """
    <html><body>
      <a href="https://example.test/first">1</a>
      <a href="https://example.test/second">2</a>
      <a href="https://example.test/third">3</a>
    </body></html>
    """

    page = parse_page(html, "https://example.test/")

    assert page.links == [
        "https://example.test/first",
        "https://example.test/second",
        "https://example.test/third",
    ]


# ---------------------------------------------------------------------------
# Tolerance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        "",
        "not html at all",
        "<html><body><p>unclosed",
        "<html><body><a href=>broken</a></body></html>",
        "<<<>>>",
        "<html>" + "<div>" * 500,
    ],
)
def test_malformed_pages_do_not_raise(html: str) -> None:
    page = parse_page(html, "https://example.test/")

    assert page.url == "https://example.test/"


def test_an_empty_page_reports_itself_empty() -> None:
    assert parse_page("", "https://example.test/").is_empty is True


def test_a_page_with_only_a_link_is_not_empty() -> None:
    html = '<html><body><a href="https://discord.gg/x">j</a></body></html>'

    assert parse_page(html, "https://example.test/").is_empty is False


# ---------------------------------------------------------------------------
# Context extraction
# ---------------------------------------------------------------------------


def test_context_surrounds_the_match() -> None:
    """An invite alone says nothing; the words around it are the evidence."""
    text = (
        "Some preamble here. " * 20
        + "Warehouse night shift crew, join discord.gg/example123 to chat. "
        + "More text afterwards. " * 20
    )

    context = context_around(text, "discord.gg/example123", window=200)

    assert "discord.gg/example123" in context
    assert "night shift crew" in context
    assert len(context) <= 260


def test_context_falls_back_to_the_start_when_absent() -> None:
    context = context_around("no match in here", "missing", window=10)

    assert context == "no match i"
