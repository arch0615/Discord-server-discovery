"""Geographic inference (use case UC-24).

The specification names the failure mode explicitly: English must not be read
as the United States. Most of these tests are about what the module refuses to
conclude.
"""

from __future__ import annotations

import pytest

from classification.geography import MIN_CONFIDENCE, infer_country

# ---------------------------------------------------------------------------
# What it must not conclude
# ---------------------------------------------------------------------------


def test_english_text_alone_yields_no_country() -> None:
    """The specification's named failure mode."""
    result = infer_country(
        "Community for warehouse workers. We discuss shifts, pay, and management."
    )

    assert result.inferred is False
    assert result.country is None


def test_the_searched_country_alone_is_not_evidence() -> None:
    """Otherwise every search confirms its own premise, and a run for United
    States warehouse workers reports that everything it found was American."""
    result = infer_country("Community for warehouse workers.", query_country="United States")

    assert result.inferred is False


def test_an_employer_alone_is_not_enough() -> None:
    """Walmart operates in many countries; a mention narrows little."""
    result = infer_country("Walmart employees only. Talk about shifts.")

    assert result.inferred is False


def test_contradicting_signals_reduce_confidence() -> None:
    """A page naming both Manchester and Texas is genuinely ambiguous."""
    single = infer_country("Warehouse workers in Texas discussing shifts.")
    conflicting = infer_country("Warehouse workers in Manchester and Texas discussing shifts.")

    assert single.inferred is True
    assert conflicting.inferred is False
    assert (conflicting.confidence or 0) < (single.confidence or 0)


def test_no_signals_reports_why() -> None:
    result = infer_country("A community for people who work.")

    assert result.inferred is False
    assert result.reason is not None


def test_a_below_threshold_result_still_reports_its_best_guess() -> None:
    """An operator debugging a blank country column needs the near-miss."""
    result = infer_country("Walmart employees only.")

    assert result.country is None
    assert result.confidence is not None
    assert result.confidence < MIN_CONFIDENCE
    assert result.reason is not None


# ---------------------------------------------------------------------------
# What it should conclude
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Warehouse workers in Texas. Night shift crew.", "United States"),
        ("Retail staff in Ontario and Toronto.", "Canada"),
        ("Warehouse workers based in Queensland.", "Australia"),
        ("Staff at Tesco and Asda in the UK.", "United Kingdom"),
    ],
)
def test_a_region_or_multiple_signals_infer_a_country(text: str, expected: str) -> None:
    result = infer_country(text)

    assert result.country == expected
    assert result.confidence is not None
    assert result.confidence >= MIN_CONFIDENCE


def test_a_region_is_close_to_conclusive_on_its_own() -> None:
    """Ontario is in Canada; there is no ambiguity to resolve."""
    result = infer_country("Warehouse staff based in Ontario.")

    assert result.country == "Canada"


def test_accumulating_signals_raises_confidence() -> None:
    one = infer_country("Retail staff in Ontario.")
    several = infer_country("Retail staff in Ontario, Toronto and Vancouver, Canada.")

    assert (several.confidence or 0) > (one.confidence or 0)


def test_confidence_never_reaches_certainty() -> None:
    """This is inference from public text, not a fact from a registry."""
    result = infer_country(
        "Texas, California, New York, Chicago, Houston, USA, America, Walmart, Kroger"
    )

    assert result.confidence is not None
    assert result.confidence < 1.0


def test_the_supporting_evidence_is_reported() -> None:
    """An operator disagreeing with a country needs to see what caused it."""
    result = infer_country("Warehouse workers in Texas at a Kroger facility.")

    kinds = {item.kind for item in result.evidence}
    assert "region" in kinds
    assert all(item.country == result.country for item in result.evidence)


def test_the_searched_country_helps_when_corroborated() -> None:
    """It is counted, just never on its own."""
    without = infer_country("Warehouse workers in Houston.")
    with_query = infer_country("Warehouse workers in Houston.", query_country="United States")

    assert (with_query.confidence or 0) >= (without.confidence or 0)


def test_several_fields_are_combined() -> None:
    result = infer_country("Night Crew", "Warehouse staff", "Based in Ontario, Canada", None)

    assert result.country == "Canada"


def test_matching_is_case_insensitive() -> None:
    assert infer_country("WAREHOUSE WORKERS IN TEXAS").country == "United States"


def test_language_is_not_an_input() -> None:
    """Country inference takes no signal from what language a community uses."""
    import inspect

    from classification import geography

    signature = inspect.signature(geography.infer_country)
    assert "language" not in signature.parameters
