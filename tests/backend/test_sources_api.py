"""Source catalogue and health endpoints (use cases UC-47, UC-60)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


async def test_the_catalogue_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.get("/api/sources")).status_code == 401


async def test_every_source_type_is_listed(admin_client: AsyncClient) -> None:
    """A source with no adapter is still listed; "not built yet" is an answer."""
    from backend.core.enums import SourceType

    body = (await admin_client.get("/api/sources")).json()

    assert {entry["source_type"] for entry in body} == {source.value for source in SourceType}


async def test_a_searchable_source_is_marked_available_when_configured(
    admin_client: AsyncClient,
) -> None:
    body = (await admin_client.get("/api/sources")).json()
    reddit = next(entry for entry in body if entry["source_type"] == "reddit")

    assert reddit["searchable"] is True
    assert reddit["configured"] is True
    assert reddit["available"] is True
    assert reddit["reason"] is None
    assert reddit["name"] == "reddit"


async def test_an_unconfigured_source_says_why_it_is_unavailable(
    admin_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The form disables it with this reason rather than refusing after submit."""
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)

    from backend.core.config import get_settings

    get_settings.cache_clear()

    body = (await admin_client.get("/api/sources")).json()
    reddit = next(entry for entry in body if entry["source_type"] == "reddit")

    assert reddit["searchable"] is True
    assert reddit["available"] is False
    assert "Credentials" in reddit["reason"]

    get_settings.cache_clear()


async def test_a_source_with_no_adapter_is_not_selectable(
    admin_client: AsyncClient,
) -> None:
    """Offering it in a launch form would queue work nothing can run."""
    body = (await admin_client.get("/api/sources")).json()
    forum = next(entry for entry in body if entry["source_type"] == "forum")

    assert forum["searchable"] is False
    assert forum["available"] is False
    assert "No adapter yet" in forum["reason"]


async def test_a_browsed_source_is_selectable(admin_client: AsyncClient) -> None:
    """A directory is read rather than queried, and still runs."""
    body = (await admin_client.get("/api/sources")).json()
    directory = next(entry for entry in body if entry["source_type"] == "directory")

    assert directory["searchable"] is True
    assert directory["available"] is True
    assert directory["reason"] is None
    # Named by its adapters, so the page says which directories are meant.
    assert "discords_com" in directory["name"]


async def test_the_catalogue_does_not_contact_anything(
    admin_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A form should not wait on the network to render its checkboxes."""
    import sources.http

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the catalogue built an outbound HTTP client")

    # Patching the factory rather than httpx itself: the test client is httpx
    # too, and blocking that would prove nothing about the endpoint.
    monkeypatch.setattr(sources.http, "build_client", refuse)

    assert (await admin_client.get("/api/sources")).status_code == 200


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


async def test_health_reports_every_searchable_adapter(
    admin_client: AsyncClient,
) -> None:
    body = (await admin_client.get("/api/sources/health")).json()

    assert {entry["source_type"] for entry in body} == {
        "search_engine",
        "reddit",
        "directory",
    }
    assert all(entry["status"] for entry in body)
    assert any(entry["name"] == "discords_com" for entry in body)


async def test_health_does_not_spend_request_quota(
    admin_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A health check that costs quota is one an operator learns to avoid."""
    import sources.reddit.search
    import sources.search.brave

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the health check built an outbound HTTP client")

    monkeypatch.setattr(sources.search.brave, "build_client", refuse)
    monkeypatch.setattr(sources.reddit.search, "build_client", refuse)

    assert (await admin_client.get("/api/sources/health")).status_code == 200


async def test_one_broken_adapter_does_not_hide_the_others(
    admin_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source that cannot answer a health check is itself a finding."""
    from sources.reddit.search import RedditSearchProvider

    async def explode(_self: object) -> None:
        raise RuntimeError("adapter is broken")

    monkeypatch.setattr(RedditSearchProvider, "health_check", explode)

    body = (await admin_client.get("/api/sources/health")).json()
    by_type = {entry["source_type"]: entry for entry in body}

    assert by_type["reddit"]["status"] == "unavailable"
    assert "health check itself failed" in by_type["reddit"]["detail"]
    # The working adapter still reported.
    assert by_type["search_engine"]["status"] == "healthy"


async def test_an_unconfigured_adapter_reports_disabled(
    admin_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)

    from backend.core.config import get_settings

    get_settings.cache_clear()

    body = (await admin_client.get("/api/sources/health")).json()
    brave = next(entry for entry in body if entry["source_type"] == "search_engine")

    assert brave["status"] == "disabled"

    get_settings.cache_clear()
