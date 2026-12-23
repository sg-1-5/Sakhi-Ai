import asyncio
import json
from datetime import date, timedelta
from uuid import UUID

import pytest

from app.agent_experiment import SyntheticToolWorkflow
from app.analytics_tools import synthetic_page_analytics_registry
from app.graph_experiment import URGENT_REPLY
from app.history_adapter import SyntheticCycleHistoryPage, adapt_synthetic_pages
from app.inference import InferenceBudget, InferenceCall, ProviderReply


def period(day: date, *, end: date | None = None, id_num: int = 1, revision: int = 1):
    return {
        "id": UUID(int=id_num),
        "start_date": day,
        "end_date": end,
        "timezone": "Asia/Kolkata",
        "source": "manual",
        "revision": revision,
    }


def page(items, cursor=None):
    return SyntheticCycleHistoryPage(
        provenance="synthetic_fixture", items=tuple(items), next_cursor=cursor
    )


def newest_pages(count=14):
    items = [
        period(date(2025, 1, 1) + timedelta(days=28 * i), end=None, id_num=i + 1)
        for i in range(count)
    ]
    newest = list(reversed(items))
    return [page(newest[:5], "page-2"), page(newest[5:10], "page-3"), page(newest[10:])]


def test_multi_page_selection_is_capped_then_reordered_chronologically():
    result = adapt_synthetic_pages(
        newest_pages(), as_of=date(2026, 1, 1), requested_count=12
    )
    assert result.status == "ready"
    assert result.selected_count == 12
    assert result.analytics.observations == 12
    assert result.analytics.intervals_days == (28,) * 11
    assert result.analytics.durations_days == (None,) * 12
    assert result.analytics.as_of == date(2026, 1, 1)


def test_boundary_count_selects_exact_newest_rows_and_preserves_unknown_end():
    starts = [date(2025, 1, 1), date(2025, 1, 21), date(2025, 2, 20), date(2025, 3, 10)]
    rows = [period(start, id_num=i + 1) for i, start in enumerate(starts)]
    result = adapt_synthetic_pages(
        [page(list(reversed(rows)))], as_of=date(2026, 1, 1), requested_count=2
    )
    assert result.analytics.observations == 2
    assert result.analytics.intervals_days == (18,)
    assert result.analytics.durations_days == (None, None)


def test_empty_history_is_explicit_and_analyzable():
    result = adapt_synthetic_pages([page([])], as_of=date(2026, 1, 1))
    assert result.status == "empty"
    assert result.selected_count == 0
    assert result.analytics.observations == 0
    assert result.analytics.estimate.status == "insufficient_history"


def test_missing_required_start_date_is_rejected_as_invalid_page():
    bad = {
        "id": UUID(int=1),
        "end_date": None,
        "timezone": "Asia/Kolkata",
        "source": "manual",
        "revision": 1,
    }
    result = adapt_synthetic_pages(
        [{"provenance": "synthetic_fixture", "items": [bad], "next_cursor": None}],
        as_of=date(2026, 1, 1),
    )
    assert result.status == "rejected"
    assert result.issues[0].code == "invalid_page"


def test_page_order_violation_fails_closed():
    rows = [period(date(2025, 1, 1), id_num=1), period(date(2025, 2, 1), id_num=2)]
    result = adapt_synthetic_pages([page(rows)], as_of=date(2026, 1, 1))
    assert result.status == "rejected"
    assert result.issues[0].code == "invalid_ordering"
    assert result.analytics is None


def test_raw_page_order_violation_is_not_hidden_by_identical_repeat():
    march = period(date(2025, 3, 1), id_num=3)
    february = period(date(2025, 2, 1), id_num=2)
    january = period(date(2025, 1, 1), id_num=1)
    result = adapt_synthetic_pages(
        [page([march, february]), page([march, january])],
        as_of=date(2026, 1, 1),
    )
    assert result.status == "rejected"
    assert result.issues[0].code == "invalid_ordering"
    assert result.analytics is None


def test_identical_duplicate_across_mutable_pages_is_counted_and_removed():
    repeated = period(date(2025, 2, 1), id_num=2)
    result = adapt_synthetic_pages(
        [page([repeated]), page([repeated, period(date(2025, 1, 1), id_num=1)])],
        as_of=date(2026, 1, 1),
    )
    assert result.status == "ready"
    assert result.duplicate_count == 1
    assert result.selected_count == 2
    assert result.analytics.intervals_days == (31,)


def test_correctly_ordered_pages_accept_identical_boundary_repeat():
    march = period(date(2025, 3, 1), id_num=3)
    february = period(date(2025, 2, 1), id_num=2)
    january = period(date(2025, 1, 1), id_num=1)
    result = adapt_synthetic_pages(
        [page([march, february]), page([february, january])],
        as_of=date(2026, 1, 1),
    )
    assert result.status == "ready"
    assert result.duplicate_count == 1
    assert result.selected_count == 3
    assert result.analytics.intervals_days == (31, 28)


def test_revised_duplicate_between_pages_is_rejected():
    day = date(2025, 2, 1)
    result = adapt_synthetic_pages(
        [page([period(day, id_num=2)]), page([period(day, id_num=2, revision=2)])],
        as_of=date(2026, 1, 1),
    )
    assert result.status == "rejected"
    assert result.issues[0].code == "conflicting_duplicate"
    assert result.analytics is None


@pytest.mark.parametrize("requested", [0, 13, True, "4"])
def test_requested_count_is_strict_and_bounded(requested):
    with pytest.raises(ValueError):
        adapt_synthetic_pages([], as_of=date(2026, 1, 1), requested_count=requested)


def test_as_of_must_be_a_trusted_date_value():
    with pytest.raises(ValueError):
        adapt_synthetic_pages([], as_of="2026-01-01")


class Selector:
    def __init__(self, *decisions):
        self.decisions = iter(decisions)

    def prepare(self, _system, _content, _schema):
        async def send(_cap):
            return ProviderReply(json.dumps(next(self.decisions)))

        return InferenceCall("mock", "synthetic-adapter-test", send, local=True)


def decision_tool():
    return {"kind": "tool", "name": "cycle_analytics", "arguments": {}}


def decision_final():
    return {
        "kind": "final",
        "answer": {
            "response_text": "Explain the calculated observations.",
            "language": "en",
            "intent": "education",
            "requires_professional_care": False,
        },
    }


def test_page_registry_uses_existing_safety_permissions_and_shared_budget():
    pages = newest_pages(4)
    registry = synthetic_page_analytics_registry(pages, as_of=date(2026, 1, 1))

    async def run(model, **kwargs):
        content = kwargs.pop("content", "Describe the synthetic history.")
        return await SyntheticToolWorkflow(
            model.prepare, registry=registry, **kwargs
        ).ainvoke(content)

    success = asyncio.run(run(Selector(decision_tool(), decision_final())))
    assert success["route"] == "general"
    assert "Cycle mean: 28.0" in success["reply"]
    denied = asyncio.run(run(Selector(decision_tool()), allowed_tools=frozenset()))
    assert denied["failure"] == "tool_denied"
    urgent = asyncio.run(
        run(
            Selector(),
            budget=InferenceBudget(max_calls=0),
            content="I fainted after heavy bleeding.",
        )
    )
    assert urgent == {"route": "urgent", "reply": URGENT_REPLY}
    exhausted = asyncio.run(
        run(
            Selector(decision_tool(), decision_final()),
            budget=InferenceBudget(max_calls=1),
        )
    )
    assert exhausted["failure"] == "budget_exhausted"
