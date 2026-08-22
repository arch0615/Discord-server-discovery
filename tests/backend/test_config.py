"""Configuration behaviour."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.core.config import Settings


def test_cors_origins_are_split_and_trimmed() -> None:
    settings = Settings(backend_cors_origins="http://a.test, http://b.test ,, http://c.test")

    assert settings.cors_origins == ["http://a.test", "http://b.test", "http://c.test"]


def _production(**overrides: object) -> Settings:
    """Valid production settings.

    Production refuses to start without a real signing key and secure cookies,
    so any production-mode test has to supply them.
    """
    base: dict[str, object] = {
        "app_env": "production",
        "jwt_secret_key": "a" * 64,
        "auth_cookie_secure": True,
    }
    return Settings(**(base | overrides))


def test_docs_are_disabled_in_production() -> None:
    assert _production().docs_url is None
    assert _production().openapi_url is None
    assert Settings(app_env="development").docs_url == "/docs"


def test_log_level_is_normalised() -> None:
    assert Settings(log_level="debug").log_level == "DEBUG"


def test_invalid_log_level_is_rejected_at_construction() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="chatty")
