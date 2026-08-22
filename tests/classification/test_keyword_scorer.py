"""Deterministic relevance scoring.

The rubric is calibrated here, not in production. These tests pin what each
band is supposed to mean, so a weight change that quietly reclassifies every
server fails rather than ships.
"""

from __future__ import annotations

import pytest

from backend.core.enums import KeywordType, RelevanceBand, relevance_band
from classification.keyword_scorer import (
    NEGATIVE_CAP,
    WEIGHTS,
    score_candidate,
    terms_from_keywords,
)

OCCUPATION = {"warehouse worker", "warehouse workers", "fulfillment associate"}
RELATED = {"forklift", "fulfillment center", "distribution center", "logistics"}
COMPANY = {"amazon", "ups", "fedex"}
GEOGRAPHIC = {"united states", "usa", "texas"}


def _score(name: str, description: str = "", query: str | None = None) -> int:
    return score_candidate(
        server_name=name,
        description=description,
        query=query,
        occupation_terms=OCCUPATION,
        related_terms=RELATED,
        company_terms=COMPANY,
        geographic_terms=GEOGRAPHIC,
    ).score


# ---------------------------------------------------------------------------
# Calibration: what each band is supposed to mean
# ---------------------------------------------------------------------------


def test_a_clear_employer_community_scores_excellent() -> None:
    score = _score(
        "Amazon FC Night Shift",
        "Community for Amazon fulfillment center employees. Vent about shifts.",
        "Amazon warehouse workers discord",
    )

    assert relevance_band(score) is RelevanceBand.EXCELLENT


def test_a_clear_occupation_community_scores_strong() -> None:
    score = _score(
        "Warehouse Workers Hub",
        "A place for warehouse workers to talk about the job.",
        "warehouse worker discord",
    )

    assert relevance_band(score) in {RelevanceBand.STRONG, RelevanceBand.EXCELLENT}


def test_an_industry_news_page_is_not_a_worker_community() -> None:
    """It matches the vocabulary but is not a place workers gather."""
    score = _score(
        "Logistics News Daily",
        "Industry news about logistics and distribution centers.",
        "logistics discord",
    )

    assert relevance_band(score) is RelevanceBand.IRRELEVANT


def test_an_empty_candidate_scores_zero() -> None:
    assert score_candidate().score == 0
    assert score_candidate(server_name="", description="").score == 0


# ---------------------------------------------------------------------------
# Negative evidence — the difference between worker communities and games
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "description"),
    [
        (
            "Warehouse RP | Minecraft SMP",
            "Roleplay server with a warehouse map. PvP, loot, raids.",
        ),
        ("Anime Warehouse", "Anime and manga fandom community with a fanfic channel."),
        ("Free Nitro", "Giveaway bot, nitro giveaway, advertise your server here."),
        ("Crypto Signals", "Trading signals, forex, NFT drops."),
    ],
)
def test_communities_sharing_only_vocabulary_are_rejected(name: str, description: str) -> None:
    """ "Warehouse" is a map in several games; scoring only positives fills the
    results with communities that happen to share a noun."""
    score = _score(name, description, "warehouse discord")

    assert relevance_band(score) is RelevanceBand.IRRELEVANT


def test_negative_evidence_outweighs_incidental_matches() -> None:
    with_negatives = _score(
        "Warehouse Roleplay",
        "Minecraft roleplay server. Warehouse workers roleplay. PvP and loot.",
    )
    without = _score(
        "Warehouse Workers", "Warehouse workers talking about the job and shifts."
    )

    assert with_negatives < without


def test_the_negative_penalty_is_capped() -> None:
    """One unrelated community should not produce a wildly negative score."""
    result = score_candidate(
        server_name="Gaming",
        description=(
            "minecraft roblox fortnite gta valorant anime manga esports "
            "speedrun modpack pvp loot nsfw crypto nft forex"
        ),
    )

    penalty = next(signal for signal in result.signals if signal.negative)
    assert penalty.points == -NEGATIVE_CAP
    assert result.score == 0


# ---------------------------------------------------------------------------
# Co-occurrence
# ---------------------------------------------------------------------------


def test_co_occurring_evidence_beats_the_sum_of_its_parts() -> None:
    """Warehouse alone is ambiguous. Warehouse and shift work and Amazon is not."""
    occupation_only = score_candidate(
        server_name="Warehouse Workers", occupation_terms=OCCUPATION
    )
    combined = score_candidate(
        server_name="Warehouse Workers",
        description="Amazon employees talking about shifts.",
        occupation_terms=OCCUPATION,
        company_terms=COMPANY,
    )

    assert combined.score > occupation_only.score + WEIGHTS["company"]


def test_a_single_signal_earns_no_combination_bonus() -> None:
    result = score_candidate(server_name="Forklift", related_terms=RELATED)

    assert {signal.category for signal in result.signals} == {"related"}


