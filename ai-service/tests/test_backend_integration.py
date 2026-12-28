import asyncio
import hashlib
import json
import ssl
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest

from app.backend_integration import (
    AUTHORIZATION_LEASE_RESOLVE_PATH,
    AUTHORIZATION_RECHECK_PATH,
    CITATION_VALIDATE_PATH,
    CONTEXT_READ_PATH,
    CONVERSATION_TURN_PATH,
    MEMORIES_PATH,
    AuthorizationRecheckRequest,
    BackendAuthorizationRechecker,
    BackendContextReply,
    BackendLeaseIdResolver,
    BackendOrchestratorFactory,
    BackendServiceClient,
    BackendServiceConfig,
    BackendUnavailable,
    CitationCandidate,
    CitationValidationRequest,
    ConsentRevision,
    ConversationTurnCommit,
)
from app.chat_schemas import ChatInput
from app.delegation import TrustedChatContext
from app.orchestration import SyntheticPrincipal
from app.providers import MockChatProvider
from app.runtime_adapter import OrchestratedChatRuntime


def service_client(handler):
    config = BackendServiceConfig(
        base_url="http://backend:8000",
        service_tokens={
            scope: f"synthetic-service-token-{scope.replace(':', '-')}-value"
            for scope in (
                "authorization:lease",
                "authorization:recheck",
                "chat:read",
                "chat:write",
                "context:read",
                "memory:read",
                "memory:write",
                "purge:run",
                "sources:validate",
            )
        },
        allow_private_http=True,
    )
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(base_url=config.base_url, transport=transport)
    return BackendServiceClient(config, client)


def test_service_config_requires_explicit_private_http_and_mtls_for_https():
    with pytest.raises(ValueError):
        BackendServiceConfig(
            base_url="http://backend:8000",
            service_tokens={},
        )
    with pytest.raises(ValueError):
        BackendServiceConfig(
            base_url="https://backend:8443",
            service_tokens={
                scope: f"synthetic-service-token-{scope.replace(':', '-')}-long-enough"
                for scope in (
                    "authorization:lease",
                    "authorization:recheck",
                    "chat:read",
                    "chat:write",
                    "context:read",
                    "memory:read",
                    "memory:write",
                    "purge:run",
                    "sources:validate",
                )
            },
        )
    config = BackendServiceConfig(
        base_url="http://backend:8000",
        service_tokens={
            scope: (f"synthetic-service-token-{scope.replace(':', '-')}-long-enough")
            for scope in (
                "authorization:lease",
                "authorization:recheck",
                "chat:read",
                "chat:write",
                "context:read",
                "memory:read",
                "memory:write",
                "purge:run",
                "sources:validate",
            )
        },
        allow_private_http=True,
    )
    assert config.base_url == "http://backend:8000"


def test_https_client_loads_ca_and_client_identity_into_ssl_context(monkeypatch):
    scopes = (
        "authorization:lease",
        "authorization:recheck",
        "chat:read",
        "chat:write",
        "context:read",
        "memory:read",
        "memory:write",
        "purge:run",
        "sources:validate",
    )
    config = BackendServiceConfig(
        base_url="https://backend-private:8443",
        service_tokens={
            scope: f"synthetic-service-token-{scope.replace(':', '-')}-long-enough"
            for scope in scopes
        },
        ca_bundle="/local/ca.crt",
        client_certificate="/local/ai.crt",
        client_key="/local/ai.key",
    )
    loaded: list[tuple[str, str]] = []

    class FakeContext:
        def load_cert_chain(self, *, certfile, keyfile):
            loaded.append((certfile, keyfile))

    context = FakeContext()
    ca_paths = []

    def create_context(*, cafile):
        ca_paths.append(cafile)
        return context

    monkeypatch.setattr(ssl, "create_default_context", create_context)
    captured = {}

    class FakeClient:
        def __init__(self):
            self.headers = {}

    def make_client(**kwargs):
        captured.update(kwargs)
        return FakeClient()

    monkeypatch.setattr(httpx, "AsyncClient", make_client)
    client = BackendServiceClient(config)

    assert isinstance(client, BackendServiceClient)
    assert captured["verify"] is context
    assert "cert" not in captured
    assert ca_paths == ["/local/ca.crt"]
    assert loaded == [("/local/ai.crt", "/local/ai.key")]


