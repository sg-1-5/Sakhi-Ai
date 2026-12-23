"""Reproducible chronological evaluation of the uncalibrated cycle baseline."""

from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from math import sqrt
from statistics import median


@dataclass(frozen=True)
class SyntheticCase:
    starts: tuple[date | None, ...]


def synthetic_cases() -> tuple[SyntheticCase, ...]:
    sequences = (
        (28, 28, 28, 28, 28),
        (25, 27, 26, 28, 24),
        (30, 31, 29, 30, 32),
        (24, 32, 26, 31, 29),
        (22, 41, 24, 37, 23),
        (28, 29, None, 30, 27),
        (28, None, 27, 31, 26),
        (26, 31),
    )
    cases: list[SyntheticCase] = []
    for index, sequence in enumerate(sequences):
        starts: list[date | None] = [date(2020 + index, 1, 1)]
        for gap in sequence:
            previous = starts[-1]
            starts.append(
                None
                if gap is None or previous is None
                else previous + timedelta(days=gap)
            )
        cases.append(SyntheticCase(tuple(starts)))
    return tuple(cases)


def evaluate_chronologically(
    cases: tuple[SyntheticCase, ...] | None = None,
) -> dict[str, float | int]:
    cases = synthetic_cases() if cases is None else cases
    errors: list[int] = []
    widths: list[int] = []
    covered = abstained = total = 0
    # Every target is scored using only intervals ending before its start.
    for case in cases:
        for index in range(1, len(case.starts) - 1):
            prefix = case.starts[: index + 1]
            history = [
                (right - left).days
                for left, right in pairwise(prefix)
                if left is not None and right is not None and right > left
            ]
            current, target = case.starts[index : index + 2]
            total += 1
            if (
                current is None
                or target is None
                or target <= current
                or len(history) < 3
            ):
                abstained += 1
                continue
            truth = (target - current).days
            center = round(median(history))
            lower, upper = max(1, min(history) - 2), max(history) + 2
            errors.append(center - truth)
            widths.append(upper - lower)
            covered += int(lower <= truth <= upper)
    return {
        "cases": len(cases),
        "targets": total,
        "predictions": len(errors),
        "abstentions": abstained,
        "mae_days": sum(abs(x) for x in errors) / len(errors) if errors else 0.0,
        "rmse_days": sqrt(sum(x * x for x in errors) / len(errors)) if errors else 0.0,
        "interval_coverage": covered / len(errors) if errors else 0.0,
        "mean_interval_width_days": sum(widths) / len(widths) if widths else 0.0,
        "abstention_rate": abstained / total if total else 0.0,
    }
