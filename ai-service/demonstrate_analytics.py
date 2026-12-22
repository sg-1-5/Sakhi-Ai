"""Offline Sprint 4B: trusted fixtures, a canned selector, no network clients."""

import asyncio
import json

from app.agent_experiment import SyntheticToolWorkflow
from app.analytics_fixtures import SYNTHETIC_HISTORIES
from app.analytics_tools import synthetic_analytics_registry
from app.inference import InferenceCall, ProviderReply


class AnalyticsSelector:
    """Protocol demonstration, not evidence of real model reasoning quality."""

    def prepare(self, _system: str, content: str, _schema: dict) -> InferenceCall:
        async def send(_cap: int | None) -> ProviderReply:
            if not json.loads(content)["observations"]:
                selection = {"kind": "tool", "name": "cycle_analytics", "arguments": {}}
            else:
                selection = {
                    "kind": "final",
                    "answer": {
                        "response_text": "Explain the calculated synthetic observations.",
                        "language": "en",
                        "intent": "education",
                        "requires_professional_care": False,
                    },
                }
            return ProviderReply(json.dumps(selection))

        return InferenceCall("mock", "synthetic-analytics-demo", send, local=True)


async def demonstrate() -> list[dict]:
    reports = []
    for name, fixture in SYNTHETIC_HISTORIES.items():
        workflow = SyntheticToolWorkflow(
            AnalyticsSelector().prepare,
            registry=synthetic_analytics_registry(fixture),
            allowed_tools=frozenset({"cycle_analytics"}),
        )
        result = await workflow.ainvoke(
            "Describe this invented cycle history and its calculated baseline."
        )
        snapshot = workflow.metrics.snapshot()
        reports.append(
            {
                "scenario": name,
                "result": result,
                "model_calls": snapshot.counters.get("model_calls", 0),
                "estimated_external_api_usd": str(snapshot.estimated_api_cost),
            }
        )
    return reports


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demonstrate()), indent=2))
