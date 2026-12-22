"""Invented symptom and bleeding entries for offline Sprint 4D demonstrations."""

from datetime import date

from app.symptom_analytics import (
    BleedingObservation,
    SymptomObservation,
    SyntheticBleedingHistory,
    SyntheticSymptomHistory,
)

SYNTHETIC_SYMPTOMS = SyntheticSymptomHistory(
    observations=(
        SymptomObservation(day=date(2026, 1, 1), kind="cramps", severity=0),
        SymptomObservation(day=date(2026, 1, 2), kind="fatigue"),
        SymptomObservation(day=date(2026, 1, 3), kind="cramps", severity=5),
        SymptomObservation(day=date(2026, 1, 5), kind="other"),
        SymptomObservation(day=date(2026, 1, 6), kind="pain", severity=2),
        SymptomObservation(day=date(2026, 1, 7), kind="cramps", severity=3),
    )
)

_DAY_MINUTE = date(2026, 1, 1).toordinal() * 1440
SYNTHETIC_BLEEDING = SyntheticBleedingHistory(
    observations=(
        BleedingObservation(
            day=date(2026, 1, 1),
            flow="light",
            overflow=False,
            leakage_count=0,
            product_type="pad",
            product_change_count=1,
            window_start_minute=_DAY_MINUTE,
            observation_minutes=60,
        ),
        BleedingObservation(
            day=date(2026, 1, 1),
            flow="moderate",
            overflow=False,
            leakage_count=2,
            product_type="pad",
            product_change_count=3,
            window_start_minute=_DAY_MINUTE + 120,
            observation_minutes=60,
        ),
        BleedingObservation(
            day=date(2026, 1, 2),
            flow="unknown",
            overflow=True,
            leakage_count=1,
            product_type="cup",
            product_change_count=0,
            window_start_minute=_DAY_MINUTE + 1440 + 360,
            observation_minutes=60,
        ),
        BleedingObservation(day=date(2026, 1, 3), overflow=False),
        BleedingObservation(day=date(2026, 1, 4), flow="spotting", leakage_count=0),
    )
)
