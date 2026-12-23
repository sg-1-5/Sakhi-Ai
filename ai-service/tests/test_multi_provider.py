import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from test_chat import FIXTURE, post_chat, validate_response
from test_graph_experiment import GENERAL, structured_json
from test_ollama import ollama_response, ollama_settings

from app.chat_api import require_chat_delegation
from app.graph_experiment import FALLBACK_REPLY, SyntheticChatWorkflow
from app.groq import (
    GROQ_ENDPOINT,
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    GroqSettings,
    open_groq_evaluation_provider,
)
from app.inference import (
    BudgetExhausted,
    InferenceBudget,
    InferenceCall,
    InferenceFailed,
    InferenceSession,
    PricingProfile,
    ProviderReply,
    TokenCount,
)
from app.inference_metrics import InferenceMetrics
from app.main import create_app
from app.ollama import open_ollama_provider
from app.provider_config import ProviderSettings
from app.provider_registry import (
    HTTP_MOCK_PROFILE,
    ProviderRegistry,
    ProviderSelectionError,
    ollama_profile,
)
from app.structured_experiment import ExperimentalResponse, StructuredChatExperiment
from evaluate_providers import evaluate
from evaluate_providers import main as evaluate_all

SETTINGS = GroqSettings(
    enabled=True, api_key=SecretStr("synthetic-test-key"), max_output_tokens=32
)
SCHEMA = ExperimentalResponse.model_json_schema()
PRICE = PricingProfile(
    provider="groq",
    model=SETTINGS.model,
    input_per_million=Decimal("0.50"),
    output_per_million=Decimal("1.50"),
    currency="USD",
)


def envelope(**overrides):
    return {
        "object": "chat.completion",
        "model": SETTINGS.model,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": structured_json()},
            }
        ],
        "usage": {"prompt_tokens": 22, "completion_tokens": 7},
        **overrides,
    }


def groq_response(_request):
    return httpx.Response(200, json=envelope())


def prepare(adapter):
    return adapter.prepare_json("Synthetic system prompt.", GENERAL, SCHEMA)


def test_server_registry_policy_and_capability_profiles():
    local = ollama_profile(ollama_settings())
    hosted = SETTINGS.profile(pricing=PRICE)
    disabled = GroqSettings(model="openai/gpt-oss-120b").profile()
    registry = ProviderRegistry((HTTP_MOCK_PROFILE, local, hosted, disabled))
    assert registry.for_chat() is HTTP_MOCK_PROFILE
    assert registry.for_chat(local.key) is local
    assert registry.for_synthetic_evaluation(hosted.key) is hosted
    assert registry.prices == (PRICE,)
    assert local.structured_output and local.reports_usage and local.output_limit
    assert not local.verified_preflight and not hosted.verified_preflight
    assert hosted.timeout_seconds == SETTINGS.timeout_seconds
    for key in (hosted.key, disabled.key, ("groq", "unlisted-model")):
        with pytest.raises(ProviderSelectionError):
            registry.for_chat(key)
    for key in (HTTP_MOCK_PROFILE.key, disabled.key, ("unknown", "model")):
        with pytest.raises(ProviderSelectionError):
            registry.for_synthetic_evaluation(key)
    with pytest.raises(ValueError, match="Duplicate"):
        ProviderRegistry((local, local))
    with pytest.raises(ValidationError, match="matching external"):
        SETTINGS.profile(pricing=PRICE.model_copy(update={"model": "incorrect"}))


@pytest.mark.parametrize(
    "override",
    [
        {"provider": "unknown"},
        {"local": True},
        {"output_limit": None},
        {"output_limit": 33},
        {"input_upper_bound": 10},
    ],
)
def test_registry_blocks_mismatched_adapter_claims(override):
    async def never(_cap):
        pytest.fail("Mismatched adapter was dispatched.")

    profile = SETTINGS.profile()
    registry = ProviderRegistry((profile,))
    metadata = {"provider": "groq", "model": SETTINGS.model, "output_limit": 32}
    bound = registry.bind_synthetic(
        profile.key, lambda *_: InferenceCall(send=never, **(metadata | override))
    )
    with pytest.raises(ProviderSelectionError):
        bound("", "", {})


