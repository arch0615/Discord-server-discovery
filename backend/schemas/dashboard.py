"""Dashboard aggregate schemas (use case UC-02)."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from backend.schemas.common import APIModel


class DashboardStats(APIModel):
    """Headline counters."""

    total_servers: int = Field(ge=0)
    valid_invites: int = Field(ge=0)
    expired_invites: int = Field(ge=0)
    high_relevance_servers: int = Field(ge=0, description="Servers scoring 75 or above")
    servers_found_today: int = Field(ge=0)
    servers_found_this_week: int = Field(ge=0)
    running_jobs: int = Field(ge=0)
    failed_jobs: int = Field(ge=0)
    countries: int = Field(ge=0)
    languages: int = Field(ge=0)


class TimeSeriesPoint(APIModel):
    """One point in a daily series."""

    date: date
    value: int = Field(ge=0)


class CategoryCount(APIModel):
    """One slice of a categorical breakdown."""

    label: str
    value: int = Field(ge=0)