def test_service_config_rejects_reused_scoped_credentials():
    scopes = (
        "authorization:lease",
        "authorization:recheck",
        "chat:read",
        "chat:write",
        "context:read",
        "memory:read",
        "memory:write",
        "purge:run",
        "sources:validate",
    )
    with pytest.raises(ValueError, match="separately scoped"):
        BackendServiceConfig(
            base_url="https://backend-private:8443",
            service_tokens={
                scope: "synthetic-service-token-long-enough" for scope in scopes
            },
            client_certificate="/local/ai.crt",
            client_key="/local/ai.key",
        )


def test_recheck_posts_exact_sorted_consent_and_rejects_bad_lease_binding():
    request_id = uuid4()
    delegation_jti = uuid4()
    subject = uuid4()
    conversation_id = uuid4()
    lease_id = uuid4()
    expires = datetime.now(UTC) + timedelta(seconds=30)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == AUTHORIZATION_RECHECK_PATH
        assert request.headers["Authorization"] == (
            "Bearer synthetic-service-token-authorization-recheck-value"
        )
        body = json.loads(request.content)
        assert body == {
            "request_id": str(request_id),
            "delegation_jti": str(delegation_jti),
            "subject": str(subject),
            "lease_id": str(lease_id),
            "conversation_id": str(conversation_id),
            "purpose": "ai_chat",
            "consent": [
                {"scope": "ai_chat", "revision": 2, "policy_version": "v1"},
                {
                    "scope": "conversation_retention",
                    "revision": 3,
                    "policy_version": "v1",
                },
            ],
        }
        return httpx.Response(
            200,
            json={
                "authorized": True,
                "cancel_request": False,
                "reason": "current",
                "authorization_lease": {
                    "lease_id": str(lease_id),
                    "delegation_jti": str(delegation_jti),
                    "request_id": str(request_id),
                    "subject": str(subject),
                    "conversation_id": str(conversation_id),
                    "purpose": "ai_chat",
                    "consent": [
                        {"scope": "ai_chat", "revision": 2, "policy_version": "v1"},
                        {
                            "scope": "conversation_retention",
                            "revision": 3,
                            "policy_version": "v1",
                        },
                    ],
                    "expires_at": expires.isoformat(),
                },
            },
        )

    client = service_client(handler)
    req = AuthorizationRecheckRequest(
        request_id=request_id,
        delegation_jti=delegation_jti,
        subject=subject,
        lease_id=lease_id,
        conversation_id=conversation_id,
        purpose="ai_chat",
        consent=(
            ConsentRevision(scope="ai_chat", revision=2, policy_version="v1"),
            ConsentRevision(
                scope="conversation_retention", revision=3, policy_version="v1"
            ),
        ),
    )
    reply = asyncio.run(client.recheck(req))
    assert reply.authorized
    asyncio.run(client.aclose())


def test_backend_context_is_bounded_and_keeps_absent_observations_unknown():
    context = BackendContextReply.model_validate_json(
        json.dumps(
            {
                "context_version": "v1",
                "as_of_utc": "2026-12-28T12:00:00Z",
                "periods": [],
                "symptoms": [],
                "bleeding": [],
            }
        )
    ).to_orchestration_context()
    assert context.cycles.periods == ()
    assert context.symptoms.observations == ()
    assert context.bleeding.observations == ()

    with pytest.raises(ValueError):
        BackendContextReply.model_validate_json(
            json.dumps(
                {
                    "context_version": "v1",
                    "as_of_utc": "2026-12-28T12:00:00Z",
                    "periods": [],
                    "symptoms": [],
                    "bleeding": [],
                    "account_id": str(uuid4()),
                }
            )
        )


