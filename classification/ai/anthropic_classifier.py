"""Classification with Claude.

Three choices are worth explaining:

* **Structured outputs, not prompt-and-parse.** The response is constrained to
  the schema at the API layer, so a malformed answer is impossible rather than
  merely unlikely. That removes the whole class of "the model wrote prose around
  the JSON" failures, and with it the retry-and-repair code they require.
* **Prompt caching.** The system prompt and rubric are identical on every call
  and sit ahead of the per-candidate content, so they are cached rather than
  re-billed thousands of times.
* **A small fast model by default.** This is short-text classification over a
  few hundred words. The setting exists so that remains a deployment decision.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import anthropic

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from classification.ai.base import (
    AIClassifier,
    ClassificationRequest,
    ClassificationVerdict,
    Relevance,
)
from classification.ai.errors import (
    ClassifierAuthError,
    ClassifierBudgetExceeded,
    ClassifierRateLimited,
    ClassifierUnavailable,
)
from classification.ai.prompts import (
    OUTPUT_SCHEMA,
    SYSTEM_PROMPT,
    build_user_content,
)
from sources.quota import DailyQuota

logger = get_logger(__name__)


class AnthropicClassifier(AIClassifier):
    """Classifies candidate communities using the Anthropic API."""

    name = "anthropic"

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.quota = DailyQuota(limit=self.settings.ai_daily_limit)
        self._client = client
        self._owns_client = client is None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.anthropic_api_key)

    @property
    def model(self) -> str:
        return self.settings.anthropic_model

    def _api(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            self._client = anthropic.AsyncAnthropic(
                api_key=self.settings.anthropic_api_key,
                timeout=float(self.settings.ai_timeout_seconds),
                max_retries=self.settings.ai_max_retries,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.close()
            self._client = None
        return None

    async def classify(self, request: ClassificationRequest) -> ClassificationVerdict:
        """Classify one candidate.

        Returns a skipped verdict rather than raising when there is nothing
        worth asking about or the budget is spent — those are outcomes a
        pipeline records, not errors it recovers from.
        """
        if not self.is_configured:
            return ClassificationVerdict.skipped("ANTHROPIC_API_KEY is not set")

        if not request.has_evidence():
            # A name with no description and no page context is not worth a
            # call: the model would be guessing, and a guess dressed as a
            # verdict is worse than an abstention.
            return ClassificationVerdict.skipped("Not enough public information to classify")

        if self.quota.would_exceed():
            raise ClassifierBudgetExceeded(
                f"Daily limit of {self.quota.limit} classifications reached.",
                provider=self.name,
            )

        try:
            response = await self._api().messages.create(
                model=self.model,
                max_tokens=self.settings.ai_max_output_tokens,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        # The rubric is identical on every call and sits ahead
                        # of the per-candidate content, so it is cached rather
                        # than re-billed thousands of times.
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": build_user_content(request)}],
                output_config={
                    "format": {
                        "type": "json_schema",
                        "schema": OUTPUT_SCHEMA,
                    }
                },
            )
        except anthropic.AuthenticationError as error:
            raise ClassifierAuthError(
                "Anthropic rejected the API key.", provider=self.name
            ) from error
        except anthropic.RateLimitError as error:
            raise ClassifierRateLimited(
                "Anthropic rate limit reached.",
                provider=self.name,
                retry_after=_retry_after(error),
            ) from error
        except anthropic.APIStatusError as error:
            raise ClassifierUnavailable(
                f"Anthropic returned {error.status_code}.", provider=self.name
            ) from error
        except anthropic.APIConnectionError as error:
            raise ClassifierUnavailable(
                "Could not reach Anthropic.", provider=self.name
            ) from error

        self.quota.consume()
        return self._to_verdict(response)

    def _to_verdict(self, response: Any) -> ClassificationVerdict:
        """Convert an API response into a verdict.

        The schema is enforced by the API, so this reads known fields rather
        than defending against arbitrary shapes — but it still degrades to an
        abstention rather than raising if a field is somehow missing, because a
        classifier failure must not take down a discovery job.
        """
        text = _first_text(response)
        if not text:
            return ClassificationVerdict.skipped("Model returned no content")

        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            logger.warning(
                "Classifier response was not valid JSON despite the schema",
                extra={"model": self.model},
            )
            return ClassificationVerdict.skipped("Model response could not be read")

        if not isinstance(payload, dict):
            return ClassificationVerdict.skipped("Model response was not an object")

        usage = getattr(response, "usage", None)

        try:
            relevance = Relevance(payload.get("relevance", ""))
        except ValueError:
            relevance = Relevance.INSUFFICIENT_EVIDENCE

        occupations = payload.get("occupations") or []
        if not isinstance(occupations, list):
            occupations = []

        return ClassificationVerdict(
            relevance=relevance,
            score=_clamp_int(payload.get("score"), 0, 100),
            confidence=_clamp_float(payload.get("confidence"), 0.0, 1.0),
            occupations=tuple(str(entry) for entry in occupations if entry),
            industry=_optional_str(payload.get("industry")),
            country=_optional_str(payload.get("country")),
            language=_optional_str(payload.get("language")),
            reason=_optional_str(payload.get("reason")),
            model=self.model,
            prompt_tokens=getattr(usage, "input_tokens", None),
            completion_tokens=getattr(usage, "output_tokens", None),
            raw=payload,
        )


def _first_text(response: Any) -> str | None:
    """Pull the text out of a response's content blocks."""
    content = getattr(response, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            return text
    return None


def _clamp_int(value: Any, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return low


def _clamp_float(value: Any, low: float, high: float) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return low


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _retry_after(error: anthropic.RateLimitError) -> timedelta | None:
    """Read the provider's retry instruction, when it gave one."""
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None

    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return timedelta(seconds=max(1.0, float(raw)))
    except (TypeError, ValueError):
        return None
