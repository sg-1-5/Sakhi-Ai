import asyncio
import json
from dataclasses import replace
from datetime import date

import pytest
from pydantic import ValidationError

from app.agent_experiment import AgentLimits, SyntheticToolWorkflow
from app.agent_tools import ToolRegistry
from app.graph_experiment import FALLBACK_REPLY, URGENT_REPLY
from app.inference import InferenceBudget, InferenceCall, ProviderReply
from app.symptom_analytics import (
    BleedingObservation,
    SymptomObservation,
    SyntheticBleedingHistory,
    SyntheticSymptomHistory,
    analyze_bleeding,
    analyze_symptoms,
)
from app.symptom_analytics_fixtures import SYNTHETIC_BLEEDING, SYNTHETIC_SYMPTOMS
from app.symptom_analytics_tools import (
    render_bleeding,
    render_symptoms,
    synthetic_bleeding_analytics_registry,
    synthetic_symptom_analytics_registry,
)


def minute(day: date, start: int) -> int:
    return day.toordinal() * 1440 + start


def test_symptom_summary_counts_entries_and_keeps_missing_distinct_from_zero():
    history = SyntheticSymptomHistory(
        observations=(
            SymptomObservation(day=date(2026, 1, 1), kind="cramps", severity=0),
            SymptomObservation(day=date(2026, 1, 1), kind="cramps"),
            SymptomObservation(day=date(2026, 1, 2), kind="cramps", severity=5),
            SymptomObservation(day=date(2026, 1, 2), kind="mood"),
        )
    )
    result = analyze_symptoms(history)
    cramps = next(item for item in result.kind_summaries if item.kind == "cramps")
    assert (cramps.report_count, cramps.report_denominator) == (3, 4)
    assert (cramps.severity_known_count, cramps.severity_missing_count) == (2, 1)
    assert [(item.value, item.count) for item in cramps.severity_values] == [
        (0, 1),
        (5, 1),
    ]
    assert result.comparisons[0].current_score == 5
    assert result.comparisons[0].previous_score == 0
    assert result.comparisons[0].difference == 5
    assert "symptom-free days" in render_symptoms(result)


def test_empty_symptoms_have_zero_denominators_and_no_comparison():
    result = analyze_symptoms(SyntheticSymptomHistory(observations=()))
    assert result.observation_count == 0
    assert result.comparisons == ()
    assert all(item.report_denominator == 0 for item in result.kind_summaries)


def test_same_day_latest_severity_comparison_is_withheld_when_order_is_ambiguous():
    history = SyntheticSymptomHistory(
        observations=(
            SymptomObservation(day=date(2026, 1, 1), kind="pain", severity=2),
            SymptomObservation(day=date(2026, 1, 2), kind="pain", severity=4),
            SymptomObservation(day=date(2026, 1, 2), kind="pain", severity=7),
        )
    )
    assert analyze_symptoms(history).comparisons == ()


@pytest.mark.parametrize(
    "rows",
    [
        (
            SymptomObservation(day=date(2026, 1, 2), kind="pain"),
            SymptomObservation(day=date(2026, 1, 1), kind="pain"),
        ),
        ({"day": date(2026, 1, 1), "kind": "cramps", "note": "private"},),
        ({"day": date(2026, 1, 1), "kind": "cramps", "severity": True},),
        ({"day": date(2026, 1, 1), "kind": "cramps", "severity": 11},),
    ],
)
def test_symptom_validation_rejects_bad_order_extra_fields_and_bad_scores(rows):
    with pytest.raises(ValidationError):
        SyntheticSymptomHistory.model_validate({"observations": rows})


