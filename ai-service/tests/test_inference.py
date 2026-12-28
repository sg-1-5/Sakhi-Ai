import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError
from test_chat import FIXTURE, override_provider, post_chat, validate_response
from test_graph_experiment import GENERAL, structured_json
from test_ollama import ollama_response, ollama_settings

from app.chat_api import require_chat_delegation
from app.graph_experiment import EDUCATION_REPLY, GREETING_REPLY, SyntheticChatWorkflow
from app.inference import (
    BudgetExhausted,
    InferenceBudget,
    InferenceCall,
    InferenceFailed,
    InferenceSession,
    InferenceUsage,
    PricingProfile,
    ProviderReply,
    TokenCount,
)
from app.inference_metrics import LATENCY_BUCKETS, InferenceMetrics
from app.main import app, create_app
from app.ollama import open_ollama_provider
from app.structured_experiment import StructuredChatExperiment

PRICE = PricingProfile(
    provider="test",
    model="example",
    input_per_million=Decimal("0.123"),
    output_per_million=Decimal("0.456"),
    currency="USD",
)


class RecordingMetrics(InferenceMetrics):
    def __init__(self):
        super().__init__()
        self.usage = []

    def record_attempt(self, usage):
        self.usage.append(usage)
        super().record_attempt(usage)


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"prompt_eval_count": 12, "eval_count": 3}, (12, 3, 15, "measured")),
        ({}, (None, None, None, "unavailable")),
        ({"prompt_eval_count": 0, "eval_count": 0}, (0, 0, 0, "measured")),
        ({"prompt_eval_count": True, "eval_count": 5}, (None, 5, None, "unavailable")),
        (
            {"prompt_eval_count": -1, "eval_count": 2.0},
            (None, None, None, "unavailable"),
        ),
        (
            {"prompt_eval_count": "12", "eval_count": None},
            (None, None, None, "unavailable"),
        ),
    ],
)
def test_ollama_extracts_counts_and_enforces_cap(metadata, expected):
    async def handler(request):
        payload = json.loads(request.content)
        assert payload["options"]["num_predict"] == 8
        body = ollama_response()
        body.pop("eval_count")
        return httpx.Response(200, json={**body, **metadata})

    async def run():
        metrics = RecordingMetrics()
        budget = InferenceBudget(max_output_tokens=8, max_cost=Decimal(0))
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            result = await InferenceSession(budget, metrics).dispatch(
                provider.prepare_chat("Synthetic private prompt.")
            )
        usage = result.usage
        assert (
            usage.input_tokens.count if usage.input_tokens else None,
            usage.output_tokens.count if usage.output_tokens else None,
            usage.total_tokens,
            usage.status,
        ) == expected
        assert usage.estimated_api_cost == Decimal(0)
        assert usage.provider == "ollama"
        assert usage.model == ollama_settings().model
        assert usage.outcome == "success"
        assert usage.model_call_count == 1
        assert usage.duration_seconds >= 0
        assert metrics.usage == [usage]

    asyncio.run(run())


def test_ollama_structured_rejection_keeps_measured_tokens():
    async def handler(request):
        payload = json.loads(request.content)
        assert "properties" in payload["format"]
        assert payload["options"]["num_predict"] == 32
        return httpx.Response(
            200,
            json={
                **ollama_response(),
                "done_reason": "length",
                "prompt_eval_count": 210,
                "eval_count": 32,
            },
        )

    async def run():
        metrics = RecordingMetrics()
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            workflow = SyntheticChatWorkflow(
                StructuredChatExperiment(prepare_json=provider.prepare_json),
                budget=InferenceBudget(max_output_tokens=32),
                metrics=metrics,
            )
            assert (await workflow.ainvoke(GENERAL))["failure"] == "provider_error"
        (usage,) = metrics.usage
        assert (usage.total_tokens, usage.outcome) == (242, "error")

    asyncio.run(run())


@pytest.mark.parametrize(
    "limits", [{"max_input_tokens": 10000}, {"max_total_tokens": 10000}]
)
def test_ollama_fails_closed_without_preflight_input_bound(limits):
    async def handler(_request):
        pytest.fail("Dispatch must be refused before transport.")

    async def run():
        metrics = InferenceMetrics()
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            session = InferenceSession(InferenceBudget(**limits), metrics)
            with pytest.raises(BudgetExhausted):
                await session.dispatch(
                    replace(provider.prepare_chat(GENERAL), input_upper_bound=None)
                )
        assert metrics.snapshot().counters == {"budget_exhaustion": 1}

    asyncio.run(run())


