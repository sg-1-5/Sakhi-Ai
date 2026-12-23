"""Reproducible chronological evaluation of the uncalibrated cycle baseline."""

from dataclasses import dataclass
from datetime import date, timedelta
from math import sqrt
from statistics import median


@dataclass(frozen=True)
class SyntheticCase:
    starts: tuple[date, ...]


def synthetic_cases() -> tuple[SyntheticCase, ...]:
    gaps = ((28, 28, 28, 28), (25, 27, 26, 28), (30, 31, 29, 30), (24, 32, 26, 31))
    cases = []
    for index, sequence in enumerate(gaps):
        starts = [date(2020 + index, 1, 1)]
        for gap in sequence:
            starts.append(starts[-1] + timedelta(days=gap))
        cases.append(SyntheticCase(tuple(starts)))
    return tuple(cases)


def evaluate_chronologically(
    cases: tuple[SyntheticCase, ...] | None = None,
) -> dict[str, float | int]:
    cases = synthetic_cases() if cases is None else cases
    errors: list[int] = []
    covered = abstained = total = 0
    # Each case uses only earlier gaps for its next-start estimate. The final
    # observed gap is held out and never enters features.
    for case in cases:
        for index in range(3, len(case.starts) - 1):
            history = [
                (case.starts[i] - case.starts[i - 1]).days for i in range(1, index + 1)
            ]
            truth = (case.starts[index + 1] - case.starts[index]).days
            total += 1
            if len(history) < 3:
                abstained += 1
                continue
            center = round(median(history))
            errors.append(center - truth)
            covered += int(min(history) - 2 <= truth <= max(history) + 2)
    return {
        "cases": len(cases),
        "predictions": len(errors),
        "abstentions": abstained,
        "mae_days": sum(abs(x) for x in errors) / len(errors) if errors else 0.0,
        "rmse_days": sqrt(sum(x * x for x in errors) / len(errors)) if errors else 0.0,
        "interval_coverage": covered / len(errors) if errors else 0.0,
        "abstention_rate": abstained / total if total else 0.0,
    }
