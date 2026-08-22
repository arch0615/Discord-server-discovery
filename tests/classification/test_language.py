"""Language detection (use case UC-23).

The property under test is restraint. A detector asked to name the language of
a three-word server name will answer, plausibly and unreliably, and a wrong
language recorded at 0.4 confidence still appears in a filter.
"""

from __future__ import annotations

import pytest

from classification.language import (
    MIN_CONFIDENCE,
    MIN_TEXT_CHARS,
    detect_language,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Community for warehouse workers at Amazon fulfillment centers in the US",
            "English",
        ),
        (
            "Comunidad para trabajadores de almacen y logistica. Hablamos de turnos.",
            "Spanish",
        ),
        (
            "Communaute pour les employes d entrepot. Parlons des horaires de travail.",
            "French",
        ),
        (
            "Gemeinschaft fuer Lagerarbeiter. Wir sprechen ueber Schichten und Loehne.",
            "German",
        ),
        (
            "Comunidade para trabalhadores de armazem. Falamos sobre turnos e salarios.",
            "Portuguese",
        ),
    ],
)
def test_a_real_description_is_detected(text: str, expected: str) -> None:
    result = detect_language(text)

    assert result.language == expected
    assert result.confidence is not None
    assert result.confidence >= MIN_CONFIDENCE


# ---------------------------------------------------------------------------
# Restraint
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["Warehouse Hub", "Night Crew", "CNA", ""])
def test_short_text_yields_no_language(text: str) -> None:
    """A detector will happily name the language of three words."""
    result = detect_language(text)

    assert result.detected is False
    assert result.language is None
    assert result.reason is not None


def test_discord_boilerplate_alone_yields_nothing() -> None:
    """Otherwise every community looks English on the strength of "join our
    discord server"."""
    result = detect_language("join our discord server https://discord.gg/abc123")

    assert result.detected is False


def test_boilerplate_does_not_skew_a_real_description() -> None:
    """A Spanish community ending in English boilerplate is still Spanish."""
    result = detect_language(
        "Comunidad para trabajadores de almacen y logistica. Hablamos de turnos "
        "y sueldos. Join our discord server at https://discord.gg/abc"
    )

    assert result.language == "Spanish"


def test_an_unknown_result_still_reports_what_it_saw() -> None:
    """An operator debugging a blank language column needs the reason."""
    result = detect_language("Hub")

    assert result.reason is not None
    assert str(MIN_TEXT_CHARS) in result.reason or "too short" in result.reason


def test_detection_never_raises_on_odd_input() -> None:
    for text in ["\x00\x01\x02", "🏭🏭🏭🏭🏭🏭🏭🏭🏭🏭", "123456789012345678901234567890"]:
        assert detect_language(text).detected in {True, False}


def test_several_fields_are_combined() -> None:
    """Name plus description is often enough where either alone is not."""
    name_only = detect_language("Trabajadores")
    combined = detect_language(
        "Trabajadores", "Comunidad para trabajadores de almacen y logistica."
    )

    assert name_only.detected is False
    assert combined.language == "Spanish"


def test_none_values_are_ignored() -> None:
    result = detect_language(None, "Comunidad para trabajadores de almacen y logistica.", None)

    assert result.language == "Spanish"


# ---------------------------------------------------------------------------
# Language is not location (specification section 18)
# ---------------------------------------------------------------------------


def test_detecting_english_says_nothing_about_a_country() -> None:
    """The result carries a language and nothing else, by construction."""
    result = detect_language(
        "Community for warehouse workers discussing shifts and pay rates."
    )

    assert result.language == "English"
    assert not hasattr(result, "country")
