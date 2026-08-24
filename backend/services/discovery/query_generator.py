"""Search query generation.

Turns an occupation and its keywords into a ranked, de-duplicated set of search
queries (use case UC-08).

Two properties matter more than raw volume:

* **Deduplication.** Several keyword combinations produce the same query text.
  Running it more than once spends quota to learn nothing (use case UC-75).
* **Ranking.** The query budget is finite, so the queries most likely to find
  relevant communities have to come first. Volume without ranking just burns
  the budget on the weakest shapes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.core.enums import KeywordType, SourceType
from backend.models.occupation import Keyword, Occupation
from backend.services.discovery.templates import (
    QueryTemplate,
    Slot,
    templates_for,
)

# Terms that qualify a query rather than carrying it. Combining every one with
# every occupation term multiplies the query count without adding much reach,
# so only the highest-priority few are used.
MAX_COMMUNITY_TERMS = 3
MAX_CITIES = 5

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class GeneratedQuery:
    """One query ready to be executed."""

    query: str
    #: Lower-cased, whitespace-collapsed form used for uniqueness.
    normalised: str
    #: 1-100. Higher runs first.
    priority: int
    source_type: SourceType
    #: Which template produced it, for performance reporting.
    template_label: str


def normalise_query(query: str) -> str:
    """Canonical form for comparing two queries.

    Case and spacing differences do not change what a search engine returns, so
    they must not create a second query record (use case UC-75).
    """
    return _WHITESPACE.sub(" ", query.strip()).lower()


def _bucket(keywords: list[Keyword]) -> dict[KeywordType, list[Keyword]]:
    """Group active keywords by type, highest priority first."""
    grouped: dict[KeywordType, list[Keyword]] = {}
    for keyword in keywords:
        if keyword.active:
            grouped.setdefault(keyword.keyword_type, []).append(keyword)

    for group in grouped.values():
        group.sort(key=lambda entry: (-entry.priority, entry.keyword))
    return grouped


def _score(template: QueryTemplate, keyword_priority: int) -> int:
    """Combine template productivity with keyword importance.

    Both are 1-10, so the product spans 1-100 and needs no rescaling. A strong
    template on a weak keyword and a weak template on a strong keyword land in
    the same middle band, which is the intent — neither alone is a good bet.
    """
    return max(1, min(100, template.weight * keyword_priority))


class QueryGenerator:
    """Expands templates over an occupation's keyword set."""

    def __init__(
        self,
        *,
        templates: tuple[QueryTemplate, ...] | None = None,
        source_type: SourceType = SourceType.SEARCH_ENGINE,
    ) -> None:
        # Templates default to the ones that suit this source: a site:
        # operator is meaningless outside a general search engine.
        self.templates = templates if templates is not None else templates_for(source_type)
        self.source_type = source_type

    def generate(
        self,
        occupation: Occupation,
        keywords: list[Keyword],
        *,
        country: str | None = None,
        cities: list[str] | None = None,
        limit: int | None = None,
    ) -> list[GeneratedQuery]:
        """Produce ranked, unique queries for one occupation.

        Returns at most ``limit`` queries, highest priority first.
        """
        grouped = _bucket(keywords)
        results: dict[str, GeneratedQuery] = {}

        def add(template: QueryTemplate, values: dict[Slot, str], priority: int) -> None:
            rendered = template.render(values)
            if rendered is None:
                return
            key = normalise_query(rendered)
            existing = results.get(key)
            # The same text can come from several combinations; keep the
            # highest priority rather than whichever arrived last.
            if existing is None or priority > existing.priority:
                results[key] = GeneratedQuery(
                    query=rendered,
                    normalised=key,
                    priority=priority,
                    source_type=self.source_type,
                    template_label=template.label,
                )

        # Occupation terms: the occupation's own name plus its primary keywords.
        occupation_terms: list[tuple[str, int]] = [(occupation.name.lower(), 10)]
        occupation_terms += [
            (keyword.keyword, keyword.priority)
            for keyword in grouped.get(KeywordType.PRIMARY, [])
        ]

        related = grouped.get(KeywordType.RELATED, [])
        companies = grouped.get(KeywordType.COMPANY, [])
        industries = grouped.get(KeywordType.INDUSTRY, [])
        community = grouped.get(KeywordType.COMMUNITY, [])[:MAX_COMMUNITY_TERMS]
        geographic = grouped.get(KeywordType.GEOGRAPHIC, [])

        # Cities come from the caller or from geographic keywords, capped so a
        # long list cannot swamp the budget with narrow variations.
        city_list = (cities or [entry.keyword for entry in geographic])[:MAX_CITIES]

        for template in self.templates:
            needs = template.slots

            # --- single-slot expansions ---
            if needs == {Slot.OCCUPATION}:
                for term, priority in occupation_terms:
                    add(template, {Slot.OCCUPATION: term}, _score(template, priority))

            elif needs == {Slot.KEYWORD}:
                for keyword in related:
                    add(
                        template,
                        {Slot.KEYWORD: keyword.keyword},
                        _score(template, keyword.priority),
                    )

            elif needs == {Slot.COMPANY}:
                for keyword in companies:
                    add(
                        template,
                        {Slot.COMPANY: keyword.keyword},
                        _score(template, keyword.priority),
                    )

            elif needs == {Slot.INDUSTRY}:
                for keyword in industries:
                    add(
                        template,
                        {Slot.INDUSTRY: keyword.keyword},
                        _score(template, keyword.priority),
                    )

            # --- combinations ---
            elif needs == {Slot.COMPANY, Slot.OCCUPATION}:
                for keyword in companies:
                    for term, priority in occupation_terms:
                        add(
                            template,
                            {Slot.COMPANY: keyword.keyword, Slot.OCCUPATION: term},
                            _score(template, min(keyword.priority, priority)),
                        )

            elif needs == {Slot.OCCUPATION, Slot.COUNTRY}:
                if country:
                    for term, priority in occupation_terms:
                        add(
                            template,
                            {Slot.OCCUPATION: term, Slot.COUNTRY: country},
                            _score(template, priority),
                        )

            elif needs == {Slot.OCCUPATION, Slot.CITY}:
                for city in city_list:
                    for term, priority in occupation_terms:
                        add(
                            template,
                            {Slot.OCCUPATION: term, Slot.CITY: city},
                            _score(template, priority),
                        )

            elif needs == {Slot.OCCUPATION, Slot.COMMUNITY}:
                for keyword in community:
                    for term, priority in occupation_terms:
                        add(
                            template,
                            {Slot.OCCUPATION: term, Slot.COMMUNITY: keyword.keyword},
                            _score(template, priority),
                        )

        ranked = sorted(
            results.values(),
            # Priority first; then the query text, so a given input always
            # produces the same ordering and a job is reproducible.
            key=lambda entry: (-entry.priority, entry.normalised),
        )
        return ranked[:limit] if limit is not None else ranked
