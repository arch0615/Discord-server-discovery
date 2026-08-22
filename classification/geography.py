"""Inferring which country a community is focused on (use case UC-24).

The specification is emphatic about the failure mode to avoid: English must not
be read as the United States (specification section 18). That rule shapes the
whole module — language is not an input here, and neither is the fact that a
search happened to be run in English.

Evidence is weighted by how much it actually establishes:

* A **state or province** name is close to conclusive. "Ontario" is in Canada;
  "Texas" is in the United States.
* An explicit **country name or code** is strong, though a passing mention is
  weaker than a repeated one.
* A **city** is good evidence but ambiguous — there is a Birmingham in England
  and one in Alabama — so it counts for less on its own.
* An **employer** is weak. Amazon operates nearly everywhere; a mention narrows
  nothing by itself, but combined with other signals it helps.
* The **search query's** target country is the weakest signal of all, because it
  is what was asked for rather than what was found. Treating it as evidence
  would confirm every search's own premise.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

#: Confidence contributed by each kind of evidence, before combination.
WEIGHTS = {
    "region": 0.55,  # State or province: nearly conclusive.
    "country": 0.45,  # Named country or code.
    "city": 0.25,  # Real evidence, but cities repeat across countries.
    "employer": 0.10,  # Narrows little alone.
    "query": 0.05,  # What was asked for, not what was found.
}

#: Below this the answer is not recorded. A country guessed at 30% still shows
#: up in a country filter, and a filtered export of "United States communities"
#: that is a third wrong is worse than a smaller correct one.
MIN_CONFIDENCE = 0.45

COUNTRY_NAMES: dict[str, tuple[str, ...]] = {
    "United States": (
        "united states",
        "usa",
        "u s a",
        "america",
        "american",
        "stateside",
    ),
    "United Kingdom": (
        "united kingdom",
        "uk",
        "britain",
        "british",
        "england",
        "scotland",
        "wales",
        "northern ireland",
    ),
    "Canada": ("canada", "canadian"),
    "Australia": ("australia", "australian", "aussie"),
    "Ireland": ("ireland", "irish"),
    "New Zealand": ("new zealand",),
    "Germany": ("germany", "deutschland", "german"),
    "France": ("france", "french"),
    "Spain": ("spain", "espana", "spanish"),
    "Mexico": ("mexico", "mexican"),
    "Philippines": ("philippines", "filipino", "pinoy"),
    "India": ("india", "indian"),
}


def _table(entries: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Invert a country-to-terms mapping into term-to-country lookup."""
    return {term: country for country, terms in entries.items() for term in terms}


#: States and provinces, which imply their country almost unambiguously.
REGIONS: dict[str, str] = _table(
    {
        "United States": (
            "alabama",
            "alaska",
            "arizona",
            "arkansas",
            "california",
            "colorado",
            "connecticut",
            "delaware",
            "florida",
            "georgia",
            "hawaii",
            "idaho",
            "illinois",
            "indiana",
            "iowa",
            "kansas",
            "kentucky",
            "louisiana",
            "maine",
            "maryland",
            "massachusetts",
            "michigan",
            "minnesota",
            "mississippi",
            "missouri",
            "montana",
            "nebraska",
            "nevada",
            "new hampshire",
            "new jersey",
            "new mexico",
            "new york",
            "north carolina",
            "north dakota",
            "ohio",
            "oklahoma",
            "oregon",
            "pennsylvania",
            "rhode island",
            "south carolina",
            "south dakota",
            "tennessee",
            "texas",
            "utah",
            "vermont",
            "virginia",
            "washington",
            "west virginia",
            "wisconsin",
            "wyoming",
        ),
        "Canada": (
            "ontario",
            "quebec",
            "british columbia",
            "alberta",
            "manitoba",
            "saskatchewan",
            "nova scotia",
            "new brunswick",
            "newfoundland",
        ),
        "Australia": (
            "new south wales",
            "queensland",
            "western australia",
            "south australia",
            "tasmania",
        ),
    }
)

#: Cities distinctive enough to be worth something. Deliberately excludes names
#: that repeat across countries without qualification.
CITIES: dict[str, str] = _table(
    {
        "United States": (
            "new york city",
            "nyc",
            "los angeles",
            "chicago",
            "houston",
            "phoenix",
            "philadelphia",
            "san antonio",
            "san diego",
            "dallas",
            "atlanta",
            "seattle",
            "denver",
            "detroit",
            "minneapolis",
            "las vegas",
            "miami",
            "nashville",
            "baltimore",
            "milwaukee",
        ),
        "United Kingdom": (
            "london",
            "manchester",
            "liverpool",
            "leeds",
            "glasgow",
            "edinburgh",
            "bristol",
            "sheffield",
            "newcastle",
            "cardiff",
        ),
        "Canada": ("toronto", "vancouver", "montreal", "calgary", "ottawa"),
        "Australia": ("sydney", "melbourne", "brisbane", "perth", "adelaide"),
    }
)

