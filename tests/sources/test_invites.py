"""Discord invite extraction and normalisation (use cases UC-15, UC-16).

Normalisation is what makes deduplication possible: if two references to the
same community do not collapse to the same string, that community is discovered
twice and counted as two.
"""

from __future__ import annotations

import pytest

from sources.discord.invites import (
    ExtractedInvite,
    extract_invites,
    is_valid_invite_code,
    normalise_invite_url,
    parse_invite_code,
)

CANONICAL = "https://discord.gg/abc123"


# ---------------------------------------------------------------------------
# Every shape collapses to one canonical URL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "https://discord.gg/abc123",
        "http://discord.gg/abc123",
        "discord.gg/abc123",
        "www.discord.gg/abc123",
        "https://www.discord.gg/abc123",
        "https://discord.com/invite/abc123",
        "http://discord.com/invite/abc123",
        "discord.com/invite/abc123",
        "https://discordapp.com/invite/abc123",
        "https://ptb.discord.com/invite/abc123",
        "https://canary.discord.com/invite/abc123",
        "HTTPS://DISCORD.GG/abc123",
    ],
)
def test_every_invite_form_normalises_to_the_same_url(value: str) -> None:
    assert normalise_invite_url(value) == CANONICAL


def test_tracking_parameters_are_stripped() -> None:
    assert (
        normalise_invite_url("https://discord.gg/abc123?utm_source=reddit&ref=x") == CANONICAL
    )


def test_a_trailing_slash_does_not_create_a_second_form() -> None:
    assert normalise_invite_url("https://discord.gg/abc123/") == CANONICAL


def test_surrounding_text_does_not_prevent_extraction() -> None:
    assert normalise_invite_url("Join us at discord.gg/abc123 today!") == CANONICAL


# ---------------------------------------------------------------------------
# Code parsing
# ---------------------------------------------------------------------------


def test_the_code_is_extracted_from_any_form() -> None:
    assert parse_invite_code("https://discord.com/invite/abc123") == "abc123"
    assert parse_invite_code("discord.gg/abc123") == "abc123"


def test_a_vanity_code_with_hyphens_is_accepted() -> None:
    assert parse_invite_code("https://discord.gg/warehouse-workers") == "warehouse-workers"


@pytest.mark.parametrize(
    "value",
    [
        "https://example.test/page",
        "https://discord.gg/",
        "discord.gg",
        "not a url at all",
        "",
        "https://notdiscord.gg/abc123",
        "https://evil.discord.gg.attacker.test/abc123",
        "mydiscord.gg/abc123",
    ],
)
def test_non_invites_yield_nothing(value: str) -> None:
    assert parse_invite_code(value) is None
    assert normalise_invite_url(value) is None


@pytest.mark.parametrize(
    "path",
    ["login", "register", "channels", "developers", "terms", "nitro", "store"],
)
def test_discords_own_routes_are_not_treated_as_invites(path: str) -> None:
    """A link to discord.com/login is not a community."""
    assert parse_invite_code(f"https://discord.com/{path}") is None


def test_discord_com_requires_the_invite_path() -> None:
    """Without this, discord.com/anything yields a bogus code."""
    assert parse_invite_code("https://discord.com/somepage") is None
    assert parse_invite_code("https://discord.com/invite/somepage") == "somepage"


def test_a_numeric_only_code_is_rejected() -> None:
    """Almost always a channel or user id caught by a loose match."""
    assert is_valid_invite_code("123456789012345678") is False


def test_an_overlong_code_is_rejected() -> None:
    assert is_valid_invite_code("x" * 60) is False


@pytest.mark.parametrize("code", ["abc123", "warehouse-workers", "a", "AbC_123-xyz"])
def test_plausible_codes_are_accepted(code: str) -> None:
    assert is_valid_invite_code(code) is True


# ---------------------------------------------------------------------------
# Page extraction
# ---------------------------------------------------------------------------


def test_invites_are_found_in_readable_text() -> None:
    text = "Our warehouse crew hangs out at discord.gg/warehouse1 every evening."

    invites = extract_invites(text=text)

    assert len(invites) == 1
    assert invites[0].code == "warehouse1"
    assert invites[0].url == "https://discord.gg/warehouse1"


