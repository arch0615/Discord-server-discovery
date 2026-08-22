"""Shared envelopes and base classes."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Page size is capped so a client cannot ask for the whole table in one request
# (use case UC-85).
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50

PageNumber = Annotated[int, Field(ge=1, description="1-indexed page number")]
PageSize = Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE, description="Rows per page")]


class APIModel(BaseModel):
    """Base for every schema.

    ``from_attributes`` lets a response model be built straight from an ORM
    object. ``extra="forbid"`` makes an unexpected field in a request body an
    error rather than a silently ignored typo.
    """

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class Page[T](APIModel):
    """Envelope returned by every list endpoint."""

    items: list[T]
    total: int = Field(ge=0, description="Total rows matching the filters")
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    pages: int = Field(ge=0, description="Total number of pages")

    @classmethod
    def build(cls, items: list[T], total: int, page: int, page_size: int) -> Page[T]:
        """Construct a page, deriving the page count from the total."""
        pages = (total + page_size - 1) // page_size if page_size else 0
        return cls(items=items, total=total, page=page, page_size=page_size, pages=pages)


class PaginationParams(APIModel):
    """Query parameters shared by every list endpoint."""

    page: PageNumber = 1
    page_size: PageSize = DEFAULT_PAGE_SIZE

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class ErrorResponse(APIModel):
    """The shape every error response takes."""

    detail: str
    code: str


class MessageResponse(APIModel):
    """Simple acknowledgement for actions with nothing else to return."""

    message: str
