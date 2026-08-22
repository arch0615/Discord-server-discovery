"""Guards that the backend and frontend agree on the shared vocabulary.

The status strings live in two places by necessity — Python enums and a
TypeScript union. Nothing but a test stops them drifting apart, and drift here
is silent: the API returns a status the UI has no branch for, and the badge
renders blank.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.core.enums import (
    InviteStatus,
    JobStatus,
    KeywordType,
    RelevanceBand,
    ReviewStatus,
    SourceStatus,
)

DOMAIN_TS = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "domain.ts"


def _typescript_union(name: str) -> set[str]:
    """Extract the string literals of an exported TypeScript union type."""
    source = DOMAIN_TS.read_text(encoding="utf-8")
    match = re.search(rf"export type {name} =\s*(.*?);", source, re.DOTALL)
    if match is None:  # pragma: no cover - only hit when the file is restructured
        pytest.fail(f"Could not find `export type {name}` in {DOMAIN_TS}")
    return set(re.findall(r'"([^"]+)"', match.group(1)))


@pytest.mark.parametrize(
    ("python_enum", "typescript_name"),
    [
        (InviteStatus, "InviteStatus"),
        (ReviewStatus, "ReviewStatus"),
        (JobStatus, "JobStatus"),
        (SourceStatus, "SourceStatus"),
        (RelevanceBand, "RelevanceBand"),
    ],
)
def test_status_vocabularies_match_the_frontend(
    python_enum: type[InviteStatus], typescript_name: str
) -> None:
    python_values = {member.value for member in python_enum}

    assert python_values == _typescript_union(typescript_name), (
        f"{python_enum.__name__} and frontend {typescript_name} disagree. "
        "Update backend/core/enums.py and frontend/lib/domain.ts together."
    )


def test_keyword_types_match_the_frontend_api_types() -> None:
    """KeywordType lives in the frontend's API types rather than domain.ts."""
    types_ts = DOMAIN_TS.parent / "api" / "types.ts"
    source = types_ts.read_text(encoding="utf-8")
    match = re.search(r"export type KeywordType =\s*(.*?);", source, re.DOTALL)
    assert match is not None, "Could not find `export type KeywordType`"

    assert {member.value for member in KeywordType} == set(
        re.findall(r'"([^"]+)"', match.group(1))
    )


def test_relevance_thresholds_match_the_frontend() -> None:
    """The band boundaries are duplicated in frontend/lib/relevance.ts."""
    relevance_ts = DOMAIN_TS.parent / "relevance.ts"
    source = relevance_ts.read_text(encoding="utf-8")

    found = {
        band: int(minimum)
        for minimum, band in re.findall(r'min:\s*(\d+),\s*band:\s*"([a-z]+)"', source)
    }

    assert found == {
        "excellent": 90,
        "strong": 75,
        "possible": 60,
        "weak": 40,
        "irrelevant": 0,
    }
