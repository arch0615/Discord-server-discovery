"""Recognising a site that does not want to be read by a program.

These are the tests that keep the project's most important promise: a source
that challenges us is a source we stop reading.
"""

from __future__ import annotations

import httpx

from sources.directory.protections import (
    Protection,
    inspect,
    parse_content_signals,
)

# The shape Cloudflare actually serves, trimmed. Kept verbatim rather than
# paraphrased: a detector tested against a paraphrase proves nothing about the
# page it will meet.
CLOUDFLARE = """<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title>
<meta name="robots" content="noindex,nofollow"></head><body>
<div class="main-wrapper"><noscript><div class="h2"><span id="challenge-error-text">
Enable JavaScript and cookies to continue</span></div></noscript></div>
<script>window._cf_chl_opt = {cRay: 'a3033baabe54368c'};</script></body></html>"""

REAL_PAGE = """<!DOCTYPE html><html><head><title>Browse jobs Discord Servers</title></head>
<body><main><a href="/servers/warehouse-crew">Warehouse Crew</a></main>
<footer>Protected by Cloudflare. Read about challenges and captchas
in our help centre.</footer>
</body></html>"""


# ---------------------------------------------------------------------------
# Challenges
# ---------------------------------------------------------------------------


def test_a_cloudflare_interstitial_is_recognised() -> None:
    verdict = inspect(httpx.Response(403, text=CLOUDFLARE))

    assert verdict.protection is Protection.CHALLENGE
    assert verdict.blocked is True
    assert "does not work around challenges" in (verdict.detail or "")


def test_a_challenge_served_with_200_is_still_a_challenge() -> None:
    """Some are served as 200; a status code alone would miss them."""
    assert inspect(httpx.Response(200, text=CLOUDFLARE)).blocked is True


def test_a_real_page_mentioning_cloudflare_is_not_a_challenge() -> None:
    """Only the head of the body is scanned, so a footer cannot false-positive."""
    verdict = inspect(httpx.Response(200, text=REAL_PAGE))

    assert verdict.protection is Protection.NONE
    assert verdict.blocked is False


def test_a_plain_refusal_is_reported_separately_from_a_challenge() -> None:
    """A 403 with no challenge is a block list, not a puzzle to solve."""
    verdict = inspect(httpx.Response(403, text="<html><body>Forbidden</body></html>"))

    assert verdict.protection is Protection.FORBIDDEN
    assert verdict.blocked is True


def test_a_captcha_provider_is_recognised() -> None:
    body = '<div class="g-recaptcha" data-sitekey="x"></div>'
    assert inspect(httpx.Response(200, text=body)).protection is Protection.CHALLENGE


def test_an_undecodable_body_is_not_a_crash() -> None:
    response = httpx.Response(200, content=b"\xff\xfe\x00binary")
    assert inspect(response).protection is Protection.NONE


def test_an_ordinary_200_passes() -> None:
    response = httpx.Response(200, text="<html><body>hello</body></html>")
    assert inspect(response).blocked is False


# ---------------------------------------------------------------------------
# Content signals
# ---------------------------------------------------------------------------

#: Disboard's actual robots.txt line, as published.
DISBOARD_ROBOTS = """User-agent: *
Content-Signal: search=yes,ai-train=no,use=reference
Allow: /
"""


def test_a_published_signal_is_read() -> None:
    signals = parse_content_signals(DISBOARD_ROBOTS)

    assert signals.search is True
    assert signals.ai_train is False
    # Unmentioned, which the specification defines as neither granting nor
    # restricting — so it must not be read as a no.
    assert signals.ai_input is None


def test_an_unstated_signal_permits() -> None:
    """Absent is not a refusal; reading it as one would exclude most of the web."""
    signals = parse_content_signals("User-agent: *\nAllow: /\n")

    assert signals.permits_indexing is True
    assert signals.permits_ai_input is True


def test_search_no_stops_indexing() -> None:
    signals = parse_content_signals("Content-Signal: search=no\n")

    assert signals.permits_indexing is False


def test_ai_input_no_stops_the_classifier_but_not_discovery() -> None:
    """Keyword scoring is deterministic, so the community is still found and ranked."""
    signals = parse_content_signals("Content-Signal: search=yes,ai-input=no\n")

    assert signals.permits_indexing is True
    assert signals.permits_ai_input is False


def test_a_malformed_signal_line_does_not_crash() -> None:
    signals = parse_content_signals("Content-Signal: nonsense,,search,=yes\n")

    assert signals.search is None
    assert signals.permits_indexing is True


def test_the_directive_is_matched_case_insensitively() -> None:
    assert parse_content_signals("content-signal: SEARCH=NO\n").search is False


def test_no_robots_file_yields_no_signals() -> None:
    signals = parse_content_signals("")

    assert signals == parse_content_signals("# just a comment\n")
    assert signals.permits_indexing is True
