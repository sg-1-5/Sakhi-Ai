"""Typed, synthetic-only read tools. No account, network, or database capability."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from types import MappingProxyType
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field


class ToolModel(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


class HistoryWindow(ToolModel):
    recent_count: Annotated[int, Field(ge=1, le=12)] = 12


class PeriodObservation(ToolModel):
    start: date
    end: date | None


class HistoryResult(ToolModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    periods: Annotated[list[PeriodObservation], Field(max_length=12)]


class IntervalResult(ToolModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    intervals_days: Annotated[list[Annotated[int, Field(ge=1)]], Field(max_length=11)]
    interpretation: Literal["observed_start_to_start_gaps_only"] = (
        "observed_start_to_start_gaps_only"
    )


class DurationResult(ToolModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    durations_days: Annotated[
        list[Annotated[int, Field(ge=1)] | None], Field(max_length=12)
    ]
    convention: Literal["inclusive_observed_dates_unknown_end_stays_unknown"] = (
        "inclusive_observed_dates_unknown_end_stays_unknown"
    )


class PatternResult(ToolModel):
    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    observations: Annotated[int, Field(ge=1, le=12)]
    interval_count: Annotated[int, Field(ge=0, le=11)]
    minimum_interval_days: Annotated[int, Field(ge=1)] | None
    maximum_interval_days: Annotated[int, Field(ge=1)] | None
    completed_periods: Annotated[int, Field(ge=0, le=12)]
    unknown_durations: Annotated[int, Field(ge=0, le=12)]
    interpretation: Literal["historical_description_only_no_prediction"] = (
        "historical_description_only_no_prediction"
    )


# Immutable invented dates. There is deliberately no identity or fixture selector.
_PERIODS = (
    (date(2026, 1, 1), date(2026, 1, 5)),
    (date(2026, 1, 29), date(2026, 2, 2)),
    (date(2026, 2, 26), date(2026, 3, 2)),
    (date(2026, 3, 26), None),
)


def _window(arguments: HistoryWindow) -> tuple[tuple[date, date | None], ...]:
    return _PERIODS[-arguments.recent_count :]


def _intervals(periods: tuple[tuple[date, date | None], ...]) -> list[int]:
    return [(right[0] - left[0]).days for left, right in pairwise(periods)]


async def period_history(arguments: HistoryWindow) -> HistoryResult:
    return HistoryResult(
        periods=[
            PeriodObservation(start=start, end=end) for start, end in _window(arguments)
        ]
    )


async def cycle_intervals(arguments: HistoryWindow) -> IntervalResult:
    return IntervalResult(intervals_days=_intervals(_window(arguments)))


async def period_durations(arguments: HistoryWindow) -> DurationResult:
    return DurationResult(
        durations_days=[
            None if end is None else (end - start).days + 1
            for start, end in _window(arguments)
        ]
    )


async def historical_patterns(arguments: HistoryWindow) -> PatternResult:
    periods = _window(arguments)
    intervals = _intervals(periods)
    complete = sum(end is not None for _, end in periods)
    return PatternResult(
        observations=len(periods),
        interval_count=len(intervals),
        minimum_interval_days=min(intervals, default=None),
        maximum_interval_days=max(intervals, default=None),
        completed_periods=complete,
        unknown_durations=len(periods) - complete,
    )


Input = TypeVar("Input", bound=BaseModel)
Output = TypeVar("Output", bound=BaseModel)


@dataclass(frozen=True)
class ToolSpec(Generic[Input, Output]):
    name: str
    description: str
    input_model: type[Input]
    output_model: type[Output]
    handler: Callable[[Input], Awaitable[Output]]
    final_renderer: Callable[[dict[str, object]], str] | None = None

    def validate(self, arguments: dict[str, object]) -> Input:
        return self.input_model.model_validate(arguments)

    async def execute(self, arguments: Input) -> dict[str, object]:
        # Revalidate instances as well as dictionaries before releasing an observation.
        result = self.output_model.model_validate(await self.handler(arguments))
        return result.model_dump(mode="json")


SYNTHETIC_TOOLS = (
    ToolSpec(
        "period_history",
        "Retrieve invented period observations, never account records.",
        HistoryWindow,
        HistoryResult,
        period_history,
    ),
    ToolSpec(
        "cycle_intervals",
        "Calculate observed start-to-start gaps; gaps do not prove unlogged periods absent.",
        HistoryWindow,
        IntervalResult,
        cycle_intervals,
    ),
    ToolSpec(
        "period_durations",
        "Calculate inclusive observed durations; missing ends remain unknown.",
        HistoryWindow,
        DurationResult,
        period_durations,
    ),
    ToolSpec(
        "historical_patterns",
        "Describe historical counts and gap range only, without clinical interpretation or predictions.",
        HistoryWindow,
        PatternResult,
        historical_patterns,
    ),
)


class ToolRegistry:
    def __init__(self, tools: tuple[ToolSpec, ...] = SYNTHETIC_TOOLS) -> None:
        entries = {tool.name: tool for tool in tools}
        if len(entries) != len(tools) or any(
            not name.isidentifier() or len(name) > 64 for name in entries
        ):
            raise ValueError("Invalid or duplicate tool registration.")
        self._tools = MappingProxyType(entries)

    @classmethod
    def combine(cls, *registries: "ToolRegistry") -> "ToolRegistry":
        """Compose trusted registries without widening any workflow allowlist."""
        return cls(
            tuple(tool for registry in registries for tool in registry._tools.values())
        )

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def requires_grounding(self, allowed: frozenset[str]) -> bool:
        return any(
            tool.final_renderer is not None
            for name, tool in self._tools.items()
            if name in allowed
        )

    def render_final(self, observations: list[dict[str, object]]) -> str | None:
        for observation in reversed(observations):
            tool_name = observation.get("tool")
            if not isinstance(tool_name, str):
                continue
            tool = self._tools.get(tool_name)
            if tool is not None and tool.final_renderer is not None:
                return tool.final_renderer(observation["result"])
        return None

    def catalog(self, allowed: frozenset[str]) -> list[dict[str, object]]:
        if allowed - self._tools.keys():
            raise ValueError("Unknown trusted tool permission.")
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_model.model_json_schema(),
                "output_schema": tool.output_model.model_json_schema(),
            }
            for tool in self._tools.values()
            if tool.name in allowed
        ]

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self._tools)
