"""Process-local aggregates with fixed storage and no payload labels."""

import math
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, localcontext
from threading import Lock
from typing import Literal

from app.inference import InferenceUsage

# Half-octave buckets from 8 microseconds to approximately 180 seconds + overflow.
LATENCY_BUCKETS = tuple(8e-6 * 2 ** (index / 2) for index in range(50))
WorkflowOutcome = Literal["success", "fallback", "error", "cancelled"]


@dataclass(frozen=True, slots=True)
class Latency:
    count: int
    total_seconds: float
    buckets: tuple[int, ...]

    @property
    def average(self) -> float | None:
        return self.total_seconds / self.count if self.count else None

    def percentile(self, percent: int) -> float | None:
        if not self.count:
            return None
        rank = math.ceil(percent * self.count / 100)
        cumulative = 0
        for upper, count in zip(LATENCY_BUCKETS, self.buckets, strict=False):
            cumulative += count
            if cumulative >= rank:
                return upper
        return math.inf


class _Histogram:
    def __init__(self) -> None:
        self._buckets = [0] * (len(LATENCY_BUCKETS) + 1)
        self._total = 0.0

    def observe(self, seconds: float) -> None:
        self._buckets[bisect_left(LATENCY_BUCKETS, seconds)] += 1
        self._total += seconds

    def snapshot(self) -> Latency:
        return Latency(sum(self._buckets), self._total, tuple(self._buckets))


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    counters: dict[str, int]
    inference_latency: Latency
    workflow_latency: Latency
    known_api_cost: Decimal
    currency: str

    @property
    def estimated_api_cost(self) -> Decimal | None:
        return None if self.counters.get("unknown_api_cost") else self.known_api_cost


class InferenceMetrics:
    def __init__(self, *, currency: str = "USD") -> None:
        self._currency = currency
        self._counts: Counter[str] = Counter()
        self._inference = _Histogram()
        self._workflow = _Histogram()
        self._cost = Decimal(0)
        self._lock = Lock()

    def record_attempt(self, usage: InferenceUsage) -> None:
        with self._lock, localcontext(prec=48):
            self._counts["model_calls"] += usage.model_call_count
            self._counts[f"inference_{usage.outcome}"] += 1
            if usage.outcome != "success":
                self._counts["inference_failed"] += 1
            if usage.status == "unavailable":
                self._counts["unknown_token_usage"] += 1
            for direction, count in (
                ("input", usage.input_tokens),
                ("output", usage.output_tokens),
            ):
                if count is None:
                    self._counts[f"unknown_{direction}_usage"] += 1
                else:
                    self._counts[f"{count.source}_{direction}_tokens"] += count.count
            if usage.estimated_api_cost is None or usage.currency != self._currency:
                self._counts["unknown_api_cost"] += 1
            else:
                self._cost += usage.estimated_api_cost
            self._inference.observe(usage.duration_seconds)

    def record_budget_exhaustion(self) -> None:
        with self._lock:
            self._counts["budget_exhaustion"] += 1

    def record_workflow(
        self,
        duration_seconds: float,
        outcome: WorkflowOutcome,
        *,
        avoided: bool = False,
    ) -> None:
        with self._lock:
            self._counts["workflow_requests"] += 1
            self._counts[f"workflow_{outcome}"] += 1
            self._counts["avoided_model_calls"] += int(avoided)
            self._workflow.observe(duration_seconds)

    def snapshot(self) -> MetricsSnapshot:
        with self._lock:
            return MetricsSnapshot(
                dict(self._counts),
                self._inference.snapshot(),
                self._workflow.snapshot(),
                self._cost,
                self._currency,
            )
