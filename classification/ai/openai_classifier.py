"""Classification with OpenAI.

Present so the provider abstraction has a second implementation and switching
is genuinely a configuration change (use case UC-57). The prompt and the output
schema are shared with the Anthropic path, so the two are asked exactly the same
question.

The OpenAI SDK is not a dependency of this project: a deployment that uses
Anthropic should not install it. The import is deferred, and selecting this
provider without the package installed reports what to install rather than
failing at import time.
"""

from __future__ import annotations

import json
from typing import Any

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from classification.ai.base import (
    AIClassifier,
    ClassificationRequest,
    ClassificationVerdict,
    Relevance,
)
from classification.ai.errors import ClassifierBudgetExceeded, ClassifierUnavailable
from classification.ai.prompts import (
    OUTPUT_SCHEMA,
    SYSTEM_PROMPT,
    build_user_content,
)
from sources.quota import DailyQuota

logger = get_logger(__name__)


class OpenAIClassifier(AIClassifier):
    """Classifies candidate communities using the OpenAI API."""

    name = "openai"

    def __init__(self, *, settings: Settings | None = None, client: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self.quota = DailyQuota(limit=self.settings.ai_daily_limit)
        self._client = client
        self._owns_client = client is None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.openai_api_key)

    @property
    def model(self) -> str:
        return self.settings.openai_model

    def _api(self) -> Any:
        if self._client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError as error:  # pragma: no cover - optional dependency
                raise ClassifierUnavailable(
                    "The openai package is not installed. Run: uv add openai",
                    provider=self.name,
                ) from error

            self._client = AsyncOpenAI(
                api_key=self.settings.openai_api_key,
                timeout=float(self.settings.ai_timeout_seconds),
                max_retries=self.settings.ai_max_retries,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "close", None)
            if close is not None:
                await close()
            self._client = None
        return None

    async def classify(self, request: ClassificationRequest) -> ClassificationVerdict:
        if not self.is_configured:
            return ClassificationVerdict.skipped("OPENAI_API_KEY is not set")

        if not request.has_evidence():
            return ClassificationVerdict.skipped("Not enough public information to classify")

        if self.quota.would_exceed():
            raise ClassifierBudgetExceeded(
                f"Daily limit of {self.quota.limit} classifications reached.",
                provider=self.name,
            )

        try:
            response = await self._api().chat.completions.create(
                model=self.model,
                max_tokens=self.settings.ai_max_output_tokens,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_user_content(request)},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "community_classification",
                        "strict": True,
                        "schema": OUTPUT_SCHEMA,
                    },
                },
            )
        except ClassifierUnavailable:
            raise
        except Exception as error:  # Broad: the SDK is optional and untyped here.
            raise ClassifierUnavailable(
                f"OpenAI request failed ({type(error).__name__}).", provider=self.name
            ) from error

        self.quota.consume()
        return self._to_verdict(response)

    def _to_verdict(self, response: Any) -> ClassificationVerdict:
        choices = getattr(response, "choices", None) or []
        if not choices:
            return ClassificationVerdict.skipped("Model returned no content")

        text = getattr(getattr(choices[0], "message", None), "content", None)
        if not text:
            return ClassificationVerdict.skipped("Model returned no content")

        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return ClassificationVerdict.skipped("Model response could not be read")

        if not isinstance(payload, dict):
            return ClassificationVerdict.skipped("Model response was not an object")

        try:
            relevance = Relevance(payload.get("relevance", ""))
        except ValueError:
            relevance = Relevance.INSUFFICIENT_EVIDENCE

        occupations = payload.get("occupations") or []
        if not isinstance(occupations, list):
            occupations = []

        usage = getattr(response, "usage", None)

        return ClassificationVerdict(
            relevance=relevance,
            score=_clamp_int(payload.get("score")),
            confidence=_clamp_float(payload.get("confidence")),
            occupations=tuple(str(entry) for entry in occupations if entry),
            industry=_optional_str(payload.get("industry")),
            country=_optional_str(payload.get("country")),
            language=_optional_str(payload.get("language")),
            reason=_optional_str(payload.get("reason")),
            model=self.model,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            raw=payload,
        )


def _clamp_int(value: Any) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 0


def _clamp_float(value: Any) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
