"""Opt-in tools bound only to validated, invented symptom and bleeding histories."""

import json
from typing import Annotated

from pydantic import Field

from app.agent_tools import ToolModel, ToolRegistry, ToolSpec
from app.symptom_analytics import (
    BleedingAnalyticsResult,
    SymptomAnalyticsResult,
    SyntheticBleedingHistory,
    SyntheticSymptomHistory,
    analyze_bleeding,
    analyze_symptoms,
)


class AnalyticsWindow(ToolModel):
    recent_count: Annotated[int, Field(ge=1, le=12)] = 12


def render_symptoms(result: SymptomAnalyticsResult) -> str:
    result = SymptomAnalyticsResult.model_validate(result)
    lines = [
        "Synthetic symptom summary; counts describe submitted entries, not symptom-free days.",
        f"Recorded entries: {result.observation_count}.",
    ]
    for item in result.kind_summaries:
        if item.report_count == 0:
            continue
        values = (
            ", ".join(f"{entry.value}: {entry.count}" for entry in item.severity_values)
            or "none reported"
        )
        lines.append(
            f"{item.kind}: {item.report_count}/{item.report_denominator} entries; "
            f"reported scores known for {item.severity_known_count}/"
            f"{item.severity_denominator} entries ({values}); "
            f"score missing for {item.severity_missing_count}."
        )
    for item in result.comparisons:
        lines.append(
            f"{item.kind}: latest recorded score {item.current_score}; "
            f"previous different-day recorded score {item.previous_score}; "
            f"difference {item.difference:+d} across {item.compared_record_count}/"
            f"{item.denominator} compared records. This describes reports only."
        )
    return "\n".join(lines)


def render_bleeding(result: BleedingAnalyticsResult) -> str:
    result = BleedingAnalyticsResult.model_validate(result)
    flow = (
        ", ".join(
            f"{item.value}: {item.count}" for item in result.flow_values if item.count
        )
        or "none recorded"
    )
    leakage = (
        ", ".join(f"{item.value}: {item.count}" for item in result.leakage_values)
        or "none recorded"
    )
    lines = [
        "Synthetic bleeding summary; values count submitted entries and are not clinical measures.",
        f"Recorded entries: {result.observation_count}.",
        (
            f"Flow reported: {result.flow_reported_count}/{result.flow_denominator} entries; "
            f"{flow}; missing field {result.flow_missing_count}. Explicit 'unknown' is "
            "a reported category, distinct from a missing field."
        ),
        (
            f"Overflow: true {result.overflow_true_count}, false {result.overflow_false_count}, "
            f"missing {result.overflow_missing_count} of {result.overflow_denominator} entries."
        ),
        (
            f"Leakage counts: {result.leakage_known_count}/{result.leakage_denominator} known; "
            f"reported values {leakage}; missing {result.leakage_missing_count}. "
            "Values are not summed across entries."
        ),
        (
            f"Product-change counts: {result.product_change_known_count}/"
            f"{result.product_change_denominator} entries; missing "
            f"{result.product_change_missing_count}. Compatible comparisons: "
            f"{result.product_comparison_count}/"
            f"{result.product_comparison_candidate_count} candidate count observations."
        ),
    ]
    if result.leakage_comparison is not None:
        item = result.leakage_comparison
        lines.append(
            f"Leakage count comparison: {item.current_count} versus the previous "
            f"non-overlapping {item.observation_minutes}-minute observation "
            f"({item.previous_count}); difference {item.difference:+d} across "
            f"{item.compared_record_count}/{item.denominator} compared records."
        )
    for item in result.product_comparisons:
        lines.append(
            f"{item.product_type} product-change count: {item.current_count} versus "
            f"the previous non-overlapping {item.observation_minutes}-minute "
            f"observation ({item.previous_count}); difference {item.difference:+d} "
            f"across {item.compared_record_count}/{item.denominator} compared records."
        )
    return "\n".join(lines)


def synthetic_symptom_analytics_registry(
    history: SyntheticSymptomHistory,
) -> ToolRegistry:
    fixture = SyntheticSymptomHistory.model_validate(history)

    async def summarize(arguments: AnalyticsWindow) -> SymptomAnalyticsResult:
        window = SyntheticSymptomHistory(
            observations=fixture.observations[-arguments.recent_count :]
        )
        return analyze_symptoms(window)

    def explain(payload: dict[str, object]) -> str:
        result = SymptomAnalyticsResult.model_validate_json(json.dumps(payload))
        return render_symptoms(result)

    return ToolRegistry(
        (
            ToolSpec(
                "symptom_analytics",
                "Summarize bounded synthetic symptom report counts and entered scores by kind. "
                "Describe recorded entries only; do not infer symptom-free days or clinical meaning.",
                AnalyticsWindow,
                SymptomAnalyticsResult,
                summarize,
                final_renderer=explain,
            ),
        )
    )


def synthetic_bleeding_analytics_registry(
    history: SyntheticBleedingHistory,
) -> ToolRegistry:
    fixture = SyntheticBleedingHistory.model_validate(history)

    async def summarize(arguments: AnalyticsWindow) -> BleedingAnalyticsResult:
        window = SyntheticBleedingHistory(
            observations=fixture.observations[-arguments.recent_count :]
        )
        return analyze_bleeding(window)

    def explain(payload: dict[str, object]) -> str:
        result = BleedingAnalyticsResult.model_validate_json(json.dumps(payload))
        return render_bleeding(result)

    return ToolRegistry(
        (
            ToolSpec(
                "bleeding_analytics",
                "Summarize bounded synthetic flow, overflow, leakage and windowed product-change "
                "report entries. Do not sum overlapping windows, calculate rates or infer clinical meaning.",
                AnalyticsWindow,
                BleedingAnalyticsResult,
                summarize,
                final_renderer=explain,
            ),
        )
    )