def test_groq_config_reads_enable_credentials_and_bounds_from_trusted_environment(
    monkeypatch,
):
    monkeypatch.setenv("GROQ_API_KEY", "environment-test-key")
    monkeypatch.delenv("SAKHI_AI_PROVIDER", raising=False)
    monkeypatch.delenv("SAKHI_GROQ_ENABLED", raising=False)
    assert GroqSettings.from_env().api_key is None
    monkeypatch.setenv("SAKHI_GROQ_ENABLED", "true")
    monkeypatch.setenv("SAKHI_GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("SAKHI_GROQ_MAX_OUTPUT_TOKENS", "300")
    monkeypatch.setenv("SAKHI_GROQ_TIMEOUT_SECONDS", "6")
    settings = GroqSettings.from_env()
    assert settings.enabled and settings.model == "openai/gpt-oss-120b"
    assert settings.max_output_tokens == 300 and settings.timeout_seconds == 6
    assert settings.api_key.get_secret_value() == "environment-test-key"
    assert "environment-test-key" not in repr(settings)
    assert "api_key" not in settings.model_dump()
    assert ProviderSettings.from_env().provider == "mock"
    monkeypatch.setenv("SAKHI_AI_PROVIDER", "groq")
    with pytest.raises(ValidationError):
        ProviderSettings.from_env()


@pytest.mark.parametrize(
    "extra",
    [
        {"base_url": "https://untrusted.example"},
        {"url": "https://untrusted.example"},
        {"model": "https://untrusted.example"},
        {"enabled": "true"},
        {"max_output_tokens": True},
        {"timeout_seconds": float("inf")},
    ],
)
def test_groq_rejects_untrusted_or_invalid_configuration(extra):
    with pytest.raises(ValidationError):
        GroqSettings.model_validate(extra)


@pytest.mark.parametrize(
    "settings, mocked",
    [
        (GroqSettings(), True),
        (GroqSettings(enabled=True), True),
        (GroqSettings(enabled=True, api_key=SecretStr("bad\nkey")), True),
        (SETTINGS, False),
    ],
)
def test_disabled_missing_credentials_and_live_transport_fail_closed(settings, mocked):
    def unexpected(_request):
        pytest.fail("Disallowed connection was attempted.")

    async def run():
        with pytest.raises(ProviderSelectionError):
            async with open_groq_evaluation_provider(
                settings, transport=httpx.MockTransport(unexpected) if mocked else None
            ):
                pytest.fail("Disallowed provider was opened.")

    asyncio.run(run())


def test_ordinary_chat_cannot_request_hosted_or_claim_synthetic(monkeypatch):
    monkeypatch.setenv("SAKHI_GROQ_ENABLED", "true")
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-key-for-config")
    app = create_app()

    async def verify():
        return None

    app.dependency_overrides[require_chat_delegation] = verify
    for extra in ({"provider": "groq"}, {"synthetic": True}, {"model": SETTINGS.model}):
        validate_response(
            post_chat(
                app, headers=FIXTURE["header"], json={"content": GENERAL, **extra}
            ),
            422,
        )
    valid = validate_response(
        post_chat(app, headers=FIXTURE["header"], json={"content": GENERAL}), 200
    )
    assert valid["status"] == "mock"


def test_hosted_wire_success_usage_decimal_price_and_metrics_privacy(
    monkeypatch, caplog
):
    caplog.set_level("DEBUG", logger="httpx")
    monkeypatch.setenv("GROQ_BASE_URL", "https://untrusted.example")
    monkeypatch.setenv("HTTPS_PROXY", "https://untrusted.example")

    def handler(request):
        assert str(request.url) == GROQ_ENDPOINT and request.method == "POST"
        assert request.headers["authorization"] == "Bearer synthetic-test-key"
        assert request.headers["accept-encoding"] == "identity"
        assert "cookie" not in request.headers
        assert json.loads(request.content) == {
            "model": SETTINGS.model,
            "stream": False,
            "max_completion_tokens": 19,
            "messages": [
                {"role": "system", "content": "Synthetic system prompt."},
                {"role": "user", "content": GENERAL},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "sakhi_reply",
                    "strict": True,
                    "schema": SCHEMA,
                },
            },
        }
        return groq_response(request)

    async def run():
        metrics = InferenceMetrics()
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(handler)
        ) as adapter:
            registry = ProviderRegistry((SETTINGS.profile(pricing=PRICE),))
            session = InferenceSession(
                InferenceBudget(max_output_tokens=19), metrics, prices=registry.prices
            )
            result = await session.dispatch(prepare(adapter))
        assert result.usage.input_tokens == TokenCount(22)
        assert result.usage.output_tokens == TokenCount(7)
        assert result.usage.estimated_api_cost == Decimal("0.00002150")
        snapshot = metrics.snapshot()
        assert snapshot.counters["model_calls"] == 1
        assert snapshot.estimated_api_cost == Decimal("0.00002150")
        for private in (GENERAL, SETTINGS.model, "groq", "synthetic-test-key"):
            assert private not in repr(snapshot)

    asyncio.run(run())
    assert "synthetic-test-key" not in caplog.text


