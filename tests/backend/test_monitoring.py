"""Error monitoring, and above all what it refuses to send.

An error report is where personal data escapes by accident. These tests are the
ones that keep that from happening, so they are written against the shapes an
event actually takes rather than against a simplified stand-in.
"""

from __future__ import annotations

from backend.core.config import Settings
from backend.core.context import job_context, request_context
from backend.core.monitoring import REDACTED, before_send, configure_sentry, scrub

# ---------------------------------------------------------------------------
# It is optional
# ---------------------------------------------------------------------------


def test_nothing_is_initialised_without_a_dsn() -> None:
    """A self-hosted deployment must run without reporting anywhere."""
    assert configure_sentry(Settings(sentry_dsn=""), component="api") is False


# ---------------------------------------------------------------------------
# Scrubbing
# ---------------------------------------------------------------------------


def test_a_sensitive_field_is_redacted_by_name() -> None:
    event = {
        "request": {
            "headers": {
                "Authorization": "Bearer abc.def.ghi",
                "Cookie": "wfi_session=secret-value",
                "User-Agent": "discord-workforce-discovery/0.1",
            }
        }
    }

    headers = scrub(event)["request"]["headers"]

    assert headers["Authorization"] == REDACTED
    assert headers["Cookie"] == REDACTED
    # Not sensitive, and useful — it must survive.
    assert headers["User-Agent"] == "discord-workforce-discovery/0.1"


def test_field_names_match_however_they_are_spelled() -> None:
    scrubbed = scrub(
        {"apiKey": "k", "api_key": "k", "X-API-Key": "k", "BRAVE_SEARCH_API_KEY": "k"}
    )

    assert set(scrubbed.values()) == {REDACTED}


def test_an_email_in_a_message_is_redacted() -> None:
    """Operator accounts are keyed by email, and no field name protects one here."""
    event = {"message": "Authentication failed for admin@example.com"}

    assert "admin@example.com" not in scrub(event)["message"]
    assert "[email]" in scrub(event)["message"]


def test_a_credential_in_a_connection_string_is_redacted() -> None:
    event = {"message": "connect failed: postgresql://u:pw@h/db?password=hunter2"}

    scrubbed = scrub(event)["message"]

    assert "hunter2" not in scrubbed
    assert "password=[redacted]" in scrubbed


def test_a_bearer_token_in_a_message_is_redacted() -> None:
    event = {"message": "Reddit rejected Bearer eyJhbGci.OiJIUzI1.NiIsInR5"}

    assert "eyJhbGci" not in scrub(event)["message"]


def test_a_discord_invite_survives_scrubbing() -> None:
    """These are public and are the whole point of the application."""
    event = {"message": "Validated https://discord.gg/warehouse1"}

    assert "discord.gg/warehouse1" in scrub(event)["message"]


def test_nested_structures_are_scrubbed_throughout() -> None:
    event = {"extra": {"contexts": [{"session": "abc"}, {"safe": "keep"}]}}

    scrubbed = scrub(event)

    assert scrubbed["extra"]["contexts"][0]["session"] == REDACTED
    assert scrubbed["extra"]["contexts"][1]["safe"] == "keep"


def test_very_deep_structures_do_not_hang() -> None:
    """Reporting an error must never become the outage."""
    deep: dict[str, object] = {"value": "leaf"}
    for _ in range(400):
        deep = {"nested": deep}

    assert scrub(deep) is not None


def test_a_very_long_string_is_truncated() -> None:
    """Beyond a point it is a page body, not a message."""
    scrubbed = scrub({"message": "x" * 50_000})["message"]

    assert len(scrubbed) < 21_000
    assert scrubbed.endswith("[truncated]")


# ---------------------------------------------------------------------------
# before_send
# ---------------------------------------------------------------------------


def test_the_user_block_never_leaves() -> None:
    event = {"user": {"id": 4, "email": "admin@example.com", "ip_address": "1.2.3.4"}}

    assert "user" not in before_send(event, {})


def test_cookies_and_bodies_never_leave() -> None:
    event = {
        "request": {
            "cookies": {"wfi_session": "token"},
            "data": {"password": "hunter2"},
            "query_string": "password=hunter2&occupation=nurse",
            "url": "https://example.test/api/auth/login",
        }
    }

    request = before_send(event, {})["request"]

    assert "cookies" not in request
    assert "data" not in request
    assert request["query_string"] == ""
    # The path is not sensitive and is most of the value of the report.
    assert request["url"].endswith("/api/auth/login")


def test_the_correlation_ids_are_attached() -> None:
    """An exception that names its request can be matched to the log lines."""
    with request_context("req-abc"), job_context(7):
        event = before_send({"message": "boom"}, {})

    assert event["tags"]["request_id"] == "req-abc"
    assert event["tags"]["job_id"] == "7"


def test_existing_tags_are_kept() -> None:
    with job_context(3):
        event = before_send({"message": "boom", "tags": {"component": "worker"}}, {})

    assert event["tags"]["component"] == "worker"
    assert event["tags"]["job_id"] == "3"


def test_an_event_with_no_context_still_sends() -> None:
    """No correlation ids in scope is normal, not a reason to drop a report."""
    event = before_send({"message": "boom"}, {})

    assert event is not None
    assert event["message"] == "boom"
