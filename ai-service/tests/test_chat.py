import asyncio
import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient, Response
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from app.chat import ProviderUnavailable, generate_chat_reply
from app.chat_api import get_chat_provider, require_chat_delegation
from app.chat_schemas import ChatInput, MockChatReply
from app.inference import InferenceCall, ProviderReply, TokenCount
from app.main import app, create_app
from app.providers import ChatProvider

CHAT_PATH = "/internal/v1/chat/messages"
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts" / "v1"
SPEC = json.loads((CONTRACTS / "openapi.json").read_text(encoding="utf-8"))
FIXTURE = json.loads((CONTRACTS / "mocks.json").read_text(encoding="utf-8"))["aiChat"]
OPERATION = SPEC["paths"][CHAT_PATH]["post"]


def validate_contract(schema, payload) -> None:
    Draft202012Validator(
        {**schema, "components": SPEC["components"]},
        format_checker=FormatChecker(),
    ).validate(payload)


def validate_response(response: Response, status: int) -> dict:
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    contract_response = OPERATION["responses"][str(status)]
    if "$ref" in contract_response:
        name = contract_response["$ref"].split("/")[-1]
        contract_response = SPEC["components"]["responses"][name]
    payload = response.json()
    validate_contract(
        contract_response["content"]["application/json"]["schema"], payload
    )
    return payload


@pytest.fixture
def isolated_app():
    async def allow_synthetic_request() -> None:
        pass

    test_app = create_app()
    test_app.dependency_overrides[require_chat_delegation] = allow_synthetic_request
    return test_app


def post_chat(application, *, headers=None, **kwargs) -> Response:
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            return await client.post(CHAT_PATH, headers=headers, **kwargs)

    return asyncio.run(request())


def override_provider(application, provider: ChatProvider) -> None:
    async def provide() -> ChatProvider:
        return provider

    application.dependency_overrides[get_chat_provider] = provide


def test_mock_chat_matches_shared_contract(isolated_app) -> None:
    request_schema = OPERATION["requestBody"]["content"]["application/json"]["schema"]
    validate_contract(request_schema, FIXTURE["request"])
    MockChatReply.model_validate_json(json.dumps(FIXTURE["response"]))

    response = post_chat(
        isolated_app, headers=FIXTURE["header"], json=FIXTURE["request"]
    )
    payload = validate_response(response, FIXTURE["status"])
    repeated = validate_response(
        post_chat(isolated_app, headers=FIXTURE["header"], json=FIXTURE["request"]),
        200,
    )
    assert payload["status"] == "mock"
    assert payload["reply"] == repeated["reply"] == "Mock response for local testing."
    assert FIXTURE["request"]["content"] not in payload["reply"]
    assert payload["proposal"] is None
    assert payload["citations"] == []
    assert payload["conversation_id"] == FIXTURE["request"]["conversation_id"]
    assert payload["message_id"] != repeated["message_id"]


@pytest.mark.parametrize("content", ["x", "x" * 4000])
def test_content_length_boundaries_and_new_conversation(isolated_app, content) -> None:
    response = post_chat(
        isolated_app, headers=FIXTURE["header"], json={"content": content}
    )
    payload = validate_response(response, 200)
    assert payload["conversation_id"] != payload["message_id"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"content": ""},
        {"content": " \n\t"},
        {"content": 123},
        {"content": ["synthetic"]},
        {"content": "x" * 4001},
        {"content": "synthetic", "conversation_id": "invalid"},
        {"content": "synthetic", "conversation_id": "00000000000040008000000000000001"},
        {"content": "synthetic", "conversation_id": None},
        {"content": "synthetic", "confirm_proposal_id": None},
        {"content": "synthetic", "user_id": "synthetic-hidden-value"},
        ["synthetic"],
    ],
)
def test_invalid_chat_input(isolated_app, payload) -> None:
    response = post_chat(isolated_app, headers=FIXTURE["header"], json=payload)
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"
    assert "synthetic-hidden-value" not in response.text


@pytest.mark.parametrize("body", [b"", b'{"content": "synthetic-hidden-value"'])
def test_invalid_json_is_scrubbed(isolated_app, body) -> None:
    headers = {**FIXTURE["header"], "Content-Type": "application/json"}
    response = post_chat(isolated_app, headers=headers, content=body)
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"
    assert "synthetic-hidden-value" not in response.text


def test_duplicate_json_members_are_rejected(isolated_app) -> None:
    response = post_chat(
        isolated_app,
        headers={**FIXTURE["header"], "Content-Type": "application/json"},
        content=b'{"content":"first synthetic message",'
        b'"content":"second synthetic message"}',
    )
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"
    assert "first synthetic message" not in response.text
    assert "second synthetic message" not in response.text


