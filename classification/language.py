"""Detecting the language a community operates in (use case UC-23).

Two rules shape this module:

* **Short text is not enough.** A community name is often three words, and a
  detector asked to name the language of "Warehouse Hub" will answer, plausibly
  and unreliably. Below a length floor the answer is ``None`` rather than a
  guess with a confidence attached.
* **Language is not location.** A community operating in English says nothing
  about which country it is in, and the specification is explicit that English
  must not be read as the United States (specification section 18). Country
  inference lives in its own module and does not take language as evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from lingua import Language, LanguageDetectorBuilder

from backend.core.logging import get_logger

logger = get_logger(__name__)

#: Languages the detector considers. A restricted set is markedly more accurate
#: on short text than the full list, and these cover the workforces in scope.
SUPPORTED_LANGUAGES = (
    Language.ENGLISH,
    Language.SPANISH,
    Language.PORTUGUESE,
    Language.FRENCH,
    Language.GERMAN,
    Language.ITALIAN,
    Language.DUTCH,
    Language.POLISH,
    Language.TAGALOG,
)

#: Below this many characters of real text, detection is guesswork.
MIN_TEXT_CHARS = 25

#: Below this confidence the answer is not worth recording.
MIN_CONFIDENCE = 0.55

#: Words that appear in every language's Discord communities and skew short
#: samples toward English.
_NOISE = re.compile(
    r"\b(discord|server|gg|https?|www|com|invite|join|click|nitro)\b", re.IGNORECASE
)
_NON_TEXT = re.compile(r"[^\w\s'\-áéíóúñüàèìòùâêîôûäöëïçãõşğıåæø]", re.UNICODE)


@dataclass(frozen=True, slots=True)
class LanguageResult:
    """A detected language, or an explicit absence of one."""

    language: str | None
    confidence: float | None
    reason: str | None = None

    @property
    def detected(self) -> bool:
        return self.language is not None


@lru_cache(maxsize=1)
def _detector() -> object:
    """Build the detector once. Construction loads models and is not cheap."""
    return LanguageDetectorBuilder.from_languages(*SUPPORTED_LANGUAGES).build()


def _clean(text: str) -> str:
    """Strip URLs, Discord vocabulary, and punctuation before detecting.

    Without this a Spanish community whose description ends in
    "join our discord server" drifts toward English on the strength of the
    boilerplate rather than the content.
    """
    without_urls = re.sub(r"https?://\S+|discord\.gg/\S+", " ", text)
    without_noise = _NOISE.sub(" ", without_urls)
    return " ".join(_NON_TEXT.sub(" ", without_noise).split())


def detect_language(*parts: str | None) -> LanguageResult:
    """Detect the language of a community from whatever text is known.

    Returns an explicit "unknown" rather than a low-confidence guess. A wrong
    language recorded with 0.4 confidence still shows up as a language in a
    filter, and an operator filtering for Spanish communities would rather see
    fewer results than wrong ones.
    """
    text = _clean(" ".join(part for part in parts if part))

    if len(text) < MIN_TEXT_CHARS:
        return LanguageResult(
            language=None,
            confidence=None,
            reason=f"Only {len(text)} characters of text; too short to detect",
        )

    try:
        values = _detector().compute_language_confidence_values(text)  # type: ignore[attr-defined]
    except Exception as error:  # Detection must never break a discovery job.
        logger.warning("Language detection failed", extra={"error_type": type(error).__name__})
        return LanguageResult(None, None, "Detection failed")

    if not values:
        return LanguageResult(None, None, "No candidate languages")

    best = values[0]
    confidence = float(best.value)

    if confidence < MIN_CONFIDENCE:
        return LanguageResult(
            language=None,
            confidence=round(confidence, 3),
            reason=(
                f"Best candidate {best.language.name.title()} at "
                f"{confidence:.0%} is below the {MIN_CONFIDENCE:.0%} threshold"
            ),
        )

    return LanguageResult(
        language=best.language.name.title(),
        confidence=round(confidence, 3),
        reason=None,
    )
