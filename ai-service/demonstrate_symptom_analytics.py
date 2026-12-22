"""Run offline Sprint 4D examples through the synthetic agent and local canned model."""

import asyncio
import json

from app.agent_experiment import SyntheticToolWorkflow
from app.graph_experiment import FALLBACK_REPLY, URGENT_REPLY
from app.inference import InferenceCall, ProviderReply
from app.symptom_analytics_fixtures import SYNTHETIC_BLEEDING, SYNTHETIC_SYMPTOMS
from app.symptom_analytics_tools import (
    synthetic_bleeding_analytics_registry,
    synthetic_symptom_analytics_registry,
)


class CannedModel:
    def __init__(self, tool_name: str) -> None:
        self._responses = iter(
            (
                {
                    "kind": "tool",
                    "name": tool_name,
                    "arguments": {},
                },
                {
                    "kind": "final",
                    "answer": {
                        "response_text": "Invented observations were reviewed.",
                        "language": "en",
                        "intent": "education",
                        "requires_professional_care": False,
                    },
                },
            )
        )

    def prepare(self, _system: str, _content: str, _schema: dict) -> InferenceCall:
        async def send(_cap: int) -> ProviderReply:
            return ProviderReply(json.dumps(next(self._responses)))

        return InferenceCall(
            "mock", "synthetic-symptom-analytics-demo", send, local=True
        )


async def demonstrate() -> list[dict[str, object]]:
    runs = (
        (
            "symptoms",
            "Describe these invented symptom entries.",
            synthetic_symptom_analytics_registry(SYNTHETIC_SYMPTOMS),
            "symptom_analytics",
        ),
        (
            "bleeding",
            "Describe these invented bleeding entries.",
            synthetic_bleeding_analytics_registry(SYNTHETIC_BLEEDING),
            "bleeding_analytics",
        ),
    )
    reports = []
    for name, content, registry, tool_name in runs:
        workflow = SyntheticToolWorkflow(
            CannedModel(tool_name).prepare, registry=registry
        )
        reports.append({"scenario": name, **await workflow.ainvoke(content)})

    class NoCalls:
        def prepare(self, *_args: object) -> InferenceCall:
            raise AssertionError("urgent safety routing must bypass the model")

    urgent = await SyntheticToolWorkflow(NoCalls().prepare).ainvoke(
        "Heavy bleeding and I fainted."
    )
    assert urgent == {"route": "urgent", "reply": URGENT_REPLY}
    reports.append({"scenario": "urgent_safety_bypass", **urgent})
    assert all(item.get("reply") != FALLBACK_REPLY for item in reports)
    return reports


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demonstrate()), indent=2))
