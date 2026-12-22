"""Deterministic summaries of explicitly synthetic symptom and bleeding entries."""

from collections import Counter
from datetime import date
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.cycle_analytics import AnalyticsModel

SymptomKind = Literal["cramps", "pain", "mood", "fatigue", "other"]
Flow = Literal["heavy", "light", "moderate", "spotting", "unknown"]
ProductType = Literal["pad", "tampon", "cup", "disc", "other"]
Count = Annotated[int, Field(ge=0, le=100)]
WindowDuration = Annotated[int, Field(ge=1, le=1440)]


class SymptomObservation(AnalyticsModel):
    day: date
    kind: SymptomKind
    severity: Annotated[int, Field(ge=0, le=10)] | None = None


class SyntheticSymptomHistory(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    observations: Annotated[tuple[SymptomObservation, ...], Field(max_length=12)]

    @model_validator(mode="after")
    def chronological(self) -> "SyntheticSymptomHistory":
        if any(left.day > right.day for left, right in pairwise(self.observations)):
            raise ValueError("symptom observations must be chronological")
        return self


class BleedingObservation(AnalyticsModel):
    day: date
    flow: Flow | None = None
    overflow: bool | None = None
    leakage_count: Count | None = None
    product_type: ProductType | None = None
    product_change_count: Count | None = None
    # Synthetic-only absolute minute coordinate used to detect overlap, not a clock time.
    window_start_minute: Annotated[int, Field(ge=0)] | None = None
    observation_minutes: WindowDuration | None = None

    @model_validator(mode="after")
    def valid_window(self) -> "BleedingObservation":
        if all(
            value is None
            for value in (
                self.flow,
                self.overflow,
                self.leakage_count,
                self.product_change_count,
            )
        ):
            raise ValueError("bleeding observations require a reported measure")
        if (self.window_start_minute is None) != (self.observation_minutes is None):
            raise ValueError("window start and duration must be supplied together")
        if self.product_change_count is not None and self.observation_minutes is None:
            raise ValueError(
                "product-change counts require a complete observation window"
            )
        if (
            self.window_start_minute is not None
            and self.window_start_minute // 1440 != self.day.toordinal()
        ):
            raise ValueError("window start must fall on the observation day")
        return self

    @property
    def absolute_window(self) -> tuple[int, int] | None:
        if self.window_start_minute is None or self.observation_minutes is None:
            return None
        start = self.window_start_minute
        return start, start + self.observation_minutes


class SyntheticBleedingHistory(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    observations: Annotated[tuple[BleedingObservation, ...], Field(max_length=12)]

    @model_validator(mode="after")
    def chronological(self) -> "SyntheticBleedingHistory":
        if any(left.day > right.day for left, right in pairwise(self.observations)):
            raise ValueError("bleeding observations must be chronological")
        starts = [
            item.absolute_window[0]
            for item in self.observations
            if item.absolute_window is not None
        ]
        if any(left > right for left, right in pairwise(starts)):
            raise ValueError("windowed bleeding observations must be chronological")
        return self


class ValueCount(AnalyticsModel):
    value: Annotated[int, Field(ge=0, le=100)]
    count: Annotated[int, Field(ge=1, le=12)]


class SymptomKindSummary(AnalyticsModel):
    kind: SymptomKind
    report_count: Annotated[int, Field(ge=0, le=12)]
    report_denominator: Annotated[int, Field(ge=0, le=12)]
    severity_known_count: Annotated[int, Field(ge=0, le=12)]
    severity_missing_count: Annotated[int, Field(ge=0, le=12)]
    severity_denominator: Annotated[int, Field(ge=0, le=12)]
    severity_values: tuple[ValueCount, ...]

    @model_validator(mode="after")
    def consistent_coverage(self) -> "SymptomKindSummary":
        if (
            self.report_count > self.report_denominator
            or self.severity_denominator != self.report_count
            or self.severity_known_count + self.severity_missing_count
            != self.severity_denominator
            or sum(item.count for item in self.severity_values)
            != self.severity_known_count
        ):
            raise ValueError("inconsistent symptom coverage")
        return self


class SymptomComparison(AnalyticsModel):
    kind: SymptomKind
    current_score: Annotated[int, Field(ge=0, le=10)]
    previous_score: Annotated[int, Field(ge=0, le=10)]
    difference: Annotated[int, Field(ge=-10, le=10)]
    compared_record_count: Literal[1] = 1
    denominator: Literal[1] = 1

    @model_validator(mode="after")
    def correct_difference(self) -> "SymptomComparison":
        if self.difference != self.current_score - self.previous_score:
            raise ValueError("symptom comparison difference is inconsistent")
        return self


class SymptomAnalyticsResult(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    observation_count: Annotated[int, Field(ge=0, le=12)]
    kind_summaries: tuple[SymptomKindSummary, ...]
    comparisons: tuple[SymptomComparison, ...]
    interpretation: Literal["recorded_reports_only_no_clinical_interpretation"] = (
        "recorded_reports_only_no_clinical_interpretation"
    )

    @model_validator(mode="after")
    def consistent_coverage(self) -> "SymptomAnalyticsResult":
        if sum(
            item.report_count for item in self.kind_summaries
        ) != self.observation_count or any(
            item.report_denominator != self.observation_count
            for item in self.kind_summaries
        ):
            raise ValueError("inconsistent symptom report coverage")
        return self


class CategoryCount(AnalyticsModel):
    value: Flow
    count: Annotated[int, Field(ge=0, le=12)]


class HistoricalCountComparison(AnalyticsModel):
    current_count: Count
    previous_count: Count
    difference: Annotated[int, Field(ge=-100, le=100)]
    observation_minutes: WindowDuration
    compared_record_count: Literal[1] = 1
    denominator: Literal[1] = 1

    @model_validator(mode="after")
    def correct_difference(self) -> "HistoricalCountComparison":
        if self.difference != self.current_count - self.previous_count:
            raise ValueError("historical count difference is inconsistent")
        return self


class ProductComparison(AnalyticsModel):
    product_type: ProductType
    current_count: Count
    previous_count: Count
    difference: Annotated[int, Field(ge=-100, le=100)]
    observation_minutes: WindowDuration
    compared_record_count: Literal[1] = 1
    denominator: Literal[1] = 1

    @model_validator(mode="after")
    def correct_difference(self) -> "ProductComparison":
        if self.difference != self.current_count - self.previous_count:
            raise ValueError("product count difference is inconsistent")
        return self


class BleedingAnalyticsResult(AnalyticsModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    observation_count: Annotated[int, Field(ge=0, le=12)]
    flow_values: tuple[CategoryCount, ...]
    flow_reported_count: Annotated[int, Field(ge=0, le=12)]
    flow_missing_count: Annotated[int, Field(ge=0, le=12)]
    flow_denominator: Annotated[int, Field(ge=0, le=12)]
    overflow_true_count: Annotated[int, Field(ge=0, le=12)]
    overflow_false_count: Annotated[int, Field(ge=0, le=12)]
    overflow_missing_count: Annotated[int, Field(ge=0, le=12)]
    overflow_denominator: Annotated[int, Field(ge=0, le=12)]
    leakage_values: tuple[ValueCount, ...]
    leakage_known_count: Annotated[int, Field(ge=0, le=12)]
    leakage_missing_count: Annotated[int, Field(ge=0, le=12)]
    leakage_denominator: Annotated[int, Field(ge=0, le=12)]
    leakage_windowed_count: Annotated[int, Field(ge=0, le=12)]
    leakage_comparison_count: Annotated[int, Field(ge=0, le=12)]
    leakage_comparison_eligible_count: Annotated[int, Field(ge=0, le=12)]
    leakage_comparison: HistoricalCountComparison | None
    product_change_known_count: Annotated[int, Field(ge=0, le=12)]
    product_change_missing_count: Annotated[int, Field(ge=0, le=12)]
    product_change_denominator: Annotated[int, Field(ge=0, le=12)]
    product_comparisons: tuple[ProductComparison, ...]
    product_comparison_count: Annotated[int, Field(ge=0, le=12)]
    product_comparison_candidate_count: Annotated[int, Field(ge=0, le=12)]
    interpretation: Literal[
        "recorded_observations_only_no_rates_or_clinical_interpretation"
    ] = "recorded_observations_only_no_rates_or_clinical_interpretation"

    @model_validator(mode="after")
    def consistent_coverage(self) -> "BleedingAnalyticsResult":
        if (
            self.flow_denominator != self.observation_count
            or self.flow_reported_count + self.flow_missing_count
            != self.flow_denominator
            or sum(item.count for item in self.flow_values) != self.flow_reported_count
            or self.overflow_denominator != self.observation_count
            or self.overflow_true_count
            + self.overflow_false_count
            + self.overflow_missing_count
            != self.overflow_denominator
            or self.leakage_denominator != self.observation_count
            or self.leakage_known_count + self.leakage_missing_count
            != self.leakage_denominator
            or sum(item.count for item in self.leakage_values)
            != self.leakage_known_count
            or self.leakage_windowed_count > self.leakage_known_count
            or self.leakage_comparison_count != int(self.leakage_comparison is not None)
            or self.leakage_comparison_eligible_count != self.leakage_windowed_count
            or self.product_change_denominator != self.observation_count
            or self.product_change_known_count + self.product_change_missing_count
            != self.product_change_denominator
            or self.product_comparison_count != len(self.product_comparisons)
            or self.product_comparison_candidate_count > self.product_change_known_count
            or self.product_comparison_count > self.product_comparison_candidate_count
        ):
            raise ValueError("inconsistent bleeding observation coverage")
        return self


def _value_counts(values: list[int]) -> tuple[ValueCount, ...]:
    return tuple(
        ValueCount(value=value, count=count)
        for value, count in sorted(Counter(values).items())
    )


def analyze_symptoms(history: SyntheticSymptomHistory) -> SymptomAnalyticsResult:
    """Count submitted entries and compare each kind's latest score to one earlier date."""
    history = SyntheticSymptomHistory.model_validate(history)
    total = len(history.observations)
    summaries = []
    comparisons = []
    for kind in ("cramps", "pain", "mood", "fatigue", "other"):
        rows = [item for item in history.observations if item.kind == kind]
        scores = [item for item in rows if item.severity is not None]
        summaries.append(
            SymptomKindSummary(
                kind=kind,
                report_count=len(rows),
                report_denominator=total,
                severity_known_count=len(scores),
                severity_missing_count=len(rows) - len(scores),
                severity_denominator=len(rows),
                severity_values=_value_counts([item.severity for item in scores]),
            )
        )
        if scores:
            latest_day = scores[-1].day
            latest_day_scores = [item for item in scores if item.day == latest_day]
            prior_days = sorted({item.day for item in scores if item.day < latest_day})
            previous_day_scores = (
                [item for item in scores if item.day == prior_days[-1]]
                if prior_days
                else []
            )
            if len(latest_day_scores) == len(previous_day_scores) == 1:
                latest = latest_day_scores[0]
                previous = previous_day_scores[0]
                comparisons.append(
                    SymptomComparison(
                        kind=kind,
                        current_score=latest.severity,
                        previous_score=previous.severity,
                        difference=latest.severity - previous.severity,
                    )
                )
    return SymptomAnalyticsResult(
        observation_count=total,
        kind_summaries=tuple(summaries),
        comparisons=tuple(comparisons),
    )


def _non_overlapping_previous(
    observations: tuple[BleedingObservation, ...],
    index: int,
    *,
    duration: int,
    value_field: Literal["leakage_count", "product_change_count"] | None = None,
) -> BleedingObservation | None:
    current = observations[index].absolute_window
    if current is None:
        return None
    candidates = []
    for previous in observations[:index]:
        window = previous.absolute_window
        if window is None or previous.observation_minutes != duration:
            continue
        if value_field is not None and getattr(previous, value_field) is None:
            continue
        if window[1] <= current[0]:
            candidates.append(previous)
    return candidates[-1] if candidates else None


def analyze_bleeding(history: SyntheticBleedingHistory) -> BleedingAnalyticsResult:
    """Summarize report entries; compare windowed counts only across disjoint equal windows."""
    history = SyntheticBleedingHistory.model_validate(history)
    rows = history.observations
    flows = [item.flow for item in rows if item.flow is not None]
    leakage = [item.leakage_count for item in rows if item.leakage_count is not None]
    product = [item for item in rows if item.product_change_count is not None]
    leakage_comparison = None
    windowed_leakage_indices = [
        index
        for index, item in enumerate(rows)
        if item.leakage_count is not None and item.observation_minutes is not None
    ]
    if windowed_leakage_indices:
        current_index = max(windowed_leakage_indices)
        current = rows[current_index]
        if (
            current.leakage_count is not None
            and current.observation_minutes is not None
        ):
            previous = _non_overlapping_previous(
                rows,
                current_index,
                duration=current.observation_minutes,
                value_field="leakage_count",
            )
            if previous is not None and previous.leakage_count is not None:
                leakage_comparison = HistoricalCountComparison(
                    current_count=current.leakage_count,
                    previous_count=previous.leakage_count,
                    difference=current.leakage_count - previous.leakage_count,
                    observation_minutes=current.observation_minutes,
                )

    product_comparisons = []
    candidate_count = 0
    for index, current in enumerate(rows):
        if current.product_change_count is None:
            continue
        if current.product_type is None or current.observation_minutes is None:
            continue
        if current.product_type == "other":
            continue
        candidate_count += 1
        prior_matches = [
            previous
            for previous in rows[:index]
            if previous.product_change_count is not None
            and previous.product_type == current.product_type
            and previous.observation_minutes == current.observation_minutes
            and previous.absolute_window is not None
            and current.absolute_window is not None
            and previous.absolute_window[1] <= current.absolute_window[0]
        ]
        if prior_matches:
            previous = prior_matches[-1]
            product_comparisons.append(
                ProductComparison(
                    product_type=current.product_type,
                    current_count=current.product_change_count,
                    previous_count=previous.product_change_count,
                    difference=current.product_change_count
                    - previous.product_change_count,
                    observation_minutes=current.observation_minutes,
                )
            )

    return BleedingAnalyticsResult(
        observation_count=len(rows),
        flow_values=tuple(
            CategoryCount(value=value, count=flows.count(value))
            for value in ("heavy", "light", "moderate", "spotting", "unknown")
        ),
        flow_reported_count=len(flows),
        flow_missing_count=len(rows) - len(flows),
        flow_denominator=len(rows),
        overflow_true_count=sum(item.overflow is True for item in rows),
        overflow_false_count=sum(item.overflow is False for item in rows),
        overflow_missing_count=sum(item.overflow is None for item in rows),
        overflow_denominator=len(rows),
        leakage_values=_value_counts(leakage),
        leakage_known_count=len(leakage),
        leakage_missing_count=len(rows) - len(leakage),
        leakage_denominator=len(rows),
        leakage_windowed_count=sum(
            item.leakage_count is not None and item.observation_minutes is not None
            for item in rows
        ),
        leakage_comparison_count=int(leakage_comparison is not None),
        leakage_comparison_eligible_count=sum(
            item.leakage_count is not None and item.observation_minutes is not None
            for item in rows
        ),
        leakage_comparison=leakage_comparison,
        product_change_known_count=len(product),
        product_change_missing_count=len(rows) - len(product),
        product_change_denominator=len(rows),
        product_comparisons=tuple(product_comparisons),
        product_comparison_count=len(product_comparisons),
        product_comparison_candidate_count=candidate_count,
    )
