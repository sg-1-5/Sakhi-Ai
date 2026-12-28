"""Offline adapter from explicitly synthetic history pages to cycle analytics."""

from datetime import date
from itertools import pairwise
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, ValidationError

from app.cycle_analytics import (
    AnalyticsModel,
    AnalyticsResult,
    Observation,
    SyntheticHistory,
    analyze_cycles,
)


class SyntheticPeriod(AnalyticsModel):
    """Contract-shaped period plus the fields required for synthetic-only use."""

    id: UUID
    start_date: date
    end_date: date | None
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    source: Literal["manual", "confirmed_chat", "import"]
    revision: Annotated[int, Field(ge=1)]


class SyntheticCycleHistoryPage(AnalyticsModel):
    provenance: Literal["synthetic_fixture"]
    items: tuple[SyntheticPeriod, ...]
    next_cursor: Annotated[str, Field(min_length=1, max_length=512)] | None


class AdapterIssue(AnalyticsModel):
    code: Literal[
        "invalid_page",
        "invalid_ordering",
        "duplicate_observation",
        "conflicting_duplicate",
    ]
    page_index: Annotated[int, Field(ge=0)] | None = None


class HistoryAdapterResult(AnalyticsModel):
    status: Literal["ready", "empty", "rejected"]
    selected_count: Annotated[int, Field(ge=0, le=12)]
    duplicate_count: Annotated[int, Field(ge=0)]
    issues: tuple[AdapterIssue, ...]
    analytics: AnalyticsResult | None


def _period_key(item: SyntheticPeriod) -> tuple[date, int]:
    return item.start_date, item.id.int


def adapt_synthetic_pages(
    pages: tuple[SyntheticCycleHistoryPage, ...] | list[SyntheticCycleHistoryPage],
    *,
    as_of: date,
    requested_count: Annotated[int, Field(ge=1, le=12)] = 12,
) -> HistoryAdapterResult:
    """Validate pages, select newest unique rows, reverse for analytics, and calculate.

    Pages must be supplied in cursor traversal order, newest page first. This function
    never fetches cursors or claims a stable snapshot. Conflicting repeated IDs and
    ordering violations fail closed; identical repeats are counted and skipped.
    """
    if type(as_of) is not date:
        raise ValueError("as_of must be a trusted calendar date")
    if type(requested_count) is not int or not 1 <= requested_count <= 12:
        raise ValueError("requested_count must be an integer from 1 through 12")

    checked_pages: list[SyntheticCycleHistoryPage] = []
    for index, page in enumerate(pages):
        try:
            checked_pages.append(SyntheticCycleHistoryPage.model_validate(page))
        except (ValidationError, TypeError):
            return HistoryAdapterResult(
                status="rejected",
                selected_count=0,
                duplicate_count=0,
                issues=(AdapterIssue(code="invalid_page", page_index=index),),
                analytics=None,
            )

    # Validate the backend's raw traversal before removing repeats. Otherwise a
    # repeat can hide a page-boundary regression (for example Mar, Feb / Mar, Jan).
    traversed = [item for page in checked_pages for item in page.items]
    if any(
        _period_key(left) < _period_key(right) for left, right in pairwise(traversed)
    ):
        return HistoryAdapterResult(
            status="rejected",
            selected_count=0,
            duplicate_count=0,
            issues=(AdapterIssue(code="invalid_ordering"),),
            analytics=None,
        )

    unique: list[SyntheticPeriod] = []
    by_id: dict[UUID, SyntheticPeriod] = {}
    duplicate_count = 0
    for page_index, page in enumerate(checked_pages):
        for item in page.items:
            prior = by_id.get(item.id)
            if prior is not None:
                if prior != item:
                    return HistoryAdapterResult(
                        status="rejected",
                        selected_count=0,
                        duplicate_count=duplicate_count,
                        issues=(
                            AdapterIssue(
                                code="conflicting_duplicate", page_index=page_index
                            ),
                        ),
                        analytics=None,
                    )
                duplicate_count += 1
                continue
            by_id[item.id] = item
            unique.append(item)

    selected = unique[:requested_count]
    analytics = analyze_cycles(
        SyntheticHistory(
            as_of=as_of,
            periods=tuple(
                Observation(start=item.start_date, end=item.end_date)
                for item in reversed(selected)
            ),
        )
    )
    return HistoryAdapterResult(
        status="ready" if selected else "empty",
        selected_count=len(selected),
        duplicate_count=duplicate_count,
        issues=(),
        analytics=analytics,
    )
