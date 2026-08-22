"""Combining the scoring inputs into the final relevance score.

docs/CONVENTIONS.md section 7 defines three stored inputs and one derived
score. This module is that one documented function, and it is the only place
the combination happens.

Keeping the inputs and deriving the result — rather than storing a single
number computed at discovery time — is what makes the formula changeable. When
these weights are wrong, and they will be, the whole history can be re-scored
instead of being stuck with the judgement of whatever version was running that
week.
"""

from __future__ import annotations

from classification.ai.base import Relevance

#: How much each input contributes when the AI has answered.
#:
#: The classifier is weighted more heavily than keyword matching because it
#: reads meaning rather than counting words — it is what separates a warehouse
#: workers' community from a game containing a warehouse. Keyword scoring is
#: kept in the blend rather than discarded because it is reproducible and
#: catches cases the model is unsure about.
KEYWORD_WEIGHT = 0.35
AI_WEIGHT = 0.65

#: Ceiling applied when the model says "not relevant" but keyword evidence was
#: strong. The disagreement is preserved rather than resolved silently: the
#: record stays visible for review instead of vanishing, but it does not sit
#: among the confident matches.
CONTRADICTED_CEILING = 45

#: Ceiling applied when the model abstained. It saw the evidence and declined
#: to judge, which is not the same as endorsement — the candidate should reach
#: a human, not the top of the list.
ABSTAINED_CEILING = 65


def derive_relevance_score(
    *,
    keyword_score: float,
    ai_relevance_score: float | None = None,
    ai_confidence: float | None = None,
    ai_relevance: Relevance | None = None,
) -> int:
    """Combine the stored inputs into the final 0-100 relevance score.

    With no AI verdict the keyword score stands on its own — an installation
    without a configured provider still ranks its results sensibly.

    When the AI has answered, the two scores are blended in proportion to the
    model's own confidence: a confident verdict moves the score a long way, an
    unconfident one barely moves it. That is deliberate. A model that says
    "relevant, confidence 0.2" has told us something much weaker than one
    saying "relevant, confidence 0.95", and averaging them equally would throw
    that away.
    """
    keyword = _clamp(keyword_score)

    if ai_relevance_score is None or ai_relevance is None:
        return round(keyword)

    ai_score = _clamp(ai_relevance_score)
    confidence = min(1.0, max(0.0, ai_confidence if ai_confidence is not None else 0.5))

    # An unconfident verdict should not overrule deterministic evidence, so the
    # AI's share of the blend scales with how sure it says it is.
    ai_share = AI_WEIGHT * confidence
    keyword_share = 1.0 - ai_share
    blended = keyword * keyword_share + ai_score * ai_share

    if ai_relevance is Relevance.NOT_RELEVANT:
        # Keep the disagreement visible but out of the confident matches.
        return round(min(blended, CONTRADICTED_CEILING))

    if ai_relevance is Relevance.INSUFFICIENT_EVIDENCE:
        return round(min(blended, ABSTAINED_CEILING))

    return round(_clamp(blended))


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))