def test_bleeding_coverage_distinguishes_missing_unknown_zero_and_false():
    history = SyntheticBleedingHistory(
        observations=(
            BleedingObservation(
                day=date(2026, 1, 1), flow="unknown", overflow=False, leakage_count=0
            ),
            BleedingObservation(
                day=date(2026, 1, 2), flow="light", overflow=True, leakage_count=2
            ),
        )
    )
    result = analyze_bleeding(history)
    assert (
        result.flow_reported_count,
        result.flow_missing_count,
        result.flow_denominator,
    ) == (2, 0, 2)
    flow = {item.value: item.count for item in result.flow_values}
    assert flow["unknown"] == flow["light"] == 1
    assert (result.overflow_true_count, result.overflow_false_count) == (1, 1)
    assert result.overflow_missing_count == 0
    assert [(item.value, item.count) for item in result.leakage_values] == [
        (0, 1),
        (2, 1),
    ]
    assert (result.leakage_known_count, result.leakage_missing_count) == (2, 0)
    rendered = render_bleeding(result)
    assert "Explicit 'unknown' is a reported category" in rendered
    assert "false 1" in rendered
    assert "0: 1" in rendered
    assert "not summed across entries" in rendered


def test_product_change_requires_complete_valid_window():
    with pytest.raises(ValidationError):
        BleedingObservation(
            day=date(2026, 1, 1), product_type="pad", product_change_count=0
        )
    with pytest.raises(ValidationError):
        BleedingObservation(
            day=date(2026, 1, 1),
            product_type="pad",
            product_change_count=1,
            window_start_minute=minute(date(2026, 1, 1), 0),
        )
    with pytest.raises(ValidationError):
        BleedingObservation(
            day=date(2026, 1, 1),
            product_type="pad",
            product_change_count=1,
            window_start_minute=minute(date(2026, 1, 1), 0),
            observation_minutes=0,
        )
    with pytest.raises(ValidationError):
        BleedingObservation(
            day=date(2026, 1, 1),
            product_type="pad",
            product_change_count=1,
            window_start_minute=minute(date(2026, 1, 2), 0),
            observation_minutes=60,
        )


@pytest.mark.parametrize(
    "fields",
    [
        {"flow": "medium"},
        {"overflow": 0},
        {"leakage_count": True},
        {"leakage_count": 101},
        {"product_type": "unknown"},
        {
            "product_change_count": 101,
            "window_start_minute": 100,
            "observation_minutes": 5,
        },
        {"note": "private"},
    ],
)
def test_bleeding_validation_rejects_invalid_categories_types_ranges_and_notes(fields):
    with pytest.raises(ValidationError):
        BleedingObservation(day=date(2026, 1, 1), **fields)


def test_bleeding_observation_requires_at_least_one_reported_measure():
    with pytest.raises(ValidationError, match="reported measure"):
        BleedingObservation(day=date(2026, 1, 1))


def test_product_and_leakage_comparisons_match_type_duration_and_disjoint_windows():
    day1, day2 = date(2026, 1, 1), date(2026, 1, 2)
    history = SyntheticBleedingHistory(
        observations=(
            BleedingObservation(
                day=day1,
                leakage_count=1,
                product_type="pad",
                product_change_count=2,
                window_start_minute=minute(day1, 60),
                observation_minutes=60,
            ),
            BleedingObservation(
                day=day1,
                leakage_count=4,
                product_type="cup",
                product_change_count=8,
                window_start_minute=minute(day1, 180),
                observation_minutes=120,
            ),
            BleedingObservation(
                day=day2,
                leakage_count=0,
                product_type="pad",
                product_change_count=0,
                window_start_minute=minute(day2, 60),
                observation_minutes=60,
            ),
        )
    )
    result = analyze_bleeding(history)
    assert result.leakage_comparison is not None
    assert result.leakage_comparison.current_count == 0
    assert result.leakage_comparison.previous_count == 1
    assert result.leakage_comparison.difference == -1
    assert result.leakage_comparison.denominator == 1
    assert len(result.product_comparisons) == 1
    assert result.product_comparisons[0].product_type == "pad"
    assert result.product_comparisons[0].current_count == 0
    assert result.product_comparisons[0].previous_count == 2
    assert result.product_comparisons[0].observation_minutes == 60