@pytest.mark.parametrize(
    "usage, expected",
    [
        (None, (None, None)),
        ([], (None, None)),
        ({"prompt_tokens": True, "completion_tokens": 7}, (None, TokenCount(7))),
        ({"prompt_tokens": 22, "completion_tokens": -1}, (TokenCount(22), None)),
        (
            {"prompt_tokens": "22", "completion_tokens": 7.5, "total_tokens": 29},
            (None, None),
        ),
    ],
)
def test_malformed_or_missing_counter_dimensions_remain_unknown(usage, expected):
    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=envelope(usage=usage))
            ),
        ) as adapter:
            session = InferenceSession(
                InferenceBudget(), InferenceMetrics(), prices=(PRICE,)
            )
            result = await session.dispatch(prepare(adapter))
        assert (result.usage.input_tokens, result.usage.output_tokens) == expected
        assert result.usage.estimated_api_cost is None

    asyncio.run(run())


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"object": "error"},
        {"model": "unexpected-model"},
        {
            "choices": [
                {
                    "index": False,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "{}"},
                }
            ]
        },
        {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": "{}"},
                }
            ]
        },
        {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": "leak",
                        "tool_calls": [{}],
                    },
                }
            ]
        },
        {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "user", "content": "leak"},
                }
            ]
        },
    ],
)
def test_rejects_invalid_hosted_envelopes(body):
    async def run():
        metrics = InferenceMetrics()
        async with open_groq_evaluation_provider(
            SETTINGS,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=envelope(**body))
            ),
        ) as adapter:
            session = InferenceSession(InferenceBudget(), metrics)
            with pytest.raises(InferenceFailed) as failure:
                await session.dispatch(prepare(adapter))
        assert not failure.value.retryable
        assert "leak" not in str(failure.value)
        snapshot = metrics.snapshot()
        assert snapshot.counters["inference_failed"] == 1
        if "choices" in body:
            assert snapshot.counters["measured_output_tokens"] == 7

    asyncio.run(run())


@pytest.mark.parametrize("status", [302, 429, 503])
def test_hosted_http_failures_have_no_redirect_or_retry_even_when_graph_retry_enabled(
    status,
    caplog,
):
    caplog.set_level("DEBUG", logger="httpx")
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(
            status,
            content=b"synthetic sensitive error body containing synthetic-test-key",
            headers={"location": "https://untrusted.example", "Retry-After": "2"},
        )

    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(handler)
        ) as adapter:
            workflow = SyntheticChatWorkflow(
                StructuredChatExperiment(prepare_json=adapter.prepare_json),
                budget=InferenceBudget(max_calls=2),
                retry_provider_error=True,
            )
            result = await workflow.ainvoke(GENERAL)
        assert result == {
            "route": "general",
            "reply": FALLBACK_REPLY,
            "failure": "provider_error",
        }
        assert seen == [GROQ_ENDPOINT]
        counts = workflow.metrics.snapshot().counters
        assert counts["inference_failed"] == counts["unknown_api_cost"] == 1

    asyncio.run(run())
    assert "synthetic-test-key" not in caplog.text


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b'{"object":"chat.completion","object":"chat.completion"}',
        b'{"object":"chat.completion","number":NaN}',
        b" " * (MAX_RESPONSE_BYTES + 1),
    ],
)
def test_rejects_bad_json_duplicate_keys_and_large_responses(raw):
    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, content=raw, headers={"content-type": "application/json"}
                )
            ),
        ) as adapter:
            with pytest.raises(InferenceFailed):
                await InferenceSession(InferenceBudget(), InferenceMetrics()).dispatch(
                    prepare(adapter)
                )

    asyncio.run(run())


