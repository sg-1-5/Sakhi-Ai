"""Offline synthetic tool-call demonstrations; never constructs a network client."""

import asyncio
import json

from app.agent_experiment import SyntheticToolWorkflow
from app.inference import InferenceCall, ProviderReply


class FixtureSelector:
    """Canned model stand-in reacting to validated observations, not a real LLM."""

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario

    def prepare(self, _system: str, content: str, _schema: dict) -> InferenceCall:
        async def send(_cap: int | None) -> ProviderReply:
            observations = json.loads(content)["observations"]
            if self.scenario == "unknown":
                selection = {
                    "kind": "tool",
                    "name": "unregistered_tool",
                    "arguments": {},
                }
            elif self.scenario == "identity":
                selection = {
                    "kind": "tool",
                    "name": "period_history",
                    "arguments": {"account_id": "synthetic-other"},
                }
            elif self.scenario == "repeat" or not observations:
                selection = {"kind": "tool", "name": "period_history", "arguments": {}}
            elif len(observations) == 1:
                missing_end = observations[0]["result"]["periods"][-1]["end"] is None
                selection = {
                    "kind": "tool",
                    "name": "period_durations" if missing_end else "cycle_intervals",
                    "arguments": {},
                }
            elif len(observations) == 2:
                selection = {"kind": "tool", "name": "cycle_intervals", "arguments": {}}
            elif len(observations) == 3:
                selection = {
                    "kind": "tool",
                    "name": "historical_patterns",
                    "arguments": {},
                }
            else:
                selection = {
                    "kind": "final",
                    "answer": {
                        "response_text": "Synthetic fixture only: four observations, three 28-day start gaps, three completed durations of five days, and one unknown duration. These are historical descriptions, not predictions.",
                        "language": "en",
                        "intent": "education",
                        "requires_professional_care": False,
                    },
                }
            return ProviderReply(json.dumps(selection))

        return InferenceCall("mock", "synthetic-agent-demo", send, local=True)


async def demonstrate() -> list[dict]:
    reports = []
    for scenario in ("history", "unknown", "identity", "repeat", "urgent"):
        workflow = SyntheticToolWorkflow(FixtureSelector(scenario).prepare)
        content = "Synthetic demonstration: describe the invented history."
        if scenario == "urgent":
            content = "Heavy bleeding and I fainted."
        result = await workflow.ainvoke(content)
        snapshot = workflow.metrics.snapshot()
        reports.append(
            {
                "scenario": scenario,
                "result": result,
                "model_calls": snapshot.counters.get("model_calls", 0),
                "estimated_external_api_usd": str(snapshot.estimated_api_cost),
            }
        )
    return reports


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demonstrate()), indent=2))