def test_other_product_type_is_not_used_for_compatible_comparison():
    day1, day2 = date(2026, 1, 1), date(2026, 1, 2)
    history = SyntheticBleedingHistory(
        observations=(
            BleedingObservation(
                day=day1,
                product_type="other",
                product_change_count=2,
                window_start_minute=minute(day1, 60),
                observation_minutes=60,
            ),
            BleedingObservation(
                day=day2,
                product_type="other",
                product_change_count=3,
                window_start_minute=minute(day2, 60),
                observation_minutes=60,
            ),
        )
    )
    result = analyze_bleeding(history)
    assert result.product_change_known_count == 2
    assert result.product_comparison_candidate_count == 0
    assert result.product_comparisons == ()


def test_overlapping_windows_are_never_compared_or_combined():
    day = date(2026, 1, 1)
    history = SyntheticBleedingHistory(
        observations=(
            BleedingObservation(
                day=day,
                leakage_count=1,
                product_type="pad",
                product_change_count=2,
                window_start_minute=minute(day, 60),
                observation_minutes=120,
            ),
            BleedingObservation(
                day=day,
                leakage_count=3,
                product_type="pad",
                product_change_count=4,
                window_start_minute=minute(day, 120),
                observation_minutes=120,
            ),
        )
    )
    result = analyze_bleeding(history)
    assert result.leakage_comparison is None
    assert result.product_comparisons == ()
    assert result.product_change_known_count == 2
    assert result.product_comparison_candidate_count == 2
    assert result.product_comparison_count == 0


def test_overlapping_windows_across_midnight_are_never_compared():
    day1, day2 = date(2026, 1, 1), date(2026, 1, 2)
    history = SyntheticBleedingHistory(
        observations=(
            BleedingObservation(
                day=day1,
                leakage_count=1,
                product_type="pad",
                product_change_count=2,
                window_start_minute=minute(day1, 1380),
                observation_minutes=120,
            ),
            BleedingObservation(
                day=day2,
                leakage_count=3,
                product_type="pad",
                product_change_count=4,
                window_start_minute=minute(day2, 0),
                observation_minutes=120,
            ),
        )
    )
    result = analyze_bleeding(history)
    assert result.leakage_comparison is None
    assert result.product_comparisons == ()


def test_bleeding_validation_rejects_out_of_order_records_and_windows():
    day1, day2 = date(2026, 1, 1), date(2026, 1, 2)
    with pytest.raises(ValidationError):
        SyntheticBleedingHistory(
            observations=(
                BleedingObservation(day=day2, flow="light"),
                BleedingObservation(day=day1, flow="light"),
            )
        )
    with pytest.raises(ValidationError):
        SyntheticBleedingHistory(
            observations=(
                BleedingObservation(
                    day=day1,
                    window_start_minute=minute(day1, 180),
                    observation_minutes=60,
                ),
                BleedingObservation(
                    day=day1,
                    window_start_minute=minute(day1, 60),
                    observation_minutes=60,
                ),
            )
        )


def test_empty_bleeding_has_explicit_zero_coverage():
    result = analyze_bleeding(SyntheticBleedingHistory(observations=()))
    assert result.observation_count == 0
    assert result.flow_denominator == result.overflow_denominator == 0
    assert result.leakage_denominator == result.product_change_denominator == 0
    assert result.leakage_values == ()


class Model:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def prepare(self, system, content, _schema):
        self.requests.append((system, json.loads(content)))

        async def send(_cap):
            return ProviderReply(json.dumps(next(self.responses)))

        return InferenceCall(
            "mock", "synthetic-health-analytics-test", send, local=True
        )


def tool(name, **arguments):
    return {"kind": "tool", "name": name, "arguments": arguments}


