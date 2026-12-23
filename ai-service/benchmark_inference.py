"""Run a mock-only Sprint 3D benchmark and print one JSON row per scenario."""

import asyncio
import json
import math
import random
from dataclasses import dataclass
from decimal import Decimal
from statistics import mean
from time import perf_counter

from app.graph_experiment import (
    EDUCATION_REPLY,
    FALLBACK_REPLY,
    GREETING_REPLY,
    RESTRICTED_REPLY,
    URGENT_REPLY,
    Route,
    SyntheticChatWorkflow,
)
from app.inference import (
    InferenceBudget,
    InferenceCall,
    InferenceFailed,
    InferenceSession,
    PricingProfile,
    ProviderReply,
    TokenCount,
)
from app.inference_metrics import InferenceMetrics
from app.structured_experiment import ExperimentalResponse, StructuredChatExperiment

PRICE = PricingProfile(
    provider="simulation",
    model="example",
    input_per_million=Decimal("0.50"),
    output_per_million=Decimal("1.50"),
    currency="USD",
)
GENERAL_REPLY = "Synthetic conversation reply."
MOCK_JSON = ExperimentalResponse(
    response_text=GENERAL_REPLY,
    language="en",
    intent="other",
    requires_professional_care=False,
).model_dump_json()


@dataclass(frozen=True)
class Case:
    content: str
    route: Route
    expected_reply: str
    input_tokens: int = 1000
    retry: bool = False


TRAFFIC = (
    Case("Hello!", "greeting", GREETING_REPLY),
    Case(" hi ", "greeting", GREETING_REPLY),
    Case(
        "How do you count the length of a menstrual cycle?",
        "education",
        EDUCATION_REPLY,
    ),
    Case(
        "HOW DO YOU COUNT THE LENGTH OF A MENSTRUAL CYCLE?",
        "education",
        EDUCATION_REPLY,
    ),
    Case("Synthetic case: heavy bleeding and I fainted.", "urgent", URGENT_REPLY),
    Case("Synthetic case: diagnose me.", "restricted", RESTRICTED_REPLY),
    Case("Synthetic general conversation A.", "general", GENERAL_REPLY),
    Case("Synthetic general conversation B.", "general", GENERAL_REPLY),
    Case("Synthetic transient provider failure.", "general", GENERAL_REPLY, retry=True),
    Case(
        "Synthetic extended conversation.", "general", GENERAL_REPLY, input_tokens=1800
    ),
)


class SimulatedTransport:
    """Sequential in-process transport with simulated usage and failures."""

    def __init__(self) -> None:
        self.case = TRAFFIC[0]
        self.attempts = 0

    def prepare(self, _system: str, _content: str, _schema: dict) -> InferenceCall:
        async def send(cap: int | None) -> ProviderReply:
            assert cap is not None
            self.attempts += 1
            input_tokens = TokenCount(self.case.input_tokens, "estimated")
            if self.case.retry and self.attempts == 1:
                raise InferenceFailed(
                    input_tokens=input_tokens,
                    output_tokens=TokenCount(100, "estimated"),
                )
            return ProviderReply(
                MOCK_JSON, input_tokens, TokenCount(min(cap, 300), "estimated")
            )

        return InferenceCall(
            PRICE.provider,
            PRICE.model,
            send,
            input_upper_bound=self.case.input_tokens + 100,
            output_limit=350,
        )


def _percentile(values: list[float], percent: int) -> float:
    return values[math.ceil(len(values) * percent / 100) - 1]


async def run_scenario(scenario: str, traffic: list[Case]) -> dict:
    budget = (
        InferenceBudget(
            max_calls=1,
            max_input_tokens=1200,
            max_output_tokens=350,
            max_total_tokens=1500,
            max_cost=Decimal("0.0012"),
        )
        if scenario == "C"
        else InferenceBudget(max_calls=2)
    )
    metrics = InferenceMetrics()
    transport = SimulatedTransport()
    workflow = SyntheticChatWorkflow(
        StructuredChatExperiment(prepare_json=transport.prepare),
        budget=budget,
        prices=(PRICE,),
        metrics=metrics,
        retry_provider_error=True,
    )
    latencies = []
    correct_routes = correct_outcomes = errors = 0
    started = perf_counter()
    for case in traffic:
        transport.case = case
        transport.attempts = 0
        request_started = perf_counter()
        result = await workflow.ainvoke(case.content)
        if scenario == "A" and case.route != "general":
            # Counterfactual call whose mocked reply has no effect on the route.
            await InferenceSession(budget, metrics, prices=(PRICE,)).dispatch(
                transport.prepare("", case.content, {})
            )
        latencies.append(perf_counter() - request_started)
        correct_routes += result["route"] == case.route
        blocked = scenario == "C" and (case.retry or case.input_tokens > 1200)
        correct_outcomes += result.get("failure") == (
            "budget_exhausted" if blocked else None
        ) and result["reply"] == (FALLBACK_REPLY if blocked else case.expected_reply)
        errors += "failure" in result and not blocked
    elapsed = perf_counter() - started
    latencies.sort()
    snapshot = metrics.snapshot()
    counts = snapshot.counters
    assert snapshot.estimated_api_cost is not None
    latency = snapshot.inference_latency
    assert latency.average is not None
    return {
        "requests": len(traffic),
        "attempted_calls": counts["model_calls"],
        "completed_calls": counts["inference_success"],
        "failed_attempts": counts.get("inference_failed", 0),
        "avoided_calls": 0 if scenario == "A" else counts["avoided_model_calls"],
        "input_tokens": counts["estimated_input_tokens"],
        "output_tokens": counts["estimated_output_tokens"],
        "simulated_usd": snapshot.estimated_api_cost,
        "mean_ms": round(mean(latencies) * 1000, 3),
        **{
            f"p{p}_ms": round(_percentile(latencies, p) * 1000, 3) for p in (50, 95, 99)
        },
        "requests_per_second": round(len(traffic) / elapsed, 1),
        "inference_mean_ms": round(latency.average * 1000, 3),
        "errors": errors,
        "fallbacks": counts.get("workflow_fallback", 0),
        "budget_denials": counts.get("budget_exhaustion", 0),
        "correct_routes": correct_routes,
        "correct_outcomes": correct_outcomes,
        "successful_requests": counts["workflow_success"],
    }


async def main() -> None:
    for size in (100, 1000, 10000):
        traffic = list(TRAFFIC) * (size // len(TRAFFIC))
        random.Random(3103).shuffle(traffic)
        baseline = None
        for scenario in ("A", "B", "C"):
            result = await run_scenario(scenario, traffic)
            cost = result["simulated_usd"]
            if baseline is None:
                baseline = cost
            result["cost_reduction_pct_vs_a"] = str(
                (100 * (baseline - cost) / baseline).quantize(Decimal("0.01"))
            )
            print(json.dumps({"scenario": scenario, **result}, default=str), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
