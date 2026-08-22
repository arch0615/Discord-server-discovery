"""A classifier that never calls anything.

Used when no provider is configured. Returning a clearly-marked abstention is
better than either crashing the pipeline or silently pretending everything is
irrelevant: discovery still runs, keyword scoring still ranks results, and the
records say plainly that no model has looked at them.
"""

from __future__ import annotations

from classification.ai.base import AIClassifier, ClassificationRequest, ClassificationVerdict


class NullClassifier(AIClassifier):
    """Abstains from every judgement."""

    name = "none"

    def __init__(self, reason: str = "No AI provider configured") -> None:
        self.reason = reason

    @property
    def is_configured(self) -> bool:
        return False

    @property
    def model(self) -> str:
        return "none"

    async def classify(self, request: ClassificationRequest) -> ClassificationVerdict:
        del request
        return ClassificationVerdict.skipped(self.reason)