#: Employers whose presence is at least suggestive of a country. Weighted low
#: on purpose: most of these operate internationally.
EMPLOYERS: dict[str, str] = _table(
    {
        "United States": (
            "walmart",
            "kroger",
            "cvs",
            "walgreens",
            "home depot",
            "lowes",
            "publix",
            "wegmans",
            "usps",
        ),
        "United Kingdom": (
            "tesco",
            "sainsburys",
            "asda",
            "morrisons",
            "waitrose",
            "argos",
            "nhs",
        ),
        "Canada": ("loblaws", "shoppers drug mart", "canadian tire"),
        "Australia": ("woolworths", "coles", "bunnings"),
    }
)

_WORD = re.compile(r"[a-z][a-z' ]*")


@dataclass(frozen=True, slots=True)
class GeographicEvidence:
    """One signal and the country it points at."""

    kind: str
    term: str
    country: str
    weight: float


@dataclass(frozen=True, slots=True)
class CountryResult:
    """An inferred country, or an explicit absence of one."""

    country: str | None
    confidence: float | None
    evidence: tuple[GeographicEvidence, ...] = field(default_factory=tuple)
    reason: str | None = None

    @property
    def inferred(self) -> bool:
        return self.country is not None


def _normalise(text: str) -> str:
    return " " + " ".join(re.findall(r"[\w']+", text.lower())) + " "


def _matches(haystack: str, table: dict[str, str], kind: str) -> list[GeographicEvidence]:
    """Find table entries present in the text as whole phrases."""
    found: list[GeographicEvidence] = []
    for term, country in table.items():
        if f" {term} " in haystack:
            found.append(
                GeographicEvidence(kind=kind, term=term, country=country, weight=WEIGHTS[kind])
            )
    return found


def infer_country(
    *parts: str | None,
    query_country: str | None = None,
) -> CountryResult:
    """Infer the country a community is focused on.

    ``query_country`` is the country the search was targeting. It is counted,
    but at the lowest weight and never enough on its own — otherwise every
    search would confirm its own premise, and a discovery run for United States
    warehouse workers would report that every community it found was American.

    Language is deliberately not an input.
    """
    haystack = _normalise(" ".join(part for part in parts if part))

    evidence: list[GeographicEvidence] = []
    evidence += _matches(haystack, REGIONS, "region")
    evidence += _matches(haystack, CITIES, "city")
    evidence += _matches(haystack, EMPLOYERS, "employer")

    for country, aliases in COUNTRY_NAMES.items():
        for alias in aliases:
            if f" {alias} " in haystack:
                evidence.append(
                    GeographicEvidence("country", alias, country, WEIGHTS["country"])
                )
                break

    if query_country:
        evidence.append(
            GeographicEvidence("query", query_country.lower(), query_country, WEIGHTS["query"])
        )

    if not evidence:
        return CountryResult(None, None, (), "No geographic signals in the text")

    # Combine independent signals rather than summing them: two weak hints
    # should raise confidence without three of them reaching certainty.
    scores: dict[str, float] = defaultdict(float)
    for item in evidence:
        scores[item.country] = 1 - (1 - scores[item.country]) * (1 - item.weight)

    best_country, best_score = max(scores.items(), key=lambda pair: pair[1])

    # Contradicting evidence should reduce confidence, not be ignored. A page
    # mentioning both Texas and Manchester is genuinely ambiguous.
    rivals = [score for country, score in scores.items() if country != best_country]
    if rivals:
        best_score *= 1 - min(0.6, max(rivals))

    supporting = tuple(item for item in evidence if item.country == best_country)

    if best_score < MIN_CONFIDENCE:
        return CountryResult(
            country=None,
            confidence=round(best_score, 3),
            evidence=supporting,
            reason=(
                f"Best candidate {best_country} at {best_score:.0%} is below the "
                f"{MIN_CONFIDENCE:.0%} threshold"
            ),
        )

    return CountryResult(
        country=best_country,
        confidence=round(min(0.99, best_score), 3),
        evidence=supporting,
    )