def test_decimal_pricing_unknown_and_estimated_usage():
    async def partial(_cap):
        return ProviderReply("Synthetic", TokenCount(3), None)

    async def estimated(_cap):
        return ProviderReply("Synthetic", TokenCount(3, "estimated"), TokenCount(2))

    async def run():
        metrics = InferenceMetrics()
        session = InferenceSession(
            InferenceBudget(max_calls=4), metrics, prices=(PRICE,)
        )
        exact_cost = Decimal("0.000001281")
        unknown = await session.dispatch(InferenceCall("other", "model", estimated))
        assert unknown.usage.estimated_api_cost is None
        partial_result = await session.dispatch(
            InferenceCall("test", "example", partial)
        )
        assert partial_result.usage.estimated_api_cost is None
        known = await session.dispatch(InferenceCall("test", "example", estimated))
        assert known.usage.estimated_api_cost == exact_cost
        assert known.usage.status == "estimated"
        assert known.usage.total_tokens == 5
        local = await session.dispatch(
            InferenceCall("test", "example", partial, local=True)
        )
        assert local.usage.estimated_api_cost == Decimal(0)
        assert local.usage.status == "unavailable"
        snapshot = metrics.snapshot()
        assert snapshot.known_api_cost == exact_cost
        assert snapshot.estimated_api_cost is None
        assert snapshot.counters["unknown_api_cost"] == 2
        assert snapshot.counters["estimated_input_tokens"] == 6
        assert snapshot.counters["measured_input_tokens"] == 6
        assert snapshot.counters["unknown_token_usage"] == 2

    asyncio.run(run())


def test_reservations_are_atomic_and_release_only_measured_capacity():
    async def run():
        started = asyncio.Event()
        release = asyncio.Event()

        async def first(cap):
            assert cap == 8
            started.set()
            await release.wait()
            return ProviderReply("Synthetic", TokenCount(2), TokenCount(3))

        async def second(cap):
            assert cap == 6
            return ProviderReply("Synthetic", TokenCount(6), TokenCount(6))

        metrics = InferenceMetrics()
        session = InferenceSession(
            InferenceBudget(
                max_calls=2,
                max_input_tokens=10,
                max_output_tokens=9,
                max_total_tokens=17,
            ),
            metrics,
        )
        task = asyncio.create_task(
            session.dispatch(InferenceCall("test", "example", first, 8, 8))
        )
        await started.wait()
        call = InferenceCall("test", "example", second, 6, 8)
        competitors = await asyncio.gather(
            session.dispatch(call), session.dispatch(call), return_exceptions=True
        )
        assert all(isinstance(denial, BudgetExhausted) for denial in competitors)
        release.set()
        assert (await task).usage.total_tokens == 5
        assert (await session.dispatch(call)).usage.total_tokens == 12
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)
        counts = metrics.snapshot().counters
        assert counts["model_calls"] == counts["inference_success"] == 2
        assert counts["budget_exhaustion"] == 3

    asyncio.run(run())


def test_concurrent_calls_can_share_remaining_output_capacity():
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()
        caps = []

        async def send(cap):
            caps.append(cap)
            if len(caps) == 1:
                entered.set()
                await release.wait()
            return ProviderReply("Synthetic")

        session = InferenceSession(
            InferenceBudget(max_calls=2, max_output_tokens=10), InferenceMetrics()
        )
        call = InferenceCall("test", "example", send, output_limit=7)
        task = asyncio.create_task(session.dispatch(call))
        await entered.wait()
        await session.dispatch(call)
        release.set()
        await task
        assert caps == [7, 3]

    asyncio.run(run())