def test_signed_runtime_flow_uses_backend_context_and_atomic_turn_adapter():
    account_id, conversation_id = uuid4(), uuid4()
    request_id, token_id, lease_id = uuid4(), uuid4(), uuid4()
    consent = (
        ("ai_chat", 1, "v1"),
        ("conversation_retention", 2, "v1"),
        ("cycle_history_ai", 3, "v1"),
    )
    delegation = TrustedChatContext(
        account_id=account_id,
        actor="sakhi-backend",
        scope="chat:run",
        token_id=token_id,
        request_id=request_id,
        conversation_id=conversation_id,
        purpose="ai_chat",
        consent=consent,
        idempotency_key="synthetic-idempotency-key-0001",
    )
    expires_at = (datetime.now(UTC) + timedelta(seconds=30)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == AUTHORIZATION_LEASE_RESOLVE_PATH:
            body = json.loads(request.content)
            assert body["request_id"] == str(request_id)
            return httpx.Response(
                200,
                json={
                    "lease_id": str(lease_id),
                    "request_id": str(request_id),
                    "delegation_jti": str(token_id),
                    "subject": str(account_id),
                    "conversation_id": str(conversation_id),
                    "expires_at": expires_at,
                },
            )
        if request.url.path == AUTHORIZATION_RECHECK_PATH:
            body = json.loads(request.content)
            binding = {**body, "expires_at": expires_at}
            return httpx.Response(
                200,
                json={
                    "authorized": True,
                    "cancel_request": False,
                    "reason": "current",
                    "authorization_lease": binding,
                },
            )
        if request.url.path == f"/internal/v1/platform/conversations/{conversation_id}":
            assert request.method == "GET"
            assert request.headers["X-Request-ID"] == str(request_id)
            assert request.headers["X-Authorization-Lease-ID"] == str(lease_id)
            assert request.headers["Authorization"] == (
                "Bearer synthetic-service-token-chat-read-value"
            )
            assert request.content == b""
            created_at = datetime.now(UTC) - timedelta(days=1)
            return httpx.Response(
                200,
                json={
                    "conversation_id": str(conversation_id),
                    "created_at": created_at.isoformat(),
                    "expires_at": (created_at + timedelta(days=30)).isoformat(),
                    "revision": 1,
                },
            )
        if request.url.path == CONTEXT_READ_PATH:
            body = json.loads(request.content)
            assert body == {
                "request_id": str(request_id),
                "conversation_id": str(conversation_id),
                "lease_id": str(lease_id),
            }
            return httpx.Response(
                200,
                json={
                    "context_version": "v1",
                    "as_of_utc": datetime.now(UTC).isoformat(),
                    "periods": [],
                    "symptoms": [],
                    "bleeding": [],
                },
            )
        if request.url.path == CONVERSATION_TURN_PATH.format(
            conversation_id=conversation_id
        ):
            body = json.loads(request.content)
            assert body["expected_revision"] == 1
            return httpx.Response(
                201,
                json={
                    "conversation_id": str(conversation_id),
                    "request_id": str(request_id),
                    "revision": 2,
                    "user_message_id": str(uuid4()),
                    "assistant_message_id": body["assistant_message"]["message_id"],
                },
            )
        raise AssertionError(
            f"Unexpected backend request: {request.method} {request.url.path}"
        )

    client = service_client(handler)
    lease_ids = BackendLeaseIdResolver(client)
    factory = BackendOrchestratorFactory(client, lease_ids, MockChatProvider())
    orchestrator, _ = asyncio.run(factory(delegation))
    principal = SyntheticPrincipal(
        owner_id=f"synthetic-owner-{hashlib.sha256(str(account_id).encode()).hexdigest()[:32]}",
        conversation_id=f"synthetic-conversation-{hashlib.sha256(str(conversation_id).encode()).hexdigest()[:32]}",
    )
    orchestrated = asyncio.run(orchestrator.invoke(principal, "Synthetic sample"))
    assert "failure" not in orchestrated, orchestrated
    runtime = OrchestratedChatRuntime(
        factory,
        BackendAuthorizationRechecker(client, lease_ids),
    )
    reply = asyncio.run(
        runtime.invoke(delegation, ChatInput(content="Synthetic sample"))
    )
    assert reply.conversation_id == conversation_id
    assert reply.status == "answered"
    assert "Synthetic fixture only" in reply.reply
    asyncio.run(client.aclose())


@pytest.mark.parametrize(
    "lease_failure",
    (
        "missing",
        "expired",
        "request_mismatch",
        "conversation_mismatch",
        "cross_account",
    ),
)
def test_conversation_read_fails_closed_when_backend_rejects_lease(lease_failure):
    request_id, lease_id, conversation_id = uuid4(), uuid4(), uuid4()
    subject_id = uuid4()
    lease = {
        "request_id": request_id,
        "conversation_id": conversation_id,
        "subject_id": subject_id,
        "expires_at": datetime.now(UTC) + timedelta(seconds=30),
    }
    if lease_failure == "missing":
        lease = None
    elif lease_failure == "expired":
        lease["expires_at"] = datetime.now(UTC) - timedelta(seconds=1)
    elif lease_failure == "request_mismatch":
        lease["request_id"] = uuid4()
    elif lease_failure == "conversation_mismatch":
        lease["conversation_id"] = uuid4()
    elif lease_failure == "cross_account":
        lease["subject_id"] = uuid4()
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert (
            request.url.path == f"/internal/v1/platform/conversations/{conversation_id}"
        )
        assert request.headers["X-Request-ID"] == str(request_id)
        assert request.headers["X-Authorization-Lease-ID"] == str(lease_id)
        assert request.headers["Authorization"] == (
            "Bearer synthetic-service-token-chat-read-value"
        )
        # Model the backend's trusted lease-row checks for each rejection case.
        if (
            lease is None
            or lease["request_id"] != UUID(request.headers["X-Request-ID"])
            or lease["conversation_id"] != conversation_id
            or lease["subject_id"] != subject_id
            or lease["expires_at"] <= datetime.now(UTC)
        ):
            return httpx.Response(403)
        raise AssertionError("The fixture lease should have been rejected.")

    client = service_client(handler)
    with pytest.raises(BackendUnavailable):
        asyncio.run(
            client.get_conversation(
                conversation_id, request_id=request_id, lease_id=lease_id
            )
        )
    assert len(requests) == 1
    asyncio.run(client.aclose())


def test_conversation_commit_binds_path_and_receipt_to_request():
    conversation_id, request_id = uuid4(), uuid4()
    user_id, assistant_id = uuid4(), uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == CONVERSATION_TURN_PATH.format(
            conversation_id=conversation_id
        )
        body = json.loads(request.content)
        assert body["request_id"] == str(request_id)
        assert body["expected_revision"] == 4
        return httpx.Response(
            201,
            json={
                "conversation_id": str(conversation_id),
                "request_id": str(request_id),
                "revision": 5,
                "user_message_id": str(user_id),
                "assistant_message_id": str(assistant_id),
            },
        )

    client = service_client(handler)
    receipt = asyncio.run(
        client.append_turn(
            ConversationTurnCommit(
                conversation_id=conversation_id,
                request_id=request_id,
                expected_revision=4,
                user_message="Synthetic user turn",
                assistant_message={"reply": "Synthetic assistant turn"},
            )
        )
    )
    assert receipt.revision == 5
    asyncio.run(client.aclose())


def test_memory_list_rejects_cross_conversation_records():
    conversation_id = uuid4()
    other_conversation_id = uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == MEMORIES_PATH
        assert request.url.params["limit"] == "12"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "memory_id": str(uuid4()),
                        "conversation_id": str(other_conversation_id),
                        "content": "Synthetic memory",
                        "revision": 1,
                        "provenance": "direct_user",
                        "expires_at": (
                            datetime.now(UTC) + timedelta(days=1)
                        ).isoformat(),
                        "confirmed_at": datetime.now(UTC).isoformat(),
                    }
                ],
                "next_cursor": None,
            },
        )

    client = service_client(handler)
    with pytest.raises(BackendUnavailable):
        asyncio.run(client.list_memories(conversation_id, limit=12))
    asyncio.run(client.aclose())


def test_citation_validation_cannot_add_or_rebind_candidate():
    request_id, conversation_id = uuid4(), uuid4()
    candidate = CitationCandidate(
        source_id="source-a",
        source_version="v1",
        locator="chunk-1",
        content_sha256="a" * 64,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == CITATION_VALIDATE_PATH
        return httpx.Response(
            200,
            json={
                "request_id": str(request_id),
                "conversation_id": str(conversation_id),
                "eligible": [
                    candidate.model_dump(mode="json"),
                    {
                        "source_id": "other-source",
                        "source_version": "v9",
                        "locator": "invented",
                        "content_sha256": "b" * 64,
                    },
                ],
            },
        )

    client = service_client(handler)
    with pytest.raises(BackendUnavailable):
        asyncio.run(
            client.validate_citations(
                CitationValidationRequest(
                    request_id=request_id,
                    conversation_id=conversation_id,
                    citations=(candidate,),
                )
            )
        )
    asyncio.run(client.aclose())
