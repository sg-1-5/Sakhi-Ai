"""Opt-in analytics registry; fixtures and observation clock are trusted code inputs."""

import json

from app.agent_tools import HistoryWindow, ToolRegistry, ToolSpec
from app.cycle_analytics import (
    AnalyticsResult,
    SyntheticHistory,
    analyze_cycles,
    render_analytics,
)


def synthetic_analytics_registry(history: SyntheticHistory) -> ToolRegistry:
    # Freeze a validated copy: no mutable caller-owned containers or model fixture selector.
    fixture = SyntheticHistory.model_validate(history)

    async def analytics(arguments: HistoryWindow) -> AnalyticsResult:
        window = SyntheticHistory(
            as_of=fixture.as_of,
            periods=fixture.periods[-arguments.recent_count :],
            comparison=fixture.comparison,
        )
        return analyze_cycles(window)

    def explain(payload: dict[str, object]) -> str:
        # Tool serialization uses JSON dates; validate in JSON mode on the way back.
        result = AnalyticsResult.model_validate_json(json.dumps(payload))
        return render_analytics(result)

    return ToolRegistry(
        (
            ToolSpec(
                "cycle_analytics",
                "Calculate this trusted synthetic fixture's history, variability, experimental "
                "uncalibrated next-start baseline and descriptive comparisons. Missing values stay unknown. "
                "Requires this tool before a final answer; the application renders its calculated evidence.",
                HistoryWindow,
                AnalyticsResult,
                analytics,
                final_renderer=explain,
            ),
        )
    )