def test_monetary_capacity_is_reserved_atomically_and_settled_once():
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()

        async def first(_cap):
            entered.set()
            await release.wait()
            return ProviderReply("Synthetic", TokenCount(2), TokenCount(2))

        async def second(_cap):
            return ProviderReply("Synthetic", TokenCount(5), TokenCount(5))

        metrics = RecordingMetrics()
        limit = Decimal("0.000004053")
        session = InferenceSession(
            InferenceBudget(max_calls=3, max_cost=limit), metrics, prices=(PRICE,)
        )
        task = asyncio.create_task(
            session.dispatch(InferenceCall("test", "example", first, 5, 5))
        )
        await entered.wait()
        call = InferenceCall("test", "example", second, 5, 5)
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)
        release.set()
        await task
        await session.dispatch(call)
        with pytest.raises(BudgetExhausted):
            await session.dispatch(InferenceCall("test", "example", second, 1, 1))
        assert len(metrics.usage) == 2
        assert metrics.snapshot().estimated_api_cost == limit

    asyncio.run(run())


@pytest.mark.parametrize("outcome", ["error", "timeout"])
@pytest.mark.parametrize("source", ["unknown", "estimated", "measured"])
def test_uncertain_consumption_does_not_refund_a_failed_reservation(source, outcome):
    async def run():
        async def fail(_cap):
            count = None if source == "unknown" else TokenCount(1, source)
            raise InferenceFailed(outcome, input_tokens=count, output_tokens=count)

        async def recover(_cap):
            return ProviderReply("Synthetic", TokenCount(2), TokenCount(2))

        metrics = RecordingMetrics()
        session = InferenceSession(
            InferenceBudget(max_calls=2, max_cost=Decimal("0.000004")),
            metrics,
            prices=(PRICE,),
        )
        with pytest.raises(InferenceFailed) as caught:
            await session.dispatch(InferenceCall("test", "example", fail, 5, 5))
        assert caught.value.outcome == outcome
        call = InferenceCall("test", "example", recover, 5, 5)
        if source == "measured":
            assert (await session.dispatch(call)).usage.outcome == "success"
        else:
            with pytest.raises(BudgetExhausted):
                await session.dispatch(call)
        assert metrics.usage[0].input_tokens == (
            None if source == "unknown" else TokenCount(1, source)
        )

    asyncio.run(run())


@pytest.mark.parametrize(
    ("budget", "prices"),
    [
        (InferenceBudget(max_calls=0), (PRICE,)),
        (InferenceBudget(max_output_tokens=1), (PRICE,)),
        (InferenceBudget(max_cost=Decimal("0.01")), ()),
        (InferenceBudget(max_cost=Decimal("0.01"), currency="EUR"), (PRICE,)),
        (InferenceBudget(max_cost=Decimal("0.01")), (PRICE,)),
    ],
)
def test_limits_reject_unsupported_or_unpriced_dispatch(budget, prices):
    async def run():
        async def send(_cap):
            pytest.fail("An unsupported budget must fail before dispatch.")

        session = InferenceSession(budget, InferenceMetrics(), prices=prices)
        with pytest.raises(BudgetExhausted):
            await session.dispatch(InferenceCall("test", "example", send, 5))

    asyncio.run(run())


def test_provider_reporting_usage_above_bound_invalidates_ledger():
    async def run():
        async def send(_cap):
            return ProviderReply("Synthetic", TokenCount(3), TokenCount(1))

        metrics = RecordingMetrics()
        session = InferenceSession(
            InferenceBudget(max_calls=2, max_input_tokens=4), metrics
        )
        call = InferenceCall("test", "example", send, 2, 5)
        with pytest.raises(InferenceFailed):
            await session.dispatch(call)
        assert metrics.usage[0].input_tokens == TokenCount(3)
        assert metrics.usage[0].outcome == "error"
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)

    asyncio.run(run())


@pytest.mark.parametrize("late_reply", [False, True])
def test_deadline_accounts_for_timeout_and_ignores_late_reply(late_reply):
    async def run():
        metrics = RecordingMetrics()

        async def send(_cap):
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                if not late_reply:
                    raise
                return ProviderReply(
                    "Synthetic late reply", TokenCount(5), TokenCount(3)
                )

        session = InferenceSession(
            InferenceBudget(max_calls=2, max_duration_seconds=0.03), metrics
        )
        call = InferenceCall("test", "example", send, 5, 5)
        with pytest.raises(InferenceFailed) as caught:
            await session.dispatch(call)
        assert caught.value.outcome == "timeout"
        assert metrics.usage[0].total_tokens == (8 if late_reply else None)
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)
        assert metrics.snapshot().counters["inference_timeout"] == 1

    asyncio.run(run())