def test_invites_are_found_in_link_hrefs() -> None:
    """An invite is as often a button as it is a written-out URL."""
    invites = extract_invites(
        text="Click below to join.",
        links=["https://discord.com/invite/fromhref"],
    )

    assert [invite.code for invite in invites] == ["fromhref"]


def test_the_same_invite_in_text_and_href_is_returned_once() -> None:
    invites = extract_invites(
        text="Join at https://discord.gg/same1",
        links=["https://discord.com/invite/same1"],
    )

    assert len(invites) == 1


def test_several_distinct_invites_are_all_found() -> None:
    text = "Main: discord.gg/main1 — Night shift: discord.gg/night2"

    invites = extract_invites(text=text)

    assert {invite.code for invite in invites} == {"main1", "night2"}


def test_surrounding_text_travels_with_the_invite() -> None:
    """An invite alone says nothing; the words around it are the evidence."""
    text = (
        "Padding text. " * 20
        + "This is the Amazon fulfillment centre night shift server: "
        + "discord.gg/amazonfc — everyone welcome. "
        + "More padding. " * 20
    )

    invites = extract_invites(text=text, context_window=200)

    assert invites[0].context is not None
    assert "fulfillment centre night shift" in invites[0].context


def test_an_anchor_label_becomes_the_context() -> None:
    invites = extract_invites(
        links=["https://discord.gg/retailcrew"],
        link_text={"https://discord.gg/retailcrew": "Join the Retail Crew Discord"},
    )

    assert invites[0].context == "Join the Retail Crew Discord"


def test_the_original_form_is_kept_for_debugging() -> None:
    invites = extract_invites(text="see http://discord.com/invite/legacy9 now")

    assert invites[0].raw == "http://discord.com/invite/legacy9"
    assert invites[0].url == "https://discord.gg/legacy9"


def test_a_page_with_no_invites_yields_nothing() -> None:
    assert extract_invites(text="No communities here.", links=["https://example.test"]) == []


def test_empty_input_is_safe() -> None:
    assert extract_invites() == []


def test_the_first_occurrence_wins() -> None:
    """Earlier mentions carry better context than a footer repeat."""
    text = "Real context about warehouse staff: discord.gg/dup1. " + "filler " * 100
    invites = extract_invites(
        text=text,
        links=["https://discord.gg/dup1"],
        link_text={"https://discord.gg/dup1": "Footer"},
    )

    assert len(invites) == 1
    assert invites[0].context is not None
    assert "warehouse staff" in invites[0].context


def test_extraction_returns_the_documented_type() -> None:
    invites = extract_invites(text="discord.gg/typed1")

    assert isinstance(invites[0], ExtractedInvite)


def test_discord_me_is_not_an_invite_host() -> None:
    """discord.me is a listing site, and its paths are its own page slugs.

    Reading them as invite codes rewrites discord.me/cna to discord.gg/cna,
    which points either at an unrelated community holding that vanity code or
    at nothing. One crawl of a single discord.me listing page invented thirteen
    servers out of that site's own navigation before this was fixed.
    """
    assert parse_invite_code("https://discord.me/cna") is None
    assert normalise_invite_url("https://discord.me/cna") is None
    assert extract_invites(links=["https://discord.me/cna"]) == []


@pytest.mark.parametrize(
    "href",
    [
        "https://discord.me/tos",
        "https://discord.me/bots",
        "https://discord.me/nsfw-guidelines",
        "https://discord.me/servers/tag/ccna",
    ],
)
def test_a_listing_site_navigation_link_yields_no_invite(href: str) -> None:
    assert extract_invites(links=[href]) == []


def test_discord_own_terms_path_is_not_a_community() -> None:
    """discord.gg/tos resolves to a real server, which is the trap.

    It is linked from pages that mention Discord's terms, so it arrives looking
    like a discovery rather than like a footer.
    """
    assert parse_invite_code("https://discord.gg/tos") is None
