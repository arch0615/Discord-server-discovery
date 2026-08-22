"""Keyword schemas (use cases UC-06, UC-07)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, field_validator

from backend.core.enums import KeywordType
from backend.schemas.common import APIModel

KeywordText = Annotated[str, Field(min_length=1, max_length=160)]
Priority = Annotated[int, Field(ge=1, le=10, description="1 lowest, 10 highest")]

# A bulk paste is capped so one request cannot enqueue an unbounded write.
MAX_BULK_KEYWORDS = 500


class KeywordCreate(APIModel):
    """Payload for creating one keyword."""

    occupation_id: int = Field(gt=0)
    keyword: KeywordText
    keyword_type: KeywordType = KeywordType.PRIMARY
    priority: Priority = 5
    active: bool = True

    @field_validator("keyword")
    @classmethod
    def _normalise(cls, value: str) -> str:
        """Collapse whitespace and lowercase.

        Keywords are matched case-insensitively and feed query generation, so
        storing them normalised is what makes duplicate detection meaningful.
        """
        return " ".join(value.split()).lower()


class KeywordBulkCreate(APIModel):
    """Bulk paste, one keyword per line (use case UC-07)."""

    occupation_id: int = Field(gt=0)
    keywords: list[KeywordText] = Field(min_length=1, max_length=MAX_BULK_KEYWORDS)
    keyword_type: KeywordType = KeywordType.PRIMARY
    priority: Priority = 5

    @field_validator("keywords")
    @classmethod
    def _normalise_and_dedupe(cls, values: list[str]) -> list[str]:
        """Normalise each entry and drop exact duplicates, preserving order."""
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            normalised = " ".join(value.split()).lower()
            if normalised and normalised not in seen:
                seen.add(normalised)
                result.append(normalised)
        return result


class KeywordUpdate(APIModel):
    """Patch payload."""

    keyword: KeywordText | None = None
    keyword_type: KeywordType | None = None
    priority: Priority | None = None
    active: bool | None = None


class KeywordRead(APIModel):
    """Keyword as returned by the API."""

    id: int
    occupation_id: int
    occupation_name: str
    keyword: str
    keyword_type: KeywordType
    priority: int
    active: bool
    last_used_at: datetime | None
    created_at: datetime


class KeywordBulkResult(APIModel):
    """Outcome of a bulk insert."""

    created: int = Field(ge=0)
    skipped_duplicates: int = Field(ge=0)
    keywords: list[KeywordRead]
