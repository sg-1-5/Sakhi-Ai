"""Invented histories for reproducible offline demonstrations; no account data."""

from datetime import date, timedelta
from types import MappingProxyType

from app.cycle_analytics import Observation, SyntheticHistory


def _history(gaps: tuple[int, ...]) -> SyntheticHistory:
    starts = [date(2026, 1, 1)]
    for gap in gaps:
        starts.append(starts[-1] + timedelta(days=gap))
    return SyntheticHistory(
        as_of=starts[-1] + timedelta(days=5),
        periods=tuple(
            Observation(start=start, end=start + timedelta(days=4)) for start in starts
        ),
    )


_regular = _history((28, 28, 28))
SYNTHETIC_HISTORIES = MappingProxyType(
    {
        "regular": _regular,
        "variable": _history((24, 30, 26, 32)),
        "sparse": _history((28,)),
        "incomplete": SyntheticHistory(
            as_of=_regular.as_of,
            periods=(
                *_regular.periods[:-1],
                Observation(start=_regular.periods[-1].start, end=None),
            ),
        ),
        "missing_start": SyntheticHistory(
            as_of=_regular.as_of,
            periods=(
                _regular.periods[0],
                Observation(start=None, end=None),
                *_regular.periods[2:],
            ),
        ),
        "outlier": _history((28, 28, 28, 90)),
        "comparison": SyntheticHistory(
            as_of=date(2026, 4, 20),
            periods=_regular.periods,
            comparison=Observation(start=date(2026, 4, 20), end=None),
        ),
    }
)
