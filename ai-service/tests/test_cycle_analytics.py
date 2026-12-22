from datetime import date, timedelta
from math import sqrt

import pytest
from pydantic import ValidationError

from app.analytics_fixtures import SYNTHETIC_HISTORIES
from app.cycle_analytics import (
    Observation,
    SyntheticHistory,
    analyze_cycles,
    render_analytics,
)


def history(periods, as_of=date(2026, 6, 1), comparison=None):
    return SyntheticHistory(as_of=as_of, periods=tuple(periods), comparison=comparison)


def period(start, end=None):
    return Observation(start=start, end=end)


def test_regular_exact_arithmetic_and_experimental_window():
    result = analyze_cycles(SYNTHETIC_HISTORIES["regular"])
    assert result.intervals_days == (28, 28, 28)
    assert result.durations_days == (5, 5, 5, 5)
    assert result.cycle.mean_days == result.cycle.median_days == 28.0
    assert result.cycle.population_sd_days == result.cycle.range_days == 0
    assert result.cycle.median_absolute_deviation_days == 0
    assert result.completed_periods.mean_days == 5.0
    assert result.estimate.status == "available"
    assert result.estimate.center == date(2026, 4, 23)
    assert result.estimate.earliest == date(2026, 4, 21)
    assert result.estimate.latest == date(2026, 4, 25)
    assert "uncalibrated" in render_analytics(result)


def test_variable_history_statistics_and_window():
    result = analyze_cycles(SYNTHETIC_HISTORIES["variable"])
    assert result.intervals_days == (24, 30, 26, 32)
    assert result.cycle.mean_days == result.cycle.median_days == 28.0
    assert result.cycle.range_days == 8
    assert result.cycle.population_sd_days == pytest.approx(sqrt(10))
    assert result.cycle.median_absolute_deviation_days == 3.0
    assert result.outlier_interval_indices == ()
    assert result.estimate.status == "available"
    anchor = SYNTHETIC_HISTORIES["variable"].periods[-1].start
    assert result.estimate.earliest == anchor + timedelta(days=22)
    assert result.estimate.latest == anchor + timedelta(days=34)


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_minimum_history_and_null_estimates(count):
    fixture = SYNTHETIC_HISTORIES["regular"]
    result = analyze_cycles(history(fixture.periods[:count]))
    assert result.estimate.status == "insufficient_history"
    assert (
        result.estimate.center
        is result.estimate.earliest
        is result.estimate.latest
        is None
    )
    assert result.cycle.count == max(0, count - 1)
    if count <= 1:
        assert result.cycle.mean_days is result.cycle.median_days is None
    if count <= 2:
        assert result.cycle.population_sd_days is None


def test_open_end_does_not_invent_duration_or_block_start_arithmetic():
    result = analyze_cycles(SYNTHETIC_HISTORIES["incomplete"])
    assert result.durations_days == (5, 5, 5, None)
    assert result.completed_periods.count == 3
    assert result.estimate.status == "available"
    assert [issue.code for issue in result.issues] == ["missing_end"]


def test_missing_start_breaks_adjacency_no_bridging_or_imputation():
    result = analyze_cycles(SYNTHETIC_HISTORIES["missing_start"])
    assert result.intervals_days == (None, None, 28)
    assert result.durations_days == (5, None, 5, 5)
    assert result.estimate.status == "inconsistent_history"


@pytest.mark.parametrize(
    ("periods", "code"),
    [
        ([period(date(2026, 1, 5), date(2026, 1, 4))], "end_before_start"),
        ([period(date(2026, 6, 2))], "future_date"),
        ([period(date(2026, 5, 30), date(2026, 6, 2))], "future_date"),
        ([period(date(2026, 1, 1)), period(date(2026, 1, 1))], "duplicate_start"),
        ([period(date(2026, 2, 1)), period(date(2026, 1, 1))], "unordered_start"),
        (
            [period(date(2026, 1, 1), date(2026, 2, 1)), period(date(2026, 2, 1))],
            "overlap",
        ),
        ([period(None, date(2026, 1, 5))], "missing_start"),
    ],
)
def test_inconsistent_records_are_flagged_and_withheld(periods, code):
    result = analyze_cycles(history(periods))
    assert code in {issue.code for issue in result.issues}
    assert result.estimate.status == "inconsistent_history"
    assert all(item is None for item in result.intervals_days)
    assert all(item is None for item in result.durations_days)


def test_outlier_is_retained_but_estimate_withheld():
    result = analyze_cycles(SYNTHETIC_HISTORIES["outlier"])
    assert result.intervals_days == (28, 28, 28, 90)
    assert result.outlier_interval_indices == (3,)
    assert result.cycle.mean_days == 43.5
    assert result.estimate.status == "outliers_present"
    assert result.estimate.center is None


def test_positive_mad_outlier_rule_and_no_clinical_threshold():
    starts = [date(2025, 1, 1)]
    for gap in (26, 28, 30, 100):
        starts.append(starts[-1] + timedelta(days=gap))
    result = analyze_cycles(history([period(start) for start in starts]))
    assert result.cycle.median_days == 29
    assert result.cycle.median_absolute_deviation_days == 2
    assert result.outlier_interval_indices == (3,)


