"""Browser rendering.

Most of these run without a browser installed, because the parts that matter
most — the escalation decision and the policy checks — happen before one is
started. The tests that need a real browser are skipped when Playwright is
absent, so the suite passes on a deployment that never renders pages.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from sources.crawler.browser import (
    BLOCKED_RESOURCE_TYPES,
    BrowserRenderer,
    check_availability,
    should_render,
)
from sources.crawler.fetcher import FetchOutcome, FetchResult
from sources.crawler.robots import RobotsCache

playwright_installed = True
try:  # pragma: no cover - depends on the optional extra
    import playwright.async_api  # noqa: F401
except ImportError:  # pragma: no cover
    playwright_installed = False

needs_browser = pytest.mark.skipif(
    not playwright_installed, reason="Playwright extra is not installed"
)


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "crawler_browser_enabled": True,
        "crawler_requests_per_minute": 6000,
        "crawler_browser_timeout_seconds": 10,
    }
    return Settings(**(base | overrides))


def _ok_result(html: str) -> FetchResult:
    return FetchResult(
        url="https://example.test/page",
        outcome=FetchOutcome.OK,
        final_url="https://example.test/page",
        status_code=200,
        content_type="text/html",
        html=html,
    )


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------


def test_rendering_is_off_by_default() -> None:
    """It is an order of magnitude heavier than a fetch; opting in is required."""
    availability = check_availability(Settings())

    assert availability.available is False
    assert "disabled" in availability.detail.lower()


def test_availability_explains_a_missing_install(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("playwright"):
            raise ImportError("no playwright")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    availability = check_availability(_settings())

    assert availability.available is False
    # The message tells the operator exactly what to run.
    assert "uv sync --extra browser" in availability.detail


# ---------------------------------------------------------------------------
# Escalation decision
# ---------------------------------------------------------------------------


def test_a_page_with_real_content_is_not_re_rendered() -> None:
    """Rendering everything would cost an order of magnitude for no benefit."""
    html = (
        "<html><body><h1>Warehouse Workers</h1>"
        f"<p>{'Real readable content about warehouse staff. ' * 10}</p>"
        '<a href="https://discord.gg/x">Join</a></body></html>'
    )

    assert should_render(_ok_result(html)) is False


def test_an_empty_shell_page_is_escalated() -> None:
    """The shape of a client-rendered application: loaded, but nothing in it."""
    html = '<html><head><title>Loading…</title></head><body><div id="app"></div></body></html>'

    assert should_render(_ok_result(html)) is True


def test_a_failed_fetch_is_not_escalated() -> None:
    """Rendering will not fix a 404."""
    failed = FetchResult(
        url="https://example.test/x", outcome=FetchOutcome.HTTP_ERROR, status_code=404
    )

    assert should_render(failed) is False


def test_a_page_with_links_but_little_text_is_not_escalated() -> None:
    """A link list is content, even without prose."""
    html = (
        "<html><body>"
        + "".join(f'<a href="https://example.test/{index}">{index}</a>' for index in range(20))
        + "</body></html>"
    )

    assert should_render(_ok_result(html)) is False


# ---------------------------------------------------------------------------
# Policy applies to the render path too
# ---------------------------------------------------------------------------


async def test_a_blocked_host_is_refused_before_a_browser_starts() -> None:
    """A second code path must not become a way around the crawl rules."""
    renderer = BrowserRenderer(settings=_settings())

    result = await renderer.render("http://169.254.169.254/latest/meta-data/")

    assert result.outcome is FetchOutcome.BLOCKED_HOST
    await renderer.close()


async def test_robots_disallow_is_honoured_on_the_render_path() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        )
    )
    settings = _settings()
    renderer = BrowserRenderer(
        settings=settings, robots=RobotsCache(settings=settings, client=client)
    )

    result = await renderer.render("https://example.test/page")

    assert result.outcome is FetchOutcome.ROBOTS_DISALLOWED
    await renderer.close()


async def test_rendering_while_disabled_reports_rather_than_raises() -> None:
    renderer = BrowserRenderer(settings=Settings(crawler_browser_enabled=False))

    result = await renderer.render("https://example.test/page")

    assert result.outcome is FetchOutcome.NETWORK_ERROR
    assert result.error is not None
    await renderer.close()


# ---------------------------------------------------------------------------
# Resource blocking
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "resource_type", ["image", "media", "font", "stylesheet", "websocket"]
)
def test_heavy_resources_are_blocked(resource_type: str) -> None:
    """Blocking these is most of why rendering is affordable at all."""
    assert resource_type in BLOCKED_RESOURCE_TYPES


@pytest.mark.parametrize("resource_type", ["document", "script", "xhr", "fetch"])
def test_resources_that_produce_content_are_allowed(resource_type: str) -> None:
    assert resource_type not in BLOCKED_RESOURCE_TYPES


# ---------------------------------------------------------------------------
# Real rendering
# ---------------------------------------------------------------------------


@needs_browser
async def test_a_client_rendered_page_yields_its_content(tmp_path: Any) -> None:
    """The whole reason this exists: content that only appears after JS runs."""
    import sources.crawler.browser as browser_module
    from sources.crawler.parser import parse_page

    page = tmp_path / "index.html"
    page.write_text(
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
        <title>Loading…</title></head><body><div id="app"></div>
        <script>
          setTimeout(function () {
            document.getElementById('app').innerHTML =
              '<h1>Warehouse Directory</h1>' +
              '<a href="https://discord.gg/rendered123">Join</a>';
            document.title = 'Warehouse Directory';
          }, 50);
        </script></body></html>""",
        encoding="utf-8",
    )

    settings = _settings(crawler_respect_robots_txt=False)
    renderer = BrowserRenderer(settings=settings)
    # file:// URLs have no host, which the public-host guard rejects; the guard
    # itself is covered by its own test above.
    original = browser_module.is_blocked_host
    browser_module.is_blocked_host = lambda url: False
    try:
        result = await renderer.render(page.as_uri())
    finally:
        browser_module.is_blocked_host = original
        await renderer.close()

    assert result.ok
    parsed = parse_page(result.html or "", page.as_uri())
    assert parsed.title == "Warehouse Directory"
    assert "https://discord.gg/rendered123" in parsed.links


@needs_browser
async def test_the_browser_shuts_down_cleanly() -> None:
    """A leaked browser outlives the worker and holds hundreds of megabytes."""
    renderer = BrowserRenderer(settings=_settings())
    await renderer._ensure_browser()

    await renderer.close()
    await renderer.close()  # Idempotent.

    assert renderer._browser is None