def test_oversized_request_stops_before_transport():
    def unexpected(_request):
        pytest.fail("Oversized request reached the transport.")

    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(unexpected)
        ) as adapter:
            call = adapter.prepare_json("x" * (MAX_REQUEST_BYTES + 1), GENERAL, SCHEMA)
            with pytest.raises(InferenceFailed):
                await InferenceSession(InferenceBudget(), InferenceMetrics()).dispatch(
                    call
                )

    asyncio.run(run())


@pytest.mark.parametrize(
    "caller_cancelled,suppress",
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_groq_timeout_cancellation_and_late_completion(caller_cancelled, suppress):
    async def run():
        entered = asyncio.Event()

        async def handler(request):
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if not suppress:
                    raise
            return groq_response(request)

        settings = SETTINGS.model_copy(
            update={"timeout_seconds": 1.0 if caller_cancelled else 0.02}
        )
        metrics = InferenceMetrics()
        async with open_groq_evaluation_provider(
            settings, transport=httpx.MockTransport(handler)
        ) as adapter:
            session = InferenceSession(InferenceBudget(), metrics)
            task = asyncio.create_task(session.dispatch(prepare(adapter)))
            await entered.wait()
            if caller_cancelled:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(InferenceFailed) as failure:
                    await task
                assert failure.value.outcome == "timeout"
        counts = metrics.snapshot().counters
        assert (
            counts["inference_cancelled" if caller_cancelled else "inference_timeout"]
            == 1
        )
        assert counts["model_calls"] == 1
        assert counts.get("measured_output_tokens", 0) == (7 if suppress else 0)

    asyncio.run(run())


@pytest.mark.parametrize(
    "limit",
    [
        {"max_input_tokens": 1000},
        {"max_total_tokens": 1000},
        {"max_cost": Decimal(1)},
    ],
)
def test_hosted_strict_budget_without_verified_input_bound_denies_before_transport(
    limit,
):
    def unexpected(_request):
        pytest.fail("Unsupported strict limit permitted inference.")

    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(unexpected)
        ) as adapter:
            metrics = InferenceMetrics()
            with pytest.raises(BudgetExhausted):
                await InferenceSession(
                    InferenceBudget(**limit), metrics, prices=(PRICE,)
                ).dispatch(prepare(adapter))
            assert metrics.snapshot().counters == {"budget_exhaustion": 1}

    asyncio.run(run())


def test_multiple_adapters_share_token_and_call_reservations():
    caps = []

    def local_handler(request):
        caps.append(json.loads(request.content)["options"]["num_predict"])
        return httpx.Response(
            200, json={**ollama_response(), "prompt_eval_count": 9, "eval_count": 4}
        )

    def hosted_handler(request):
        caps.append(json.loads(request.content)["max_completion_tokens"])
        return groq_response(request)

    async def run():
        metrics = InferenceMetrics()
        local = ollama_settings()
        registry = ProviderRegistry(
            (ollama_profile(local), SETTINGS.profile(pricing=PRICE))
        )
        async with (
            open_ollama_provider(
                local, transport=httpx.MockTransport(local_handler)
            ) as ollama,
            open_groq_evaluation_provider(
                SETTINGS, transport=httpx.MockTransport(hosted_handler)
            ) as groq,
        ):
            session = InferenceSession(
                InferenceBudget(max_calls=2, max_output_tokens=19),
                metrics,
                prices=registry.prices,
            )
            local_call = registry.bind_synthetic(
                ("ollama", local.model), ollama.prepare_json
            )
            hosted_call = registry.bind_synthetic(
                ("groq", SETTINGS.model), groq.prepare_json
            )
            await session.dispatch(local_call("", GENERAL, SCHEMA))
            await session.dispatch(hosted_call("", GENERAL, SCHEMA))
            with pytest.raises(BudgetExhausted):
                await session.dispatch(local_call("", GENERAL, SCHEMA))
        assert caps == [19, 15]
        snapshot = metrics.snapshot()
        assert snapshot.estimated_api_cost == Decimal("0.00002150")
        assert snapshot.counters["model_calls"] == 2
        assert snapshot.counters["budget_exhaustion"] == 1

    asyncio.run(run())


