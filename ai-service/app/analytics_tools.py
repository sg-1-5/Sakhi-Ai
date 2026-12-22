"""Opt-in analytics registry; fixtures and observation clock are trusted code inputs."""

import json
from datetime import date

from app.agent_tools import HistoryWindow, ToolRegistry, ToolSpec
from app.cycle_analytics import (
    AnalyticsResult,
    SyntheticHistory,
    analyze_cycles,
    render_analytics,
)
from app.history_adapter import SyntheticCycleHistoryPage, adapt_synthetic_pages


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


def synthetic_page_analytics_registry(
    pages: tuple[SyntheticCycleHistoryPage, ...] | list[SyntheticCycleHistoryPage],
    *,
    as_of: date,
) -> ToolRegistry:
    """Bind validated synthetic pages and trusted clock to the existing tool workflow."""
    trusted_pages = tuple(
        SyntheticCycleHistoryPage.model_validate(page) for page in pages
    )

    async def analytics(arguments: HistoryWindow) -> AnalyticsResult:
        result = adapt_synthetic_pages(
            trusted_pages, as_of=as_of, requested_count=arguments.recent_count
        )
        if result.analytics is None:
            raise ValueError("synthetic history pages are inconsistent")
        return AnalyticsResult.model_validate(result.analytics)

    def render(value: object) -> str:
        return render_analytics(AnalyticsResult.model_validate_json(json.dumps(value)))

    return ToolRegistry(
        (
            ToolSpec(
                "cycle_analytics",
                "Calculate bounded observations from these trusted synthetic pages.",
                HistoryWindow,
                AnalyticsResult,
                analytics,
                final_renderer=render,
            ),
        )
    )
