"""Deterministic comparisons of explicitly recorded synthetic observations."""

from datetime import date
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class MonitoringModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class CycleRecord(MonitoringModel):
    start: date | None
    end: date | None
    symptoms: tuple[str, ...] | None = None


class MonitoringRequest(MonitoringModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    history: Annotated[tuple[CycleRecord, ...], Field(max_length=12)]
    urgent_signal: bool = False


class MonitoringFinding(MonitoringModel):
    code: Literal[
        "urgent_first",
        "early_relative_to_history",
        "late_relative_to_history",
        "duration_changed",
        "symptoms_changed",
        "coverage_incomplete",
        "insufficient_history",
    ]
    explanation: str
    certainty: Literal["recorded_fact", "relative_comparison", "unknown"]
    priority: Literal["urgent", "routine", "informational"]


class MonitoringResult(MonitoringModel):
    findings: tuple[MonitoringFinding, ...]
    deduplicated: bool = False
    interpretation: Literal["recorded_observations_only_no_diagnosis"] = (
        "recorded_observations_only_no_diagnosis"
    )


def monitor(request: MonitoringRequest) -> MonitoringResult:
    request = MonitoringRequest.model_validate(request)
    findings: list[MonitoringFinding] = []
    if request.urgent_signal:
        findings.append(
            MonitoringFinding(
                code="urgent_first",
                explanation="A separately classified urgent signal was supplied; route it before routine comparisons.",
                certainty="recorded_fact",
                priority="urgent",
            )
        )
        return MonitoringResult(findings=tuple(findings))
    rows = request.history
    if any(row.start is None or row.end is None for row in rows):
        findings.append(
            MonitoringFinding(
                code="coverage_incomplete",
                explanation="Some start or end observations are missing; missing values remain unknown.",
                certainty="unknown",
                priority="informational",
            )
        )
    gaps = tuple(
        (b.start - a.start).days if a.start and b.start and b.start > a.start else None
        for a, b in pairwise(rows)
    )
    current_gap = gaps[-1] if gaps else None
    prior_gaps = [gap for gap in gaps[:-1] if gap is not None]
    if current_gap is None or len(prior_gaps) < 1:
        findings.append(
            MonitoringFinding(
                code="insufficient_history",
                explanation="Fewer than two recorded intervals are available for comparison.",
                certainty="unknown",
                priority="informational",
            )
        )
    else:
        if current_gap < min(prior_gaps):
            findings.append(
                MonitoringFinding(
                    code="early_relative_to_history",
                    explanation="The latest recorded start-to-start interval is shorter than prior recorded intervals.",
                    certainty="relative_comparison",
                    priority="routine",
                )
            )
        elif current_gap > max(prior_gaps):
            findings.append(
                MonitoringFinding(
                    code="late_relative_to_history",
                    explanation="The latest recorded start-to-start interval is longer than prior recorded intervals.",
                    certainty="relative_comparison",
                    priority="routine",
                )
            )
    previous, latest = rows[-2:] if len(rows) >= 2 else (None, None)
    if (
        previous
        and latest
        and previous.start
        and previous.end
        and latest.start
        and latest.end
        and previous.end >= previous.start
        and latest.end >= latest.start
        and (latest.end - latest.start).days != (previous.end - previous.start).days
    ):
        findings.append(
            MonitoringFinding(
                code="duration_changed",
                explanation="The latest completed recorded duration differs from the previous completed recorded duration.",
                certainty="relative_comparison",
                priority="routine",
            )
        )
    if (
        previous
        and latest
        and previous.symptoms is not None
        and latest.symptoms is not None
        and latest.symptoms != previous.symptoms
    ):
        findings.append(
            MonitoringFinding(
                code="symptoms_changed",
                explanation="The latest explicitly recorded symptom set differs from the previous explicitly recorded set.",
                certainty="relative_comparison",
                priority="routine",
            )
        )
    return MonitoringResult(findings=tuple(findings))


class AlertDeduplicator:
    """Process-local demo deduplication; not a durable production guarantee."""

    def __init__(self) -> None:
        self._seen: set[tuple[str, str]] = set()

    def claim(self, owner_key: str, occurrence_key: str) -> bool:
        key = (owner_key, occurrence_key)
        if key in self._seen:
            return False
        self._seen.add(key)
        return True
