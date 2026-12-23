import asyncio
import importlib
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from test_chat import CHAT_PATH, FIXTURE, validate_response

from app.chat_api import require_chat_delegation
from app.main import create_app
from app.ollama import MAX_RESPONSE_BYTES, OllamaUnavailable, open_ollama_provider
from app.prompts import SAKHI_SYSTEM_PROMPT_V1
from app.provider_config import OllamaSettings, ProviderSettings

SYNTHETIC_MESSAGE = "What is a menstrual cycle?"
MODEL_REPLY = "Here is a synthetic educational reply."


def ollama_settings(**overrides):
    return OllamaSettings.model_validate(
        {
            "base_url": "http://127.0.0.1:11434",
            "model": "qwen2.5:1.5b",
            **overrides,
        }
    )


def ollama_response(content=MODEL_REPLY):
    return {
        "done": True,
        "message": {
            "role": "assistant",
            "content": content,
            "thinking": "Synthetic hidden reasoning",
        },
        "eval_count": 12,
    }


def test_valid_reply_roles_and_options():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json=ollama_response(f" {MODEL_REPLY}\n"))

    async def run():
        settings = ollama_settings(
            temperature=0.35, max_output_tokens=99, context_limit=2048
        )
        async with open_ollama_provider(
            settings, transport=httpx.MockTransport(handler)
        ) as provider:
            assert await provider.generate(SYNTHETIC_MESSAGE) == MODEL_REPLY
            assert await provider.generate("Synthetic follow-up") == MODEL_REPLY

    asyncio.run(run())
    assert len(requests) == 2
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:11434/api/chat"
    assert request.headers["accept-encoding"] == "identity"
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "model": "qwen2.5:1.5b",
        "messages": [
            {"role": "system", "content": SAKHI_SYSTEM_PROMPT_V1},
            {"role": "user", "content": SYNTHETIC_MESSAGE},
        ],
        "stream": False,
        "options": {"temperature": 0.35, "num_predict": 99, "num_ctx": 2048},
    }
    assert json.loads(requests[1].content)["messages"] == [
        {"role": "system", "content": SAKHI_SYSTEM_PROMPT_V1},
        {"role": "user", "content": "Synthetic follow-up"},
    ]


@pytest.mark.parametrize("status", [302, 404, 429, 500])
def test_http_failure_is_scrubbed_without_redirect_or_retry(status):
    calls = []

    async def handler(request):
        calls.append(request.url)
        return httpx.Response(
            status,
            json={"error": "synthetic-internal-details"},
            headers={"Location": "https://example.test/api/chat"},
        )

    async def run():
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            with pytest.raises(
                OllamaUnavailable, match=r"^The chat provider is unavailable\.$"
            ):
                await provider.generate("synthetic-private-message")

    asyncio.run(run())
    assert len(calls) == 1


@pytest.mark.parametrize("exception", [httpx.ConnectError, httpx.ReadTimeout])
def test_transport_errors_are_scrubbed(exception):
    async def handler(request):
        raise exception("synthetic-transport-detail", request=request)

    async def run():
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            with pytest.raises(OllamaUnavailable) as caught:
                await provider.generate("synthetic-private-message")
            assert "synthetic" not in str(caught.value)
            assert caught.value.__suppress_context__

    asyncio.run(run())


class RecordingStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.reads = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    async def aclose(self):
        self.closed = True