def test_duplicate_idempotency_headers_are_rejected(isolated_app) -> None:
    headers = [
        ("Idempotency-Key", "synthetic-operation-001"),
        ("Idempotency-Key", "synthetic-operation-002"),
        ("Content-Type", "application/json"),
    ]
    response = post_chat(isolated_app, headers=headers, json=FIXTURE["request"])
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Idempotency-Key": "too-short"},
        {"Idempotency-Key": "x" * 129},
        {**FIXTURE["header"], "Content-Type": "text/plain"},
        {**FIXTURE["header"], "X-Action-Grant": "synthetic-action-grant"},
    ],
)
def test_invalid_chat_headers(isolated_app, headers) -> None:
    response = post_chat(isolated_app, headers=headers, json=FIXTURE["request"])
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"


def test_provider_can_be_substituted(isolated_app) -> None:
    class SyntheticProvider:
        async def generate(self, content: str, /) -> str:
            assert content == FIXTURE["request"]["content"]
            return "Substituted synthetic response."

        def prepare_chat(self, content: str, /) -> InferenceCall:
            async def send(_output_limit):
                return ProviderReply(
                    await self.generate(content), TokenCount(12), TokenCount(4)
                )

            return InferenceCall(
                "synthetic",
                "test-double",
                send,
                input_upper_bound=64,
                output_limit=128,
                local=True,
            )

    override_provider(isolated_app, SyntheticProvider())
    response = post_chat(
        isolated_app, headers=FIXTURE["header"], json=FIXTURE["request"]
    )
    assert (
        validate_response(response, 200)["reply"] == "Substituted synthetic response."
    )


def test_confirmation_is_rejected_before_provider_execution(isolated_app) -> None:
    calls = []

    class RecordingProvider:
        async def generate(self, content: str, /) -> str:
            calls.append(content)
            return "Synthetic response."

    override_provider(isolated_app, RecordingProvider())
    proposal_id = FIXTURE["alternates"][0]["response"]["proposal"]["id"]
    message = {**FIXTURE["request"], "confirm_proposal_id": proposal_id}
    response = post_chat(isolated_app, headers=FIXTURE["header"], json=message)
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"
    assert not calls


@pytest.mark.parametrize("result", [RuntimeError("synthetic-hidden-value"), "", 123])
def test_provider_failure_is_scrubbed(isolated_app, result) -> None:
    class FailingProvider:
        async def generate(self, content: str, /):
            if isinstance(result, Exception):
                raise result
            return result

    override_provider(isolated_app, FailingProvider())
    response = post_chat(
        isolated_app, headers=FIXTURE["header"], json=FIXTURE["request"]
    )
    assert validate_response(response, 503)["error"]["code"] == "unavailable"
    assert "synthetic-hidden-value" not in response.text


def test_provider_deadline_cancels_work() -> None:
    cancelled = False

    class WaitingProvider:
        async def generate(self, content: str, /) -> str:
            nonlocal cancelled
            try:
                await asyncio.Event().wait()
            finally:
                cancelled = True
            return "Synthetic response."

    message = ChatInput.model_validate(FIXTURE["request"])
    with pytest.raises(ProviderUnavailable):
        asyncio.run(generate_chat_reply(message, WaitingProvider(), timeout_seconds=0))
    assert cancelled


@pytest.mark.parametrize("yields_to_event_loop", [True, False])
def test_late_provider_result_is_rejected(yields_to_event_loop) -> None:
    class LateProvider:
        async def generate(self, content: str, /) -> str:
            if yields_to_event_loop:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    return "Synthetic reply after cancellation."
            return "Synthetic reply without yielding."

    message = ChatInput.model_validate(FIXTURE["request"])
    with pytest.raises(ProviderUnavailable):
        asyncio.run(generate_chat_reply(message, LateProvider(), timeout_seconds=0))


@pytest.mark.parametrize("authorization", [None, "Bearer synthetic-unverified-token"])
def test_shipped_app_rejects_requests_before_reading_the_body(authorization) -> None:
    async def unread_body():
        pytest.fail("The app attempted to read an unauthorized chat body.")
        yield b""

    headers = {**FIXTURE["header"], "Content-Type": "application/json"}
    if authorization is not None:
        headers["Authorization"] = authorization
    response = post_chat(app, headers=headers, content=unread_body())
    assert validate_response(response, 401)["error"]["code"] == "unauthenticated"
    assert response.headers["www-authenticate"] == "Bearer"
    assert not app.dependency_overrides


def test_chat_endpoint_rejects_unbound_query_parameters() -> None:
    response = post_chat(
        app,
        headers={**FIXTURE["header"], "Content-Type": "application/json"},
        params={"ignored": "synthetic"},
        json=FIXTURE["request"],
    )
    assert validate_response(response, 422)["error"]["code"] == "invalid_input"


def test_mock_reply_cannot_carry_citations() -> None:
    payload = {
        **FIXTURE["response"],
        "citations": [{"title": "Synthetic reference", "url": "https://example.test"}],
    }
    with pytest.raises(ValidationError):
        MockChatReply.model_validate_json(json.dumps(payload))