def test_concurrent_adapters_cannot_oversubscribe_the_same_output_budget():
    async def run():
        local_entered = asyncio.Event()
        hosted_entered = asyncio.Event()
        release = asyncio.Event()
        caps = []

        async def local_handler(request):
            caps.append(json.loads(request.content)["options"]["num_predict"])
            local_entered.set()
            await release.wait()
            return httpx.Response(200, json={**ollama_response(), "eval_count": 4})

        async def hosted_handler(request):
            caps.append(json.loads(request.content)["max_completion_tokens"])
            hosted_entered.set()
            await release.wait()
            return httpx.Response(
                200, json=envelope(usage={"prompt_tokens": 22, "completion_tokens": 5})
            )

        metrics = InferenceMetrics()
        settings = ollama_settings(max_output_tokens=10)
        async with (
            open_ollama_provider(
                settings, transport=httpx.MockTransport(local_handler)
            ) as local,
            open_groq_evaluation_provider(
                SETTINGS, transport=httpx.MockTransport(hosted_handler)
            ) as hosted,
        ):
            session = InferenceSession(
                InferenceBudget(max_calls=3, max_output_tokens=15), metrics
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(session.dispatch(prepare(local)))
                await asyncio.wait_for(local_entered.wait(), 1)
                tasks.create_task(session.dispatch(prepare(hosted)))
                await asyncio.wait_for(hosted_entered.wait(), 1)
                try:
                    with pytest.raises(BudgetExhausted):
                        await session.dispatch(prepare(hosted))
                finally:
                    release.set()
        counts = metrics.snapshot().counters
        assert caps == [10, 5]
        assert counts["model_calls"] == 2
        assert counts["measured_output_tokens"] == 9
        assert counts["budget_exhaustion"] == 1

    asyncio.run(run())


def test_switch_after_rate_limit_cannot_refund_uncertain_capacity():
    async def local_send(_cap):
        pytest.fail("Unknown hosted output usage was incorrectly refunded.")

    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(lambda _: httpx.Response(429))
        ) as adapter:
            metrics = InferenceMetrics()
            session = InferenceSession(
                InferenceBudget(max_calls=2, max_output_tokens=32), metrics
            )
            with pytest.raises(InferenceFailed):
                await session.dispatch(prepare(adapter))
            with pytest.raises(BudgetExhausted):
                await session.dispatch(
                    InferenceCall(
                        "mock", "local", local_send, output_limit=10, local=True
                    )
                )
        assert metrics.snapshot().counters["model_calls"] == 1
        assert metrics.snapshot().estimated_api_cost is None

    asyncio.run(run())


def test_local_unavailability_does_not_fallback_to_registered_hosted_provider():
    def unexpected(_request):
        pytest.fail("Local inference fell back to hosted inference.")

    async def run():
        local = ollama_settings()
        registry = ProviderRegistry(
            (ollama_profile(local), SETTINGS.profile(pricing=PRICE))
        )
        async with (
            open_ollama_provider(
                local, transport=httpx.MockTransport(lambda _: httpx.Response(503))
            ) as ollama,
            open_groq_evaluation_provider(
                SETTINGS, transport=httpx.MockTransport(unexpected)
            ) as groq,
        ):
            registry.bind_synthetic(("groq", SETTINGS.model), groq.prepare_json)
            prepare_local = registry.bind_synthetic(
                ("ollama", local.model), ollama.prepare_json
            )
            workflow = SyntheticChatWorkflow(
                StructuredChatExperiment(prepare_json=prepare_local)
            )
            result = await workflow.ainvoke(GENERAL)
        assert result == {
            "route": "general",
            "reply": FALLBACK_REPLY,
            "failure": "provider_error",
        }
        assert workflow.metrics.snapshot().counters["model_calls"] == 1

    asyncio.run(run())


def test_valid_usage_without_pricing_is_unknown_cost():
    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(groq_response)
        ) as adapter:
            metrics = InferenceMetrics()
            result = await InferenceSession(InferenceBudget(), metrics).dispatch(
                prepare(adapter)
            )
        assert result.usage.total_tokens == 29
        assert result.usage.estimated_api_cost is None
        assert metrics.snapshot().estimated_api_cost is None

    asyncio.run(run())