def final():
    return {
        "kind": "final",
        "answer": {
            "response_text": "Claim a diagnosis and invent values.",
            "language": "en",
            "intent": "education",
            "requires_professional_care": False,
        },
    }


def run(model, registry, **options):
    workflow = SyntheticToolWorkflow(model.prepare, registry=registry, **options)
    return asyncio.run(
        workflow.ainvoke("Describe these invented observations.")
    ), workflow


@pytest.mark.parametrize(
    ("registry", "name", "expected"),
    [
        (
            synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS),
            "symptom_analytics",
            "Synthetic symptom summary",
        ),
        (
            synthetic_bleeding_analytics_registry(SYNTHETIC_BLEEDING),
            "bleeding_analytics",
            "Synthetic bleeding summary",
        ),
    ],
)
def test_tool_workflow_uses_deterministic_grounded_renderer(registry, name, expected):
    model = Model(tool(name), final())
    result, _ = run(model, registry)
    assert result["route"] == "general"
    assert expected in result["reply"]
    assert "Claim a diagnosis" not in result["reply"]
    assert "You" not in result["reply"]


def test_analytics_tools_are_opt_in_and_permissions_precede_execution():
    registry = synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS)
    assert "symptom_analytics" not in ToolRegistry().names
    model = Model(tool("symptom_analytics"))
    result, _ = run(model, registry, allowed_tools=frozenset())
    assert result["failure"] == "tool_denied"
    assert model.requests[0][1]["observations"] == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"recent_count": True},
        {"recent_count": 13},
        {"account_id": "synthetic-account"},
        {"notes": "private"},
        {"fixture": "another"},
    ],
)
def test_model_cannot_choose_identity_fixture_or_unbounded_input(arguments):
    model = Model(tool("symptom_analytics", **arguments))
    result, _ = run(model, synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS))
    assert result["failure"] == "invalid_arguments"
    assert len(model.requests) == 1


def test_urgent_routing_precedes_analytics_and_model_calls():
    class NoCalls:
        def prepare(self, *_args):
            raise AssertionError("model must not run")

    workflow = SyntheticToolWorkflow(
        NoCalls().prepare,
        registry=synthetic_bleeding_analytics_registry(SYNTHETIC_BLEEDING),
        budget=InferenceBudget(max_calls=0),
    )
    assert asyncio.run(workflow.ainvoke("Heavy bleeding and I fainted.")) == {
        "route": "urgent",
        "reply": URGENT_REPLY,
    }


def test_shared_inference_budget_and_safe_fallback_are_preserved():
    model = Model(tool("symptom_analytics"), final())
    result, workflow = run(
        model,
        synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS),
        budget=InferenceBudget(max_calls=1),
    )
    assert result["failure"] == "budget_exhausted"
    assert result["reply"] == FALLBACK_REPLY
    assert workflow.metrics.snapshot().counters["model_calls"] == 1


def test_fixture_outputs_exclude_notes_identity_and_unrelated_metadata():
    model = Model(tool("symptom_analytics"), final())
    result, _ = run(
        model,
        synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS),
    )
    assert "id" not in result["reply"]
    assert "account" not in result["reply"]
    feedback = json.dumps(model.requests[1][1]["observations"])
    assert "note" not in feedback
    assert "account_id" not in feedback
    assert '"id"' not in feedback


def test_tool_execution_deadline_still_cancels_late_analytics_result():
    async def delayed(_arguments):
        await asyncio.sleep(0.05)
        return analyze_symptoms(SYNTHETIC_SYMPTOMS)

    original = synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS).get(
        "symptom_analytics"
    )
    assert original is not None
    registry = ToolRegistry((replace(original, handler=delayed),))
    result, _ = run(
        Model(tool("symptom_analytics")),
        registry,
        limits=AgentLimits(max_duration_seconds=0.01),
    )
    assert result["failure"] == "execution_timeout"
    assert result["reply"] == FALLBACK_REPLY