def test_stale_baseline_does_not_shift_forward_or_infer_missed_period():
    fixture = SYNTHETIC_HISTORIES["regular"]
    result = analyze_cycles(history(fixture.periods, as_of=date(2026, 4, 21)))
    assert result.estimate.status == "window_not_future"
    assert (
        result.estimate.center
        is result.estimate.earliest
        is result.estimate.latest
        is None
    )


def test_date_overflow_is_withheld():
    starts = [
        date(9999, 9, 30),
        date(9999, 10, 30),
        date(9999, 11, 29),
        date(9999, 12, 29),
    ]
    result = analyze_cycles(history([period(start) for start in starts], date.max))
    assert result.estimate.status == "date_overflow"


def test_half_day_median_uses_explicit_round_half_up():
    starts = [date(2026, 1, 1)]
    for gap in (27, 28, 29, 30):
        starts.append(starts[-1] + timedelta(days=gap))
    result = analyze_cycles(history([period(start) for start in starts], starts[-1]))
    assert result.cycle.median_days == 28.5
    assert result.estimate.center == starts[-1] + timedelta(days=29)


def test_comparison_observation_withholds_next_start_forecast():
    result = analyze_cycles(SYNTHETIC_HISTORIES["comparison"])
    assert result.estimate.status == "comparison_present"
    assert (
        result.estimate.center
        is result.estimate.earliest
        is result.estimate.latest
        is None
    )


@pytest.mark.parametrize(
    ("duration", "position"), [(2, "below_observed_range"), (8, "above_observed_range")]
)
def test_completed_duration_compared_without_diagnosis(duration, position):
    fixture = SYNTHETIC_HISTORIES["regular"]
    start = date(2026, 4, 23)
    result = analyze_cycles(
        history(
            fixture.periods,
            comparison=period(start, start + timedelta(days=duration - 1)),
        )
    )
    assert result.duration_comparison.position == position
    assert result.duration_comparison.difference_from_median_days == duration - 5


def test_invalid_row_does_not_discard_unrelated_clean_observations():
    fixture = SYNTHETIC_HISTORIES["regular"]
    result = analyze_cycles(
        history((period(date(2026, 1, 1), date(2025, 12, 31)), *fixture.periods[1:]))
    )
    assert result.intervals_days == (None, 28, 28)
    assert result.durations_days == (None, 5, 5, 5)
    assert result.cycle.count == 2
    assert result.estimate.status == "inconsistent_history"


def test_leap_day_duration_and_single_day_convention():
    result = analyze_cycles(
        history(
            [
                period(date(2024, 2, 28), date(2024, 3, 1)),
                period(date(2024, 3, 28), date(2024, 3, 28)),
            ]
        )
    )
    assert result.intervals_days == (29,)
    assert result.durations_days == (3, 1)


@pytest.mark.parametrize(
    ("gap", "position"),
    [
        (25, "below_observed_range"),
        (28, "within_observed_range"),
        (31, "above_observed_range"),
    ],
)
def test_held_out_observation_comparison_does_not_change_fitting(gap, position):
    fixture = SYNTHETIC_HISTORIES["regular"]
    start = fixture.periods[-1].start + timedelta(days=gap)
    result = analyze_cycles(
        history(fixture.periods, comparison=period(start, start + timedelta(days=4)))
    )
    assert result.interval_comparison.value_days == gap
    assert result.interval_comparison.position == position
    assert result.interval_comparison.difference_from_median_days == gap - 28
    assert result.duration_comparison.position == "within_observed_range"
    assert result.cycle.count == 3
    assert result.completed_periods.count == 4


def test_comparison_unknown_insufficient_and_invalid_dates():
    fixture = SYNTHETIC_HISTORIES["regular"]
    result = analyze_cycles(SYNTHETIC_HISTORIES["comparison"])
    assert result.interval_comparison.position == "below_observed_range"
    assert result.duration_comparison.position == "unknown"
    result = analyze_cycles(
        history(fixture.periods[:1], comparison=period(date(2026, 2, 1)))
    )
    assert result.interval_comparison.position == "insufficient_history"
    assert result.interval_comparison.difference_from_median_days is None
    for candidate in (
        period(date(2026, 3, 26)),
        period(date(2026, 3, 27)),
        period(date(2026, 7, 1)),
    ):
        result = analyze_cycles(history(fixture.periods, comparison=candidate))
        assert result.interval_comparison.position == "unknown"
        assert result.comparison_issues


@pytest.mark.parametrize(
    "override",
    [
        {"account_id": "synthetic"},
        {"periods": []},
        {"as_of": "2026-01-01"},
        {"source": "canonical_records"},
        {"periods": (Observation.model_construct(start="bad", end=None),)},
        {"periods": (period(date(2026, 1, 1)),) * 13},
    ],
)
def test_strict_input_revalidation_and_synthetic_provenance(override):
    with pytest.raises(ValidationError):
        SyntheticHistory.model_validate(
            {"as_of": date(2026, 1, 1), "periods": (), **override}
        )


def test_constructed_history_cannot_bypass_validation():
    with pytest.raises(ValidationError):
        analyze_cycles(SyntheticHistory.model_construct(as_of="bad", periods=()))


def test_deterministic_fresh_results_and_json_round_trip():
    fixture = SYNTHETIC_HISTORIES["regular"]
    first = analyze_cycles(fixture)
    second = analyze_cycles(fixture)
    assert first == second and first is not second
    assert type(first).model_validate_json(first.model_dump_json()) == first
