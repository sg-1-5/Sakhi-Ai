"""Deterministic arithmetic on bounded, explicitly synthetic histories only."""

from datetime import date, timedelta
from itertools import pairwise
from math import floor
from statistics import mean, median, pstdev
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalyticsModel(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


Days = Annotated[int, Field(ge=1)]
Number = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Observation(AnalyticsModel):
    start: date | None
    end: date | None


class SyntheticHistory(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    as_of: date
    periods: Annotated[tuple[Observation, ...], Field(max_length=12)]
    comparison: Observation | None = None


class Issue(AnalyticsModel):
    record_index: Annotated[int, Field(ge=0, le=11)]
    code: Literal[
        "missing_start",
        "missing_end",
        "future_date",
        "end_before_start",
        "duplicate_start",
        "unordered_start",
        "overlap",
    ]


class Summary(AnalyticsModel):
    count: Annotated[int, Field(ge=0, le=12)]
    mean_days: Number | None
    median_days: Number | None
    minimum_days: Days | None
    maximum_days: Days | None
    range_days: Annotated[int, Field(ge=0)] | None
    population_sd_days: Number | None
    median_absolute_deviation_days: Number | None


class Estimate(AnalyticsModel):
    status: Literal[
        "available",
        "insufficient_history",
        "inconsistent_history",
        "outliers_present",
        "window_not_future",
        "date_overflow",
        "comparison_present",
    ]
    minimum_intervals: Literal[3] = 3
    center: date | None = None
    earliest: date | None = None
    latest: date | None = None
    method: Literal["median_with_observed_range_plus_two_days"] = (
        "median_with_observed_range_plus_two_days"
    )
    limitation: Literal["experimental_uncalibrated_not_medically_validated"] = (
        "experimental_uncalibrated_not_medically_validated"
    )

    @model_validator(mode="after")
    def consistent_dates(self) -> "Estimate":
        dates = (self.earliest, self.center, self.latest)
        if self.status == "available":
            if (
                any(value is None for value in dates)
                or not self.earliest <= self.center <= self.latest
            ):
                raise ValueError("Available estimates require ordered dates.")
        elif any(value is not None for value in dates):
            raise ValueError("Withheld estimates must have unknown dates.")
        return self


class Comparison(AnalyticsModel):
    value_days: Days | None
    historical_count: Annotated[int, Field(ge=0, le=12)]
    difference_from_median_days: Annotated[float, Field(allow_inf_nan=False)] | None
    position: Literal[
        "unknown",
        "insufficient_history",
        "below_observed_range",
        "within_observed_range",
        "above_observed_range",
    ]


class AnalyticsResult(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    as_of: date
    observations: Annotated[int, Field(ge=0, le=12)]
    intervals_days: Annotated[tuple[Days | None, ...], Field(max_length=11)]
    durations_days: Annotated[tuple[Days | None, ...], Field(max_length=12)]
    cycle: Summary
    completed_periods: Summary
    issues: Annotated[tuple[Issue, ...], Field(max_length=84)]
    outlier_interval_indices: Annotated[tuple[int, ...], Field(max_length=11)]
    estimate: Estimate
    interval_comparison: Comparison
    duration_comparison: Comparison
    comparison_issues: tuple[Issue, ...]
    interpretation: Literal["observed_gaps_only_missing_logs_unknown_no_diagnosis"] = (
        "observed_gaps_only_missing_logs_unknown_no_diagnosis"
    )


def _summary(values: list[int]) -> Summary:
    middle = float(median(values)) if values else None
    return Summary(
        count=len(values),
        mean_days=float(mean(values)) if values else None,
        median_days=middle,
        minimum_days=min(values) if values else None,
        maximum_days=max(values) if values else None,
        range_days=max(values) - min(values) if values else None,
        population_sd_days=pstdev(values) if len(values) >= 2 else None,
        median_absolute_deviation_days=(
            float(median(abs(value - middle) for value in values)) if values else None
        ),
    )


def _validate_dates(
    periods: tuple[Observation, ...], as_of: date
) -> tuple[list[Issue], set[int]]:
    issues: list[Issue] = []
    invalid: set[int] = set()

    def flag(index: int, code: str, *, blocking: bool = True) -> None:
        issue = Issue(record_index=index, code=code)
        if issue not in issues:
            issues.append(issue)
        if blocking:
            invalid.add(index)

    for index, period in enumerate(periods):
        if period.start is None:
            flag(index, "missing_start")
        if period.end is None:
            flag(index, "missing_end", blocking=False)
        if any(
            value is not None and value > as_of for value in (period.start, period.end)
        ):
            flag(index, "future_date")
        if period.start and period.end and period.end < period.start:
            flag(index, "end_before_start")
        for previous_index, previous in enumerate(periods[:index]):
            if period.start and previous.start:
                if period.start <= previous.start:
                    code = (
                        "duplicate_start"
                        if period.start == previous.start
                        else "unordered_start"
                    )
                    flag(previous_index, code)
                    flag(index, code)
                elif previous.end and previous.end >= period.start:
                    flag(previous_index, "overlap")
                    flag(index, "overlap")
    return issues, invalid


def _compare(value: int | None, history: list[int]) -> Comparison:
    position = "unknown"
    difference = None
    if value is not None:
        if len(history) < 3:
            position = "insufficient_history"
        else:
            difference = float(value - median(history))
            position = (
                "below_observed_range"
                if value < min(history)
                else "above_observed_range"
                if value > max(history)
                else "within_observed_range"
            )
    return Comparison(
        value_days=value,
        historical_count=len(history),
        difference_from_median_days=difference,
        position=position,
    )


def _estimate(
    history: SyntheticHistory,
    intervals: list[int],
    blocked: bool,
    outliers: tuple[int, ...],
) -> Estimate:
    if blocked:
        return Estimate(status="inconsistent_history")
    if len(intervals) < 3:
        return Estimate(status="insufficient_history")
    if outliers:
        return Estimate(status="outliers_present")
    if history.comparison is not None:
        # A held-out observed start must not be ignored while claiming to forecast the next one.
        return Estimate(status="comparison_present")
    anchor = history.periods[-1].start
    assert anchor is not None
    try:
        center = anchor + timedelta(days=floor(median(intervals) + 0.5))
        earliest = anchor + timedelta(days=max(1, min(intervals) - 2))
        latest = anchor + timedelta(days=max(intervals) + 2)
    except OverflowError:
        return Estimate(status="date_overflow")
    if earliest <= history.as_of:
        return Estimate(status="window_not_future")
    return Estimate(status="available", center=center, earliest=earliest, latest=latest)


def analyze_cycles(history: SyntheticHistory) -> AnalyticsResult:
    """No imputation, clock, I/O, outlier removal, sorting or clinical thresholds."""
    history = SyntheticHistory.model_validate(history)
    issues, invalid = _validate_dates(history.periods, history.as_of)
    intervals = tuple(
        (right.start - left.start).days
        if index not in invalid
        and index + 1 not in invalid
        and left.start
        and right.start
        else None
        for index, (left, right) in enumerate(pairwise(history.periods))
    )
    durations = tuple(
        (period.end - period.start).days + 1
        if index not in invalid and period.start and period.end
        else None
        for index, period in enumerate(history.periods)
    )
    known = [value for value in intervals if value is not None]
    completed = [value for value in durations if value is not None]
    summary = _summary(known)
    outliers = tuple(
        index
        for index, value in enumerate(intervals)
        if len(known) >= 3
        and value is not None
        and abs(value - summary.median_days)
        > 3 * summary.median_absolute_deviation_days
    )
    comparison_issues: list[Issue] = []
    gap = duration = None
    if history.comparison is not None:
        comparison_issues, comparison_invalid = _validate_dates(
            (history.comparison,), history.as_of
        )
        candidate = history.comparison
        last = history.periods[-1] if history.periods else None
        if not comparison_invalid:
            if candidate.start and candidate.end:
                duration = (candidate.end - candidate.start).days + 1
            if last and last.start and candidate.start:
                if candidate.start <= last.start:
                    comparison_issues.append(
                        Issue(record_index=0, code="unordered_start")
                    )
                    duration = None
                elif last.end and candidate.start <= last.end:
                    comparison_issues.append(Issue(record_index=0, code="overlap"))
                    duration = None
                elif not invalid:
                    gap = (candidate.start - last.start).days
    return AnalyticsResult(
        as_of=history.as_of,
        observations=len(history.periods),
        intervals_days=intervals,
        durations_days=durations,
        cycle=summary,
        completed_periods=_summary(completed),
        issues=tuple(issues),
        outlier_interval_indices=outliers,
        estimate=_estimate(history, known, bool(invalid), outliers),
        interval_comparison=_compare(gap, known),
        duration_comparison=_compare(duration, completed),
        comparison_issues=tuple(comparison_issues),
    )


def render_analytics(result: AnalyticsResult) -> str:
    """Trusted English explanation: model prose cannot introduce dates or arithmetic."""

    def values(items: tuple[int | None, ...]) -> str:
        return (
            ", ".join("unknown" if item is None else str(item) for item in items)
            or "none"
        )

    cycle = result.cycle
    text = (
        f"Synthetic fixture only, as of {result.as_of.isoformat()}. "
        f"Observed start gaps in days: {values(result.intervals_days)}. "
        f"Inclusive period durations in days: {values(result.durations_days)}. "
        f"Cycle mean: {cycle.mean_days if cycle.mean_days is not None else 'unknown'}; "
        f"median: {cycle.median_days if cycle.median_days is not None else 'unknown'}. "
        f"Cycle range in days: {cycle.range_days if cycle.range_days is not None else 'unknown'}; "
        f"population standard deviation: {round(cycle.population_sd_days, 3) if cycle.population_sd_days is not None else 'unknown'}. "
        f"Completed periods: {result.completed_periods.count}. "
    )
    estimate = result.estimate
    if estimate.status == "available":
        text += (
            f"Experimental next-start baseline: {estimate.center.isoformat()}, "
            f"uncertainty window {estimate.earliest.isoformat()} to {estimate.latest.isoformat()}. "
        )
    else:
        text += f"Next-start baseline withheld: {estimate.status}; at least {estimate.minimum_intervals} usable intervals required. "
    text += (
        f"Comparison with this fixture's history: start gap {result.interval_comparison.position}; "
        f"duration {result.duration_comparison.position}. "
        f"Data issues: {', '.join(sorted({issue.code for issue in result.issues})) or 'none'}. "
        f"Comparison issues: {', '.join(sorted({issue.code for issue in result.comparison_issues})) or 'none'}. "
        f"Flagged interval indices: {list(result.outlier_interval_indices)}; retained in summaries. "
        "Missing logs remain unknown. The uncertainty window is uncalibrated and may miss future starts. "
        "This experimental arithmetic is not medically validated and provides no diagnosis, fertility or contraceptive guidance."
    )
    return text
