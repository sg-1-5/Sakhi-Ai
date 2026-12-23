import asyncio
from dataclasses import replace
from datetime import date

import pytest
from pydantic import ValidationError

from app.agent_tools import (
    SYNTHETIC_TOOLS,
    DurationResult,
    HistoryWindow,
    ToolRegistry,
    cycle_intervals,
    historical_patterns,
    period_durations,
    period_history,
)


@pytest.mark.parametrize("count", [1, 2, 3, 4, 12])
def test_synthetic_calculations(count):
    async def run():
        window = HistoryWindow(recent_count=count)
        history = await period_history(window)
        n = min(count, 4)
        assert len(history.periods) == n
        assert history.periods[-1].start == date(2026, 3, 26)
        assert history.periods[-1].end is None
        intervals = await cycle_intervals(window)
        assert intervals.intervals_days == [28] * (n - 1)
        duration = await period_durations(window)
        assert duration.durations_days == [5] * (n - 1) + [None]
        summary = await historical_patterns(window)
        assert summary.observations == n
        assert summary.interval_count == n - 1
        assert summary.minimum_interval_days == (28 if n > 1 else None)
        assert summary.maximum_interval_days == (28 if n > 1 else None)
        assert summary.completed_periods == n - 1
        assert summary.unknown_durations == 1
        # Earlier February-to-March dates cross a month boundary inclusively.
        assert (await period_durations(HistoryWindow())).durations_days == [
            5,
            5,
            5,
            None,
        ]

    asyncio.run(run())


@pytest.mark.parametrize(
    "arguments",
    [
        {"recent_count": 0},
        {"recent_count": 13},
        {"recent_count": True},
        {"recent_count": "2"},
        {"recent_count": 2.0},
        {"recent_count": None},
        {"account_id": "synthetic-other"},
        {"subject": "synthetic-other"},
        {"permissions": ["all"]},
        {"max_calls": 999},
        {"periods": []},
        {"database_url": "synthetic"},
        {"fixture": "other"},
    ],
)
def test_arguments_are_strict_and_have_no_authority_fields(arguments):
    for tool in SYNTHETIC_TOOLS:
        with pytest.raises(ValidationError):
            tool.validate(arguments)


def test_registry_catalog_is_allowlisted_and_duplicate_safe():
    registry = ToolRegistry()
    assert registry.names == frozenset(tool.name for tool in SYNTHETIC_TOOLS)
    assert registry.get("__import__") is None
    assert registry.catalog(frozenset()) == []
    for entry in registry.catalog(registry.names):
        assert entry["input_schema"]["additionalProperties"] is False
        assert entry["output_schema"]["additionalProperties"] is False
    with pytest.raises(ValueError):
        ToolRegistry((SYNTHETIC_TOOLS[0], SYNTHETIC_TOOLS[0]))
    with pytest.raises(ValueError):
        registry.catalog(frozenset({"unknown"}))


@pytest.mark.parametrize(
    "bad",
    [
        {"durations_days": ["5"]},
        {"durations_days": [-1]},
        {"durations_days": [True]},
        {"durations_days": [5] * 13},
        {"durations_days": [5], "account_id": "synthetic"},
        DurationResult.model_construct(durations_days=[-1]),
    ],
)
def test_invalid_tool_outputs_cannot_be_released(bad):
    async def handler(_arguments):
        return bad

    tool = replace(SYNTHETIC_TOOLS[2], handler=handler)
    with pytest.raises(ValidationError):
        asyncio.run(tool.execute(tool.validate({})))


def test_results_are_fresh_and_fixture_is_not_mutated():
    async def run():
        tool = SYNTHETIC_TOOLS[0]
        first = await tool.execute(tool.validate({}))
        first["periods"].clear()
        second = await tool.execute(tool.validate({}))
        assert len(second["periods"]) == 4

    asyncio.run(run())