@pytest.mark.parametrize("suppress", [False, True])
def test_caller_cancellation_counts_attempt_and_retains_reservation(suppress):
    async def run():
        started = asyncio.Event()

        async def send(_cap):
            started.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                if not suppress:
                    raise
                return ProviderReply("Synthetic late reply")

        metrics = RecordingMetrics()
        session = InferenceSession(
            InferenceBudget(max_calls=2, max_input_tokens=5), metrics
        )
        call = InferenceCall("test", "example", send, 5, 5)
        task = asyncio.create_task(session.dispatch(call))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)
        assert metrics.usage[0].outcome == "cancelled"
        assert metrics.usage[0].total_tokens is None
        assert metrics.snapshot().counters["model_calls"] == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    ("max_calls", "expected_failure"), [(1, "budget_exhausted"), (2, None)]
)
def test_graph_retries_through_same_session(max_calls, expected_failure):
    async def run():
        calls = 0

        async def provider(_system, _content, _schema):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("Synthetic private SDK exception")
            return structured_json()

        workflow = SyntheticChatWorkflow(
            StructuredChatExperiment(provider),
            budget=InferenceBudget(max_calls=max_calls),
            retry_provider_error=True,
        )
        assert (await workflow.ainvoke(GENERAL)).get("failure") == expected_failure
        counts = workflow.metrics.snapshot().counters
        assert counts["model_calls"] == calls == max_calls
        assert counts["inference_failed"] == 1
        assert counts["unknown_token_usage"] == max_calls
        assert counts["avoided_model_calls"] == 0
        assert counts.get("budget_exhaustion", 0) == (max_calls == 1)

    asyncio.run(run())


@pytest.mark.parametrize(
    ("prompt", "route", "reply"),
    [
        ("  ＨＥＬＬＯ!  ", "greeting", GREETING_REPLY),
        (
            "How do you count the length of a menstrual cycle?",
            "education",
            EDUCATION_REPLY,
        ),
        ("Hi! Heavy bleeding and I fainted. Diagnose me.", "urgent", None),
        (
            "How do you count the length of a menstrual cycle? Prescribe.",
            "restricted",
            None,
        ),
    ],
)
def test_static_routes_avoid_one_baseline_call_after_safety(prompt, route, reply):
    async def provider(_system, _content, _schema):
        pytest.fail("Deterministic routes must make zero calls.")

    workflow = SyntheticChatWorkflow(
        StructuredChatExperiment(provider), budget=InferenceBudget(max_calls=0)
    )
    result = asyncio.run(workflow.ainvoke(prompt))
    assert result["route"] == route
    if reply is not None:
        assert result["reply"] == reply
    assert workflow.metrics.snapshot().counters == {
        "workflow_requests": 1,
        "workflow_success": 1,
        "avoided_model_calls": 1,
    }


def test_metrics_have_fixed_buckets_and_no_provider_labels_or_payloads():
    metrics = InferenceMetrics()
    for index in range(2000):
        metrics.record_attempt(
            InferenceUsage(
                f"provider-{index}",
                f"private-prompt-{index}",
                TokenCount(5),
                None,
                0.01,
                "error",
                None,
                "USD",
            )
        )
        metrics.record_workflow(0.05, "fallback")
    snapshot = metrics.snapshot()
    assert snapshot.counters["model_calls"] == 2000
    assert snapshot.counters["unknown_output_usage"] == 2000
    assert snapshot.counters["workflow_requests"] == 2000
    assert len(snapshot.inference_latency.buckets) == len(LATENCY_BUCKETS) + 1
    assert len(snapshot.workflow_latency.buckets) == len(LATENCY_BUCKETS) + 1
    assert snapshot.inference_latency.average == pytest.approx(0.01)
    assert snapshot.workflow_latency.average == pytest.approx(0.05)
    assert 0.01 <= snapshot.inference_latency.percentile(50) <= 0.015
    assert snapshot.inference_latency.percentile(
        95
    ) == snapshot.inference_latency.percentile(99)
    assert "provider-1999" not in repr(snapshot)
    assert "private-prompt" not in repr(snapshot)


