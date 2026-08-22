"""Deciding whether a discovered community is relevant.

Three stages, cheapest first (specification section 37):

1. **Invite detection** — is there a Discord community here at all?
2. **Keyword scoring** — deterministic, free, and run on everything.
3. **AI classification** — run only on what survives stage 2.

The ordering is not only about cost. Keyword scoring is reproducible and
explainable: when a server scores 72, the reason is a list of matched terms an
operator can read and argue with.
"""

from classification.keyword_scorer import (
    KeywordScore,
    ScoringSignal,
    score_candidate,
)

__all__ = ["KeywordScore", "ScoringSignal", "score_candidate"]