def test_an_occupation_phrase_naming_workers_outranks_one_that_does_not() -> None:
    """The overlap between occupation and worker terms is deliberate."""
    naming_workers = score_candidate(
        server_name="Warehouse Workers", occupation_terms={"warehouse workers", "warehouse"}
    )
    not_naming_workers = score_candidate(
        server_name="Warehouse", occupation_terms={"warehouse workers", "warehouse"}
    )

    assert naming_workers.score > not_naming_workers.score


def test_employer_evidence_is_weighted_near_occupation_evidence() -> None:
    """Workforces organise around employers at least as much as job titles."""
    assert WEIGHTS["company"] >= WEIGHTS["related"]


# ---------------------------------------------------------------------------
# Explainability
# ---------------------------------------------------------------------------


def test_a_score_carries_the_terms_that_produced_it() -> None:
    """An operator who disagrees with a 72 must be able to see why."""
    result = score_candidate(
        server_name="Amazon Warehouse Workers",
        description="Employees only. Talk about shifts.",
        occupation_terms=OCCUPATION,
        company_terms=COMPANY,
    )

    assert result.signals
    occupation_signal = next(
        signal for signal in result.signals if signal.category == "occupation"
    )
    assert "warehouse workers" in occupation_signal.matched


def test_the_explanation_names_each_contributing_category() -> None:
    result = score_candidate(
        server_name="Amazon Warehouse Workers",
        description="Employees discussing shifts.",
        occupation_terms=OCCUPATION,
        company_terms=COMPANY,
    )

    explanation = result.explain()
    assert "occupation" in explanation
    assert "company" in explanation
    assert str(result.score) in explanation


def test_negative_terms_are_reported() -> None:
    result = score_candidate(server_name="Warehouse", description="Minecraft roleplay server.")

    assert "minecraft" in result.negative_terms


def test_an_unmatched_candidate_explains_itself_too() -> None:
    assert "no matching terms" in score_candidate(server_name="zzz").explain()


# ---------------------------------------------------------------------------
# Matching mechanics
# ---------------------------------------------------------------------------


def test_matching_is_case_insensitive() -> None:
    assert _score("WAREHOUSE WORKERS") == _score("warehouse workers")


def test_matching_respects_word_boundaries() -> None:
    """Without padding, "hr" matches inside "through"."""
    result = score_candidate(
        server_name="Walkthrough Guides", description="Through and through."
    )

    assert "worker" not in {signal.category for signal in result.signals}


def test_punctuation_does_not_prevent_a_match() -> None:
    assert _score("Warehouse-Workers!") > 0


def test_the_score_is_bounded() -> None:
    result = score_candidate(
        server_name="Amazon warehouse workers forklift fulfillment center usa",
        description="Employees, staff, shifts, union, community, discord, texas",
        query="amazon warehouse workers forklift usa texas",
        occupation_terms=OCCUPATION,
        related_terms=RELATED,
        company_terms=COMPANY,
        geographic_terms=GEOGRAPHIC,
    )

    assert 0 <= result.score <= 100


def test_context_from_the_page_contributes() -> None:
    """An invite alone says nothing; the page around it is the evidence."""
    without = score_candidate(server_name="Night Crew", occupation_terms=OCCUPATION).score
    with_context = score_candidate(
        server_name="Night Crew",
        context="This is the discord for warehouse workers at the Amazon facility.",
        occupation_terms=OCCUPATION,
        company_terms=COMPANY,
    ).score

    assert with_context > without


def test_query_echo_needs_substantive_words() -> None:
    """Every result of a Discord search contains "discord"; that is no signal."""
    result = score_candidate(server_name="Some Server", query="discord server community")

    assert "query_echo" not in {signal.category for signal in result.signals}


# ---------------------------------------------------------------------------
# Keyword bucketing
# ---------------------------------------------------------------------------


def test_stored_keywords_map_onto_scoring_buckets() -> None:
    buckets = terms_from_keywords(
        [
            ("warehouse worker", KeywordType.PRIMARY),
            ("forklift", KeywordType.RELATED),
            ("logistics", KeywordType.INDUSTRY),
            ("amazon", KeywordType.COMPANY),
            ("texas", KeywordType.GEOGRAPHIC),
        ]
    )

    assert buckets["occupation"] == {"warehouse worker"}
    assert buckets["related"] == {"forklift", "logistics"}
    assert buckets["company"] == {"amazon"}
    assert buckets["geographic"] == {"texas"}


def test_community_and_discord_keywords_are_excluded() -> None:
    """The scorer has its own lists; an occupation's copies would double-count."""
    buckets = terms_from_keywords(
        [
            ("community", KeywordType.COMMUNITY),
            ("discord", KeywordType.DISCORD),
        ]
    )

    assert all(not terms for terms in buckets.values())


def test_the_ai_gate_admits_plausible_candidates_and_rejects_noise() -> None:
    """The threshold that decides what costs money to classify."""
    from backend.core.config import Settings

    gate = Settings().ai_min_keyword_score

    plausible = _score(
        "Warehouse Workers Hub", "Warehouse workers talking about shifts.", "warehouse"
    )
    noise = _score("Anime Warehouse", "Anime and manga fandom.", "warehouse")

    assert plausible >= gate
    assert noise < gate