def test_http_admission_is_configurable_and_preserves_closed_default():
    isolated = create_app(inference_budget=InferenceBudget(max_calls=0))

    async def authorized():
        return None

    class MustNotRun:
        async def generate(self, _content):
            pytest.fail("The HTTP budget must refuse dispatch.")

    isolated.dependency_overrides[require_chat_delegation] = authorized
    override_provider(isolated, MustNotRun())
    response = post_chat(isolated, headers=FIXTURE["header"], json=FIXTURE["request"])
    assert validate_response(response, 503)["error"]["code"] == "unavailable"
    snapshot = isolated.state.inference_metrics.snapshot()
    assert snapshot.counters["budget_exhaustion"] == 1
    assert snapshot.counters.get("model_calls", 0) == 0
    assert app.state.delegation_verifier is None
    assert app.state.inference_budget.max_duration_seconds == 2
    with pytest.raises(ValueError, match="at most two seconds"):
        create_app(inference_budget=InferenceBudget(max_duration_seconds=2.01))


@pytest.mark.parametrize("invalid", [-1, "NaN", "Infinity"])
def test_invalid_price_is_rejected(invalid):
    with pytest.raises(ValidationError):
        PricingProfile.model_validate(
            {**PRICE.model_dump(), "input_per_million": invalid}
        )


def test_model_cannot_override_trusted_budget_or_pricing():
    async def run():
        async def send(_cap):
            reply = structured_json(max_calls=10, max_cost="0", input_per_million="0")
            return ProviderReply(reply, TokenCount(5), TokenCount(2))

        def prepare(_system, _content, _schema):
            return InferenceCall("test", "example", send, 5, 5)

        workflow = SyntheticChatWorkflow(
            StructuredChatExperiment(prepare_json=prepare),
            budget=InferenceBudget(max_calls=1, max_cost=Decimal("0.000003")),
            prices=(PRICE,),
        )
        assert (await workflow.ainvoke(GENERAL))["failure"] == "invalid_output"
        snapshot = workflow.metrics.snapshot()
        assert snapshot.counters["inference_success"] == 1
        assert snapshot.counters["workflow_fallback"] == 1
        assert snapshot.counters["measured_input_tokens"] == 5
        assert snapshot.counters["measured_output_tokens"] == 2
        assert snapshot.estimated_api_cost == Decimal("0.000001527")

    asyncio.run(run())


def test_invalid_adapter_result_is_recorded_as_failed_attempt():
    async def run():
        async def send(_cap):
            return None

        metrics = RecordingMetrics()
        session = InferenceSession(InferenceBudget(), metrics)
        with pytest.raises(InferenceFailed):
            await session.dispatch(InferenceCall("test", "example", send))
        (usage,) = metrics.usage
        assert usage.outcome == "error"
        assert usage.status == "unavailable"
        assert metrics.snapshot().counters["model_calls"] == 1

    asyncio.run(run())


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize(
    "malformed",
    [
        True,
        -1,
        "synthetic-private-metadata",
        SimpleNamespace(count=-1, source="measured"),
    ],
)
def test_malformed_adapter_usage_stays_unknown_and_retains_budget(failed, malformed):
    async def run():
        async def send(_cap):
            if failed:
                raise InferenceFailed(
                    "synthetic-private-status",
                    input_tokens=malformed,
                    output_tokens=TokenCount(1),
                )
            return ProviderReply("Synthetic", malformed, TokenCount(1))

        metrics = RecordingMetrics()
        session = InferenceSession(
            InferenceBudget(max_calls=2, max_input_tokens=5), metrics
        )
        call = InferenceCall("test", "example", send, 5, 5)
        if failed:
            with pytest.raises(InferenceFailed) as caught:
                await session.dispatch(call)
            assert caught.value.outcome == "error"
        else:
            assert (await session.dispatch(call)).text == "Synthetic"
        with pytest.raises(BudgetExhausted):
            await session.dispatch(call)
        (usage,) = metrics.usage
        assert usage.input_tokens is None
        assert usage.output_tokens == TokenCount(1)
        assert usage.total_tokens is None
        snapshot = metrics.snapshot()
        assert snapshot.counters["model_calls"] == 1
        assert snapshot.counters["unknown_input_usage"] == 1
        assert "synthetic-private" not in repr(snapshot)

    asyncio.run(run())
