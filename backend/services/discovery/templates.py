"""Search query templates.

A template turns keyword data into a query string. Each declares which slots it
needs, so the generator only expands templates it can actually fill, and carries
a weight expressing how productive that shape of query is expected to be.

The templates here come from the specification (sections 7 and 9). They are
data rather than code so an operator can retire an unproductive shape without a
release — which matters, because which shapes work is an empirical question
this system is partly built to answer (use case UC-46).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from backend.core.enums import SourceType


class Slot(StrEnum):
    """A placeholder a template can require."""

    OCCUPATION = "occupation"
    KEYWORD = "keyword"
    COMPANY = "company"
    INDUSTRY = "industry"
    COMMUNITY = "community"
    COUNTRY = "country"
    CITY = "city"


@dataclass(frozen=True, slots=True)
class QueryTemplate:
    """One query shape."""

    #: Format string using the slot names, e.g. '"{occupation}" discord'.
    pattern: str
    #: Slots that must be supplied for this template to be usable.
    slots: frozenset[Slot]
    #: Relative productivity, 1-10. Scales the priority of generated queries.
    weight: int
    #: Short label used in the queries admin so a shape can be recognised.
    label: str
    #: Recorded when a template is disabled by default, and why.
    caveat: str | None = None
    enabled: bool = True
    tags: frozenset[str] = field(default_factory=frozenset)

    def render(self, values: dict[Slot, str]) -> str | None:
        """Fill the template, or return None when a required slot is missing."""
        if not self.slots.issubset(values.keys()):
            return None
        return self.pattern.format(**{slot.value: values[slot] for slot in self.slots})


# ---------------------------------------------------------------------------
# The library
# ---------------------------------------------------------------------------

TEMPLATES: tuple[QueryTemplate, ...] = (
    # --- Direct occupation searches: the highest-yield shape ---
    QueryTemplate(
        pattern='"{occupation}" discord',
        slots=frozenset({Slot.OCCUPATION}),
        weight=10,
        label="occupation + discord",
    ),
    QueryTemplate(
        pattern='"{occupation}" discord server',
        slots=frozenset({Slot.OCCUPATION}),
        weight=9,
        label="occupation + discord server",
    ),
    QueryTemplate(
        pattern='"{occupation}" discord community',
        slots=frozenset({Slot.OCCUPATION}),
        weight=8,
        label="occupation + discord community",
    ),
    QueryTemplate(
        pattern='"{occupation}" "discord.gg"',
        slots=frozenset({Slot.OCCUPATION}),
        weight=9,
        label="occupation + invite domain",
    ),
    # --- Related and industry terms ---
    QueryTemplate(
        pattern='"{keyword}" discord',
        slots=frozenset({Slot.KEYWORD}),
        weight=7,
        label="keyword + discord",
    ),
    QueryTemplate(
        pattern='"{keyword}" workers discord',
        slots=frozenset({Slot.KEYWORD}),
        weight=6,
        label="keyword + workers + discord",
    ),
    QueryTemplate(
        pattern='"{industry}" workers discord',
        slots=frozenset({Slot.INDUSTRY}),
        weight=5,
        label="industry + workers + discord",
    ),
    # --- Employer communities: often the most productive route, because a
    #     workforce organises around its employer more than its job title ---
    QueryTemplate(
        pattern='"{company}" employees discord',
        slots=frozenset({Slot.COMPANY}),
        weight=9,
        label="company + employees + discord",
    ),
    QueryTemplate(
        pattern='"{company}" workers discord',
        slots=frozenset({Slot.COMPANY}),
        weight=8,
        label="company + workers + discord",
    ),
    QueryTemplate(
        pattern='"{company}" "{occupation}" discord',
        slots=frozenset({Slot.COMPANY, Slot.OCCUPATION}),
        weight=8,
        label="company + occupation + discord",
    ),
    # --- Reddit: invites are shared in posts and comments far more often than
    #     they are indexed on their own pages ---
    QueryTemplate(
        pattern='site:reddit.com "{occupation}" discord',
        slots=frozenset({Slot.OCCUPATION}),
        weight=9,
        label="reddit + occupation",
        tags=frozenset({"site-scoped"}),
    ),
    QueryTemplate(
        pattern='site:reddit.com "{company}" discord',
        slots=frozenset({Slot.COMPANY}),
        weight=8,
        label="reddit + company",
        tags=frozenset({"site-scoped"}),
    ),
    # --- Geographic qualification ---
    QueryTemplate(
        pattern='"{occupation}" "{country}" discord',
        slots=frozenset({Slot.OCCUPATION, Slot.COUNTRY}),
        weight=6,
        label="occupation + country",
    ),
    QueryTemplate(
        pattern='"{occupation}" "{city}" discord',
        slots=frozenset({Slot.OCCUPATION, Slot.CITY}),
        weight=4,
        label="occupation + city",
    ),
    # --- Community phrasing ---
    QueryTemplate(
        pattern='"{occupation}" {community} discord',
        slots=frozenset({Slot.OCCUPATION, Slot.COMMUNITY}),
        weight=5,
        label="occupation + community term",
    ),
    # --- Invite-page searches ---
    #
    # Disabled by default. Discord's invite pages are not meaningfully indexed
    # by search engines, so these shapes are expected to return close to
    # nothing while still consuming query budget. They are kept because that is
    # a testable claim rather than a certainty: enable them, compare their
    # measured yield against the others, and decide with evidence.
    QueryTemplate(
        pattern='site:discord.gg "{keyword}"',
        slots=frozenset({Slot.KEYWORD}),
        weight=3,
        label="invite domain + keyword",
        enabled=False,
        caveat=(
            "Discord invite pages are largely absent from search indexes, so "
            "this shape is expected to yield little. Enable it to measure "
            "rather than assume."
        ),
        tags=frozenset({"site-scoped", "experimental"}),
    ),
    QueryTemplate(
        pattern='site:discord.com/invite "{keyword}"',
        slots=frozenset({Slot.KEYWORD}),
        weight=3,
        label="invite path + keyword",
        enabled=False,
        caveat=("Same limitation as site:discord.gg — invite pages are largely unindexed."),
        tags=frozenset({"site-scoped", "experimental"}),
    ),
)


def enabled_templates() -> tuple[QueryTemplate, ...]:
    """Templates that run by default."""
    return tuple(template for template in TEMPLATES if template.enabled)


def templates_for(source_type: SourceType) -> tuple[QueryTemplate, ...]:
    """The templates that make sense for one source.

    A `site:` operator is a web-search feature. Sending `site:reddit.com "x"
    discord` to Reddit's own search asks it for posts containing the literal
    text "site:reddit.com", which returns nothing — so the site-scoped shapes
    are dropped for every source that is not a general search engine.
    """
    templates = enabled_templates()
    if source_type is SourceType.SEARCH_ENGINE:
        return templates
    return tuple(template for template in templates if "site-scoped" not in template.tags)
