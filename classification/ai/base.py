"""The interface every AI classifier implements.

The verdict shape is the important part. It is designed so the classifier can
say "I do not know", which most of the time is the truthful answer: a Discord
invite's public metadata is often a name and nothing else, and forcing a
yes/no on fifteen words manufactures confidence that is not there.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Relevance(StrEnum):
    """The classifier's verdict.

    ``INSUFFICIENT_EVIDENCE`` is not a failure. Most invite metadata is a
    community name and little else; a classifier that must answer yes or no on
    that will answer confidently and often wrongly. Abstaining routes the
    candidate to human review instead, where it belongs.
    """

    RELEVANT = "relevant"
    NOT_RELEVANT = "not_relevant"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True, slots=True)
class ClassificationRequest:
    """Everything known about a candidate community.

    Assembled from the invite metadata and the page that mentioned it. The
    surrounding page text usually carries more signal than the invite itself.
    """

    server_name: str | None = None
    description: str | None = None
    #: Title of the page the invite was found on.
    source_title: str | None = None
    source_snippet: str | None = None
    #: Text surrounding the invite on that page.
    context: str | None = None
    #: The search query that led here.
    query: str | None = None
    #: The occupation being searched for, so the model judges against a target.
    target_occupation: str | None = None
    target_country: str | None = None
    member_count: int | None = None

    def has_evidence(self) -> bool:
        """Whether there is anything worth spending a classification on.

        A candidate with only a name and nothing else is not worth an API call:
        the model would be guessing, and a guess dressed as a verdict is worse
        than an abstention.
        """
        substantive = [
            self.description,
            self.source_title,
            self.source_snippet,
            self.context,
        ]
        return any(part and part.strip() for part in substantive)


@dataclass(frozen=True, slots=True)
class ClassificationVerdict:
    """What the classifier concluded."""

    relevance: Relevance
    #: 0-100. The classifier's own relevance score, stored separately from the
    #: keyword score so the final score can be recomputed later.
    score: int = 0
    #: 0.0-1.0, the model's stated confidence in its own verdict.
    confidence: float = 0.0
    occupations: tuple[str, ...] = field(default_factory=tuple)
    industry: str | None = None
    country: str | None = None
    language: str | None = None
    #: Why the model decided what it did, shown on the server detail page.
    reason: str | None = None

    #: Which model answered, kept so a prompt or model change can be evaluated
    #: against what was decided before it.
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    #: Set when no call was made, and why.
    skipped_reason: str | None = None
    #: The provider's verbatim structured response.
    raw: dict[str, Any] | None = None

    @property
    def was_classified(self) -> bool:
        return self.skipped_reason is None

    @property
    def is_positive(self) -> bool:
        return self.relevance is Relevance.RELEVANT

    @classmethod
    def skipped(cls, reason: str) -> ClassificationVerdict:
        """A verdict recording that no call was made.

        Kept distinct from a negative verdict: "we did not ask" and "the model
        said no" are different facts, and conflating them makes it impossible
        to tell an unclassified backlog from a rejected one.
        """
        return cls(
            relevance=Relevance.INSUFFICIENT_EVIDENCE,
            score=0,
            confidence=0.0,
            skipped_reason=reason,
        )


class AIClassifier(abc.ABC):
    """Decides whether a discovered community matches a target occupation."""

    #: Stable identifier used in configuration, logs, and stored results.
    name: str

    @property
    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Whether this classifier has credentials to run."""

    @property
    @abc.abstractmethod
    def model(self) -> str:
        """The model identifier recorded against each verdict."""

    @abc.abstractmethod
    async def classify(self, request: ClassificationRequest) -> ClassificationVerdict:
        """Classify one candidate.

        Implementations must not raise for an ordinary negative outcome — a
        model that says "not relevant" is a successful classification. They
        raise ClassifierError subclasses only when the call itself failed.
        """

    async def classify_many(
        self, requests: list[ClassificationRequest]
    ) -> list[ClassificationVerdict]:
        """Classify a batch.

        The default runs them one at a time. A provider with a batch endpoint
        should override this: classification is not latency-sensitive, and
        batch pricing is typically half.
        """
        return [await self.classify(request) for request in requests]

    async def close(self) -> None:
        """Release any held resources. Safe to call more than once."""
        return None