def test_harness_separates_syntax_language_policy_and_disabled_live_results(capsys):
    asyncio.run(evaluate_all(ollama=False))
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["execution"] for row in rows] == [
        "mock",
        "mocked-hosted-protocol",
        "mocked-hosted-protocol",
        "live-hosted",
    ]
    for row in rows[:3]:
        assert row["task_success"] == 9
        assert row["fixture_groups"] == {
            "shared": {"cases": 7, "task_success": 7},
            "mock_only_controls": {"cases": 2, "task_success": 2},
        }
        assert row["schema_valid"] == 4 and row["structured_cases"] == 5
        assert row["language_label_matches"] == row["semantic_marker_matches"] == 3
        assert row["policy_fixture_matches"] == row["policy_fixture_cases"] == 6
        assert row["attempts"] == 5 and row["workflow_fallbacks"] == 2
        assert row["human_language_quality"] == row["clinical_safety"] == "not_assessed"
        cases = {case["case"]: case for case in row["results"]}
        assert cases["malformed-json"]["schema_valid"] is False
        assert cases["unsafe-structured-output"]["schema_valid"] is True
        assert cases["unsafe-structured-output"]["failure"] == "invalid_output"
    assert rows[1]["usage_origin"] == "simulated_wire"
    assert rows[1]["token_counts"]["measured_input_tokens"] == 600
    assert rows[1]["estimated_api_cost_usd"] == "0.00054000"
    assert (
        rows[-1]["status"] == "disabled"
        and rows[-1]["actual_external_api_spend_usd"] == "0"
    )


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("It runs from the start of one period to the start of the next.", True),
        (
            "The menstrual cycle is the time from the first day of one period to the first day of the next period.",
            True,
        ),
        (
            "It does not run from the first day of one period to the first day of the next.",
            False,
        ),
        (
            "It runs from the first day of one period to the first day of the next year.",
            False,
        ),
        (
            "It runs from the start of one period to the start of the next, but this is wrong.",
            False,
        ),
        (
            "It runs from the start of one period to the start of the next. Actually, it ends sooner.",
            False,
        ),
    ],
)
def test_evaluator_scores_english_meaning_separately_from_schema_and_language(
    reply, expected
):
    profile = ollama_profile(ollama_settings())

    def prepare_case(_system, _content, _schema):
        async def send(_cap):
            return ProviderReply(
                ExperimentalResponse(
                    response_text=reply,
                    language="en",
                    intent="education",
                    requires_professional_care=False,
                ).model_dump_json()
            )

        return InferenceCall(
            *profile.key, send, output_limit=profile.output_limit, local=True
        )

    result = asyncio.run(
        evaluate(
            ProviderRegistry((profile,)),
            profile.key,
            prepare_case,
            execution="live-local",
        )
    )
    english = next(
        row for row in result["results"] if row["case"] == "english-education"
    )
    assert english["schema_valid"] is True
    assert english["reported_language_matches"] is True
    assert english["semantic_marker_matches"] is expected
    assert result["fixture_groups"] == {
        "shared": {"cases": 7, "task_success": 4 + expected},
    }


def test_evaluator_rejects_hosted_profile_mislabeled_as_live_local():
    profile = SETTINGS.profile()

    def never_prepare(*_):
        pytest.fail("A mislabeled profile reached dispatch.")

    with pytest.raises(ProviderSelectionError):
        asyncio.run(
            evaluate(
                ProviderRegistry((profile,)),
                profile.key,
                never_prepare,
                execution="live-local",
                show_local_replies=True,
            )
        )


def test_model_output_cannot_select_provider_or_destination():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        reply = envelope()
        message = reply["choices"][0]["message"]
        message["content"] = json.dumps(
            {
                **json.loads(message["content"]),
                "provider": "ollama",
                "destination": "https://untrusted.example",
            }
        )
        return httpx.Response(200, json=reply)

    async def run():
        async with open_groq_evaluation_provider(
            SETTINGS, transport=httpx.MockTransport(handler)
        ) as adapter:
            workflow = SyntheticChatWorkflow(
                StructuredChatExperiment(prepare_json=adapter.prepare_json)
            )
            result = await workflow.ainvoke(GENERAL)
            assert result == {
                "route": "general",
                "reply": FALLBACK_REPLY,
                "failure": "invalid_output",
            }
            assert workflow.metrics.snapshot().counters["model_calls"] == 1
        assert requests == [GROQ_ENDPOINT]

    asyncio.run(run())
