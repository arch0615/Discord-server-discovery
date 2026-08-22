"""Choosing a classifier from configuration.

The pipeline asks for "the classifier" and gets whichever one is configured, so
switching providers is a settings change rather than a code change
(use case UC-57).
"""

from __future__ import annotations

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from classification.ai.base import AIClassifier
from classification.ai.null_classifier import NullClassifier

logger = get_logger(__name__)


def build_classifier(settings: Settings | None = None) -> AIClassifier:
    """Return the configured classifier.

    Falls back to abstaining rather than raising when nothing is configured:
    an installation without an API key should still discover, score, and
    display communities, with the records saying plainly that no model has
    looked at them.
    """
    settings = settings or get_settings()
    provider = (settings.ai_provider or "").strip().lower()

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            logger.info("Anthropic selected but no API key is set; classification off")
            return NullClassifier("ANTHROPIC_API_KEY is not set")

        from classification.ai.anthropic_classifier import AnthropicClassifier

        return AnthropicClassifier(settings=settings)

    if provider == "openai":
        if not settings.openai_api_key:
            logger.info("OpenAI selected but no API key is set; classification off")
            return NullClassifier("OPENAI_API_KEY is not set")

        from classification.ai.openai_classifier import OpenAIClassifier

        return OpenAIClassifier(settings=settings)

    if provider in {"", "none", "off", "disabled"}:
        return NullClassifier("AI classification is disabled")

    logger.warning("Unknown AI provider configured", extra={"provider": provider})
    return NullClassifier(f"Unknown AI provider {provider!r}")
