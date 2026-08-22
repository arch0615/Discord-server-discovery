"""Deterministic relevance scoring from keyword evidence.

This produces ``keyword_score``: the 0-100 pre-AI score defined in
docs/CONVENTIONS.md section 7. It is stored alongside the AI's own score rather
than replaced by it, so the final relevance can be recomputed for the whole
history when the formula changes.

Two properties matter more than the exact weights:

* **Explainability.** Every score comes with the terms that produced it. When
  an operator disagrees with a 72, they can see precisely which words caused it
  and fix the keyword list rather than the code.
* **Negative evidence.** Occupation words are ambiguous. "Warehouse" is a map
  in several games, "server" is a waiter and a machine, "raid" is a workplace
  inspection and a game mode. Scoring only positives fills the results with
  gaming communities that happen to share a noun, so contradicting signals
  subtract.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.core.enums import KeywordType

# ---------------------------------------------------------------------------
# Weights
# ---------------------------------------------------------------------------
#
# These sum to 100 when every signal fires, so the score needs no rescaling and
# a reader can see what each piece of evidence is worth.

WEIGHTS: dict[str, int] = {
    "occupation": 35,  # The occupation itself, or one of its primary terms.
    "worker": 25,  # That this is about workers, not the industry.
    "company": 20,  # A named employer. Workforces organise around employers at
    #                 least as much as around job titles, so this is weighted
    #                 close to the occupation itself.
    "related": 15,  # Terms of the trade: forklift, fulfillment centre.
    "community": 5,  # That this is a community, not an article about one.
    "geographic": 5,  # Matches the target country or region.
    "query_echo": 5,  # Echoes the query that found it.
}

#: Signals that establish relevance on their own, as opposed to supporting it.
CORE_SIGNALS = ("occupation", "worker", "company", "related")

#: Bonus for the Nth core signal, cumulative from the second onward.
#:
#: Co-occurrence is much stronger evidence than the sum of its parts. A page
#: mentioning "warehouse" is weak — it could be a game map. A page mentioning
#: warehouse *and* shift work *and* Amazon is not ambiguous at all. Without
#: this, a genuinely excellent match scores in the "weak" band simply because
#: it lacks a geographic term.
COMBINATION_BONUS = {2: 10, 3: 15, 4: 20}

#: Penalty applied per distinct negative signal, capped by NEGATIVE_CAP.
NEGATIVE_WEIGHT = 12
NEGATIVE_CAP = 48

#: Terms that mean this is about work, in the employment sense. Without at
#: least one, "warehouse" is as likely to be a game map as a workplace.
#:
#: These deliberately overlap with occupation terms: "Warehouse Workers" fires
#: both the occupation signal and this one. That is not double-counting by
#: accident — an occupation phrase that itself names workers is stronger
#: evidence than one that does not, and "Warehouse Workers" should outrank
#: "Warehouse".
WORKER_TERMS: frozenset[str] = frozenset(
    {
        "worker",
        "workers",
        "employee",
        "employees",
        "staff",
        "coworker",
        "coworkers",
        "colleague",
        "colleagues",
        "shift",
        "shifts",
        "overtime",
        "payroll",
        "paycheck",
        "wage",
        "wages",
        "hourly",
        "union",
        "hr",
        "manager",
        "supervisor",
        "breakroom",
        "break room",
        "schedule",
        "scheduling",
        "clock in",
        "clocking in",
        "timeclock",
        "job",
        "jobs",
        "career",
        "careers",
        "hiring",
        "onboarding",
        "associate",
        "associates",
        "crew",
        "team member",
        "team members",
        "operator",
        "operators",
        "workplace",
        "work",
        "working",
        "night shift",
        "day shift",
        "warehouse job",
        "quit",
        "fired",
        "raise",
        "pto",
    }
)

#: Terms suggesting a place people gather rather than an article about them.
COMMUNITY_TERMS: frozenset[str] = frozenset(
    {
        "community",
        "server",
        "discord",
        "chat",
        "join us",
        "welcome",
        "members",
        "channel",
        "channels",
        "hangout",
        "vent",
        "venting",
        "advice",
        "support",
        "discussion",
    }
)

#: Signals that this is a gaming or fandom community that happens to share
#: vocabulary with a workplace. This list is the difference between a result set
#: of worker communities and one full of games that contain warehouses.
NEGATIVE_TERMS: frozenset[str] = frozenset(
    {
        "roleplay",
        "role play",
        "rp server",
        "minecraft",
        "roblox",
        "fortnite",
        "gta",
        "fivem",
        "rust",
        "valorant",
        "league of legends",
        "genshin",
        "anime",
        "manga",
        "fanfic",
        "fandom",
        "esports",
        "speedrun",
        "modpack",
        "smp",
        "pvp",
        "loot",
        "dungeon",
        "raid boss",
        "guild wars",
        "nsfw",
        "crypto",
        "nft",
        "trading signals",
        "forex",
        "giveaway bot",
        "nitro giveaway",
        "free nitro",
        "botlist",
        "bot list",
        "advertise your server",
        "server advertising",
    }
)

_WORD = re.compile(r"[a-z0-9']+")


@dataclass(frozen=True, slots=True)
class ScoringSignal:
    """One piece of evidence and what it contributed."""

    category: str
    #: The terms that fired, so a score can be argued with.
    matched: tuple[str, ...]
    points: int

    @property
    def negative(self) -> bool:
        return self.points < 0


@dataclass(frozen=True, slots=True)
class KeywordScore:
    """A deterministic relevance score with its reasoning."""

    score: int
    signals: tuple[ScoringSignal, ...] = field(default_factory=tuple)

    @property
    def matched_categories(self) -> set[str]:
        return {signal.category for signal in self.signals if not signal.negative}

    @property
    def negative_terms(self) -> tuple[str, ...]:
        return tuple(
            term for signal in self.signals if signal.negative for term in signal.matched
        )

    def explain(self) -> str:
        """A one-line summary, for logs and the server detail page."""
        if not self.signals:
            return f"Score {self.score}: no matching terms."

        parts = [
            f"{signal.category} {signal.points:+d} ({', '.join(signal.matched[:3])})"
            for signal in self.signals
        ]
        return f"Score {self.score}: " + "; ".join(parts)


def _normalise(text: str) -> str:
    """Lower-case with word boundaries preserved, for substring matching."""
    return " " + " ".join(_WORD.findall(text.lower())) + " "


def _find_terms(haystack: str, terms: set[str] | frozenset[str]) -> tuple[str, ...]:
    """Which of ``terms`` appear in the text, as whole words or phrases.

    Padded matching rather than a plain ``in``: without it, "hr" matches inside
    "through" and "job" inside "jobs" would be counted twice under different
    terms.
    """
    found = [term for term in terms if f" {term} " in haystack]
    return tuple(sorted(found))


def score_candidate(
    *,
    server_name: str | None = None,
    description: str | None = None,
    page_title: str | None = None,
    page_snippet: str | None = None,
    context: str | None = None,
    query: str | None = None,
    occupation_terms: set[str] | None = None,
    related_terms: set[str] | None = None,
    company_terms: set[str] | None = None,
    geographic_terms: set[str] | None = None,
) -> KeywordScore:
    """Score a candidate community from the text known about it.

    Every argument is optional because the evidence available varies: an invite
    that resolved has a name and description, one that has not been validated
    yet has only the page that mentioned it.
    """
    haystack = _normalise(
        " ".join(
            part
            for part in (
                server_name,
                description,
                page_title,
                page_snippet,
                context,
            )
            if part
        )
    )

    if haystack.strip() == "":
        return KeywordScore(score=0)

    signals: list[ScoringSignal] = []
    total = 0

    def add(category: str, matched: tuple[str, ...], weight: int) -> None:
        nonlocal total
        if matched:
            signals.append(ScoringSignal(category, matched, weight))
            total += weight

    add("occupation", _find_terms(haystack, occupation_terms or set()), WEIGHTS["occupation"])
    add("related", _find_terms(haystack, related_terms or set()), WEIGHTS["related"])
    add("worker", _find_terms(haystack, WORKER_TERMS), WEIGHTS["worker"])
    add("company", _find_terms(haystack, company_terms or set()), WEIGHTS["company"])
    add("community", _find_terms(haystack, COMMUNITY_TERMS), WEIGHTS["community"])
    add("geographic", _find_terms(haystack, geographic_terms or set()), WEIGHTS["geographic"])

    if query:
        # Words from the query that are not incidental. If the page echoes the
        # search that found it, it is more likely to be about that subject than
        # to have matched by accident.
        query_words = {
            word
            for word in _WORD.findall(query.lower())
            if len(word) > 3 and word not in {"discord", "server", "community"}
        }
        add("query_echo", _find_terms(haystack, query_words), WEIGHTS["query_echo"])

    core_hits = sum(
        1 for signal in signals if signal.category in CORE_SIGNALS and signal.points > 0
    )
    if core_hits >= 2:
        bonus = sum(COMBINATION_BONUS.get(n, 0) for n in range(2, core_hits + 1))
        signals.append(
            ScoringSignal(
                "combination",
                tuple(
                    signal.category for signal in signals if signal.category in CORE_SIGNALS
                ),
                bonus,
            )
        )
        total += bonus

    negatives = _find_terms(haystack, NEGATIVE_TERMS)
    if negatives:
        penalty = min(NEGATIVE_CAP, len(negatives) * NEGATIVE_WEIGHT)
        signals.append(ScoringSignal("unrelated", negatives, -penalty))
        total -= penalty

    return KeywordScore(score=max(0, min(100, total)), signals=tuple(signals))


def terms_from_keywords(keywords: list[tuple[str, KeywordType]]) -> dict[str, set[str]]:
    """Group stored keywords into the buckets the scorer expects.

    Community and Discord keywords are deliberately excluded: the scorer has its
    own general lists for those, and an occupation's copies would double-count
    the same evidence.
    """
    buckets: dict[str, set[str]] = {
        "occupation": set(),
        "related": set(),
        "company": set(),
        "geographic": set(),
    }

    for text, keyword_type in keywords:
        term = text.strip().lower()
        if not term:
            continue

        if keyword_type is KeywordType.PRIMARY:
            buckets["occupation"].add(term)
        elif keyword_type in {KeywordType.RELATED, KeywordType.INDUSTRY}:
            buckets["related"].add(term)
        elif keyword_type is KeywordType.COMPANY:
            buckets["company"].add(term)
        elif keyword_type is KeywordType.GEOGRAPHIC:
            buckets["geographic"].add(term)

    return buckets
