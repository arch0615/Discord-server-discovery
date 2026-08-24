"""Handing a parsed page between the crawl and extraction stages.

Runs against fakeredis, so the suite passes without a live server.
"""

from __future__ import annotations

import pytest
from fakeredis import aioredis

from sources.crawler import cache as page_cache
from sources.crawler.parser import PageContent

URL = "https://example.test/community"


@pytest.fixture
def redis(monkeypatch: pytest.MonkeyPatch) -> aioredis.FakeRedis:
    client = aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("backend.core.redis.get_client", lambda: client)
    return client


async def test_a_stored_page_comes_back_whole(redis: aioredis.FakeRedis) -> None:
    del redis
    page = PageContent(
        url=URL,
        text="Join our warehouse crew on discord.gg/abc123",
        links=["https://discord.gg/abc123", "https://example.test/about"],
        link_text={"https://discord.gg/abc123": "Our Discord"},
    )

    assert await page_cache.store(URL, page)
    loaded = await page_cache.load(URL)

    assert loaded is not None
    assert loaded.text == page.text
    assert loaded.links == page.links
    assert loaded.link_text == page.link_text


async def test_an_uncached_page_is_a_miss(redis: aioredis.FakeRedis) -> None:
    del redis
    assert await page_cache.load("https://example.test/never-fetched") is None


async def test_a_corrupt_entry_is_a_miss_not_a_crash(
    redis: aioredis.FakeRedis,
) -> None:
    """A miss falls back to fetching; raising would fail the whole stage."""
    from backend.core.redis import key

    await redis.set(key("cache", "page:" + "0" * 64), "not json")
    await redis.set(key("cache", page_cache._name(URL)), "{not json")

    assert await page_cache.load(URL) is None


async def test_a_partial_entry_is_a_miss(redis: aioredis.FakeRedis) -> None:
    """A payload written by an older version must not load half-empty."""
    from backend.core.redis import key

    await redis.set(key("cache", page_cache._name(URL)), '{"text": "only text"}')

    assert await page_cache.load(URL) is None


async def test_urls_do_not_collide(redis: aioredis.FakeRedis) -> None:
    del redis
    await page_cache.store("https://a.test/", PageContent(url="a", text="page a"))
    await page_cache.store("https://b.test/", PageContent(url="b", text="page b"))

    first = await page_cache.load("https://a.test/")
    second = await page_cache.load("https://b.test/")

    assert first is not None and first.text == "page a"
    assert second is not None and second.text == "page b"


async def test_a_very_long_url_still_keys(redis: aioredis.FakeRedis) -> None:
    """Keys are hashed, so URL length cannot produce an oversized key."""
    del redis
    url = "https://example.test/" + "x" * 4000

    assert await page_cache.store(url, PageContent(url=url, text="long"))
    loaded = await page_cache.load(url)

    assert loaded is not None and loaded.text == "long"