def test_oversized_response_closes_stream_without_reading_remaining_chunks():
    stream = RecordingStream([b"x" * MAX_RESPONSE_BYTES, b"x", b"unread"])

    async def handler(request):
        return httpx.Response(
            200, headers={"Content-Type": "application/json"}, stream=stream
        )

    async def run():
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            with pytest.raises(OllamaUnavailable):
                await provider.generate(SYNTHETIC_MESSAGE)

    asyncio.run(run())
    assert stream.reads == 2
    assert stream.closed


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(
            200, text="not JSON", headers={"Content-Type": "application/json"}
        ),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"done": True, "message": []}),
        httpx.Response(
            200, json={"done": False, "message": ollama_response()["message"]}
        ),
        httpx.Response(
            200,
            json={
                **ollama_response("The length of your menstrual"),
                "done_reason": "length",
            },
        ),
        httpx.Response(
            200, json={"done": True, "message": {"role": "user", "content": "text"}}
        ),
        httpx.Response(200, json=ollama_response(123)),
        httpx.Response(200, json=ollama_response("")),
        httpx.Response(200, json=ollama_response(" \t\n")),
        httpx.Response(200, json=ollama_response("x" * 4001)),
        httpx.Response(
            200,
            content=b'{"done":true,"message":{"role":"assistant","content":"\\ud800"}}',
            headers={"Content-Type": "application/json"},
        ),
        httpx.Response(
            200,
            json=ollama_response(),
            headers={"Content-Type": "application/x-ndjson"},
        ),
        httpx.Response(
            200, json=ollama_response(), headers={"Content-Encoding": "unknown"}
        ),
    ],
)
def test_rejects_invalid_or_unusable_model_response(response):
    async def handler(request):
        return response

    async def run():
        async with open_ollama_provider(
            ollama_settings(), transport=httpx.MockTransport(handler)
        ) as provider:
            with pytest.raises(OllamaUnavailable):
                await provider.generate(SYNTHETIC_MESSAGE)

    asyncio.run(run())


@pytest.mark.parametrize("external_cancel", [False, True])
def test_total_deadline_and_external_cancellation_close_response(external_cancel):
    async def run():
        started = asyncio.Event()

        class HangingStream(RecordingStream):
            async def __aiter__(self):
                yield b'{"done":'
                started.set()
                await asyncio.Event().wait()

        stream = HangingStream([])

        async def handler(request):
            return httpx.Response(
                200, headers={"Content-Type": "application/json"}, stream=stream
            )

        settings = ollama_settings(timeout_seconds=30 if external_cancel else 0.025)
        async with open_ollama_provider(
            settings, transport=httpx.MockTransport(handler)
        ) as provider:
            if external_cancel:
                task = asyncio.create_task(provider.generate(SYNTHETIC_MESSAGE))
                await asyncio.wait_for(started.wait(), timeout=1)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(OllamaUnavailable):
                    await provider.generate(SYNTHETIC_MESSAGE)
            assert started.is_set()
            assert stream.closed

    asyncio.run(run())


@pytest.mark.parametrize("available", [True, False])
def test_configured_app_lifespan_status_and_no_fallback(monkeypatch, available):
    main = importlib.import_module("app.main")
    requests = []
    lifetime = []

    class LifespanTransport(httpx.MockTransport):
        async def aclose(self):
            lifetime.append("transport closed")

    async def handler(request):
        requests.append(json.loads(request.content))
        if not available:
            raise httpx.ConnectError("synthetic-internal-model-detail", request=request)
        return httpx.Response(200, json=ollama_response())

    @asynccontextmanager
    async def open_provider(settings):
        lifetime.append("provider started")
        async with open_ollama_provider(
            settings, transport=LifespanTransport(handler)
        ) as provider:
            yield provider

    monkeypatch.setattr(main, "open_ollama_provider", open_provider)

    async def run():
        application = create_app(
            settings=ProviderSettings(provider="ollama", ollama=ollama_settings())
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://test"
        ) as client:
            async with application.router.lifespan_context(application):
                response = await client.post(CHAT_PATH, content=b"invalid")
                assert (
                    validate_response(response, 401)["error"]["code"]
                    == "unauthenticated"
                )
                assert requests == []

                async def allow_synthetic_request():
                    pass

                application.dependency_overrides[require_chat_delegation] = (
                    allow_synthetic_request
                )
                for _ in range(2):
                    response = await client.post(
                        CHAT_PATH, headers=FIXTURE["header"], json=FIXTURE["request"]
                    )
                    if available:
                        body = validate_response(response, 200)
                        assert body["reply"] == MODEL_REPLY
                        assert body["status"] == "answered"
                        assert body["proposal"] is None and body["citations"] == []
                    else:
                        assert (
                            validate_response(response, 503)["error"]["code"]
                            == "unavailable"
                        )
                        assert "synthetic-internal-model-detail" not in response.text
            response = await client.post(
                CHAT_PATH, headers=FIXTURE["header"], json=FIXTURE["request"]
            )
            validate_response(response, 503)

    asyncio.run(run())
    assert lifetime == ["provider started", "transport closed"]
    assert len(requests) == 2
    assert requests[0]["messages"][-1] == {
        "role": "user",
        "content": FIXTURE["request"]["content"],
    }
    assert FIXTURE["request"]["conversation_id"] not in json.dumps(requests)
