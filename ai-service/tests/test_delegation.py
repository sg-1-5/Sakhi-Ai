import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import nextafter
from threading import Barrier
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import ASGITransport, AsyncClient
from test_chat import OPERATION, validate_contract, validate_response

from app.chat_api import get_chat_provider
from app.delegation import DelegationError, DelegationVerifier
from app.main import app, create_app
from app.replay import InMemoryReplayStore, Reservation
from app.runtime_adapter import OrchestratedChatRuntime

NOW = 1893456000
ACCOUNT = "ab000000-0000-4000-8000-000000000001"
ISSUER = "sakhi-backend"
CHAT_PATH = "/internal/v1/chat/messages"
CONVERSATION = "ab000000-0000-4000-8000-000000000002"
REQUEST_BINDING = {
    "method": "POST",
    "path": CHAT_PATH,
    "body": (
        '{"content":"Synthetic sample","conversation_id":"' + CONVERSATION + '"}'
    ).encode(),
    "idempotency_key": "synthetic-operation-001",
}
HEADERS = {"typ": "sakhi-chat-delegation+jwt", "kid": "synthetic-current"}


@dataclass
class FakeClock:
    now: float = NOW

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def signing_keys():
    return tuple(
        rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)
    )


def public_pem(private_key):
    return private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )


def new_claims(**overrides):
    body = (
        '{"content":"Synthetic sample","conversation_id":"' + CONVERSATION + '"}'
    ).encode()
    return {
        "iss": ISSUER,
        "aud": "sakhi-ai-service",
        "sub": ACCOUNT,
        "act": {"sub": ISSUER},
        "scope": "chat:run",
        "iat": overrides.get("iat", NOW),
        "nbf": overrides.get("nbf", overrides.get("iat", NOW)),
        "exp": NOW + 30,
        "jti": str(uuid4()),
        "purpose": "ai_chat",
        "consent": [
            {"scope": "ai_chat", "revision": 1, "policy_version": "v1"},
            {
                "scope": "conversation_retention",
                "revision": 1,
                "policy_version": "v1",
            },
        ],
        "request_id": str(uuid4()),
        "method": "POST",
        "path": CHAT_PATH,
        "body_sha256": hashlib.sha256(body).hexdigest(),
        "idempotency_key": "synthetic-operation-001",
        "conversation_id": CONVERSATION,
        **overrides,
    }


def sign(key, claims=None, **headers):
    return jwt.encode(
        new_claims() if claims is None else claims,
        key,
        algorithm="RS256",
        headers={**HEADERS, **headers},
    )


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def verifier(signing_keys, clock):
    return DelegationVerifier(
        {HEADERS["kid"]: public_pem(signing_keys[0])},
        InMemoryReplayStore(),
        clock=clock,
    )


def rejection(verifier, token, code="unauthenticated"):
    with pytest.raises(DelegationError) as caught:
        verifier.verify(token)
    assert caught.value.code == code
    assert str(caught.value) == code


def test_valid_signed_token(verifier, signing_keys):
    context = verifier.verify_authorization(
        [f"bearer {sign(signing_keys[0])}"], **REQUEST_BINDING
    )
    assert context.account_id == UUID(ACCOUNT)
    assert context.actor == ISSUER
    assert context.scope == "chat:run"
    assert ACCOUNT not in repr(context)


def test_signed_delegation_accepts_only_sorted_additional_context_consent(
    verifier, signing_keys
):
    claims = new_claims()
    claims["consent"] = [
        *claims["consent"],
        {"scope": "cycle_history_ai", "revision": 4, "policy_version": "v1"},
        {"scope": "observation_ai", "revision": 5, "policy_version": "v1"},
    ]
    context = verifier.verify(sign(signing_keys[0], claims))
    assert tuple(scope for scope, _, _ in context.consent) == (
        "ai_chat",
        "conversation_retention",
        "cycle_history_ai",
        "observation_ai",
    )


@pytest.mark.parametrize(
    "binding",
    [
        {"method": "PUT"},
        {"path": "/internal/v1/chat/other"},
        {"idempotency_key": "synthetic-operation-002"},
        {"body": b'{"content":"Substituted request"}'},
    ],
)
def test_request_substitution_is_rejected_before_replay_reservation(
    verifier, signing_keys, binding
):
    token = sign(signing_keys[0])
    with pytest.raises(DelegationError) as caught:
        verifier.verify(token, **(REQUEST_BINDING | binding))
    assert caught.value.code == "unauthenticated"
    assert verifier.verify(token).account_id == UUID(ACCOUNT)


@pytest.mark.parametrize(
    "consent",
    [
        [],
        [{"scope": "ai_chat", "revision": 1, "policy_version": "v1"}],
        [
            {"scope": "conversation_retention", "revision": 1, "policy_version": "v1"},
            {"scope": "ai_chat", "revision": 1, "policy_version": "v1"},
        ],
        [
            {"scope": "ai_chat", "revision": 1, "policy_version": "v2"},
            {
                "scope": "conversation_retention",
                "revision": 1,
                "policy_version": "v1",
            },
        ],
    ],
)
def test_invalid_consent_revision_vector_is_rejected(verifier, signing_keys, consent):
    rejection(verifier, sign(signing_keys[0], new_claims(consent=consent)))


@pytest.mark.parametrize("headers", [[], ["Basic synthetic"], ["Bearer a", "Bearer b"]])
def test_rejects_missing_malformed_or_multiple_authorization_headers(verifier, headers):
    with pytest.raises(DelegationError, match="^unauthenticated$"):
        verifier.verify_authorization(headers, **REQUEST_BINDING)


def test_wrong_signature_is_rejected(verifier, signing_keys):
    rejection(verifier, sign(signing_keys[1]))


def test_wrong_algorithm_and_unsigned_token(verifier):
    for algorithm, key in (("HS256", b"x" * 32), ("none", None)):
        token = jwt.encode(new_claims(), key, algorithm=algorithm, headers=HEADERS)
        rejection(verifier, token)


@pytest.mark.parametrize(
    "headers",
    [
        {"kid": "unknown-key"},
        {"kid": ""},
        {"typ": "JWT"},
        {"typ": None},
        {"jku": "https://example.test/keys"},
    ],
)
def test_rejects_untrusted_header_fields(verifier, signing_keys, headers):
    rejection(verifier, sign(signing_keys[0], **headers))


def test_missing_key_id_is_rejected(verifier, signing_keys):
    token = jwt.encode(
        new_claims(),
        signing_keys[0],
        algorithm="RS256",
        headers={"typ": HEADERS["typ"]},
    )
    rejection(verifier, token)


@pytest.mark.parametrize(
    "claim", ["iss", "aud", "sub", "act", "scope", "iat", "exp", "jti"]
)
def test_required_claims(verifier, signing_keys, claim):
    claims = new_claims()
    del claims[claim]
    rejection(verifier, sign(signing_keys[0], claims))


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "other-service"},
        {"aud": "other-service"},
        {"aud": ["sakhi-ai-service"]},
        {"sub": "synthetic-account"},
        {"sub": ACCOUNT.upper()},
        {"jti": "00000000-0000-1000-8000-000000000001"},
        {"act": {"sub": "other-service"}},
        {"act": {"sub": ISSUER, "act": {"sub": ISSUER}}},
        {"scope": ["chat:run"]},
        {"scope": "chat:run\n"},
        {"scope": ""},
        {"iat": str(NOW)},
        {"exp": NOW + 30.5},
        {"exp": True},
        {"nbf": None},
        {"account_id": ACCOUNT},
    ],
)
def test_invalid_claim_types_or_values(verifier, signing_keys, overrides):
    rejection(verifier, sign(signing_keys[0], new_claims(**overrides)))


@pytest.mark.parametrize("scope", ["chat:read", "chat:run extra"])
def test_well_formed_wrong_scope_is_forbidden(verifier, signing_keys, scope):
    rejection(verifier, sign(signing_keys[0], new_claims(scope=scope)), "forbidden")


@pytest.mark.parametrize(
    "issued_at, expires_at, not_before, now, accepted",
    [
        (NOW, NOW + 60, None, NOW, True),
        (NOW, NOW + 61, None, NOW, False),
        (NOW, NOW, None, NOW, False),
        (NOW, NOW - 1, None, NOW, False),
        (NOW + 5, NOW + 35, None, NOW, True),
        (NOW + 6, NOW + 36, None, NOW, False),
        (NOW, NOW + 30, NOW + 5, NOW, True),
        (NOW, NOW + 30, NOW + 6, NOW, False),
        (NOW, NOW + 30, NOW - 1, NOW, False),
        (NOW, NOW + 30, NOW + 30, NOW + 25, False),
        (NOW, NOW + 30, None, NOW + 34.999, True),
        (NOW, NOW + 30, None, NOW + 35, False),
        (NOW, NOW + 30, None, NOW + 36, False),
        (5, 35, None, 0, True),
        (5, 35, None, nextafter(0.0, -1.0), False),
    ],
)
def test_time_boundaries(
    verifier, clock, signing_keys, issued_at, expires_at, not_before, now, accepted
):
    clock.now = now
    claims = new_claims(iat=issued_at, exp=expires_at)
    if not_before is not None:
        claims["nbf"] = not_before
    token = sign(signing_keys[0], claims)
    if accepted:
        assert verifier.verify(token).account_id == UUID(ACCOUNT)
    else:
        rejection(verifier, token)


def test_malformed_compact_tokens_and_duplicate_claims(verifier, signing_keys):
    for token in ("", "a.b.c.d", "è.b.c", "x" * 4097):
        rejection(verifier, token)

    payload = json.dumps(new_claims())
    duplicate_payload = (payload[:-1] + ', "scope":"chat:run"}').encode()
    signed = jwt.api_jws.encode(
        duplicate_payload, signing_keys[0], algorithm="RS256", headers=HEADERS
    )
    rejection(verifier, signed)


def test_replay_and_fresh_token_id(verifier, signing_keys):
    token = sign(signing_keys[0])
    assert verifier.verify(token).account_id == UUID(ACCOUNT)
    rejection(verifier, token, "token_replayed")
    assert verifier.verify(sign(signing_keys[0])).account_id == UUID(ACCOUNT)


def test_replay_reservation_is_atomic(verifier, signing_keys):
    token = sign(signing_keys[0])
    start = Barrier(8, timeout=5)

    def attempt():
        start.wait()
        try:
            return verifier.verify(token)
        except DelegationError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: attempt(), range(8)))
    assert results.count("token_replayed") == 7
    assert (
        sum(getattr(result, "account_id", None) == UUID(ACCOUNT) for result in results)
        == 1
    )


def test_bounded_store_keeps_live_entries_and_reclaims_expired_entries():
    replay = InMemoryReplayStore(capacity=1)
    first, second = uuid4(), uuid4()
    assert (
        replay.reserve(ISSUER, first, expires_at=NOW + 5, now=NOW)
        is Reservation.RESERVED
    )
    with pytest.raises(RuntimeError, match="capacity"):
        replay.reserve(ISSUER, second, expires_at=NOW + 10, now=NOW)
    assert (
        replay.reserve(ISSUER, first, expires_at=NOW + 5, now=NOW)
        is Reservation.REPLAYED
    )
    assert (
        replay.reserve(ISSUER, second, expires_at=NOW + 10, now=NOW + 5)
        is Reservation.RESERVED
    )
    assert (
        replay.reserve(ISSUER, first, expires_at=NOW + 5, now=NOW)
        is Reservation.EXPIRED
    )


def test_capacity_failure_fails_closed(signing_keys, clock):
    bounded = DelegationVerifier(
        {HEADERS["kid"]: public_pem(signing_keys[0])},
        InMemoryReplayStore(capacity=1),
        clock=clock,
    )
    assert bounded.verify(sign(signing_keys[0])).account_id == UUID(ACCOUNT)
    rejection(bounded, sign(signing_keys[0]), "unavailable")


def test_key_rotation_accepts_overlap_then_rejects_removed_key(signing_keys, clock):
    old_key, new_key = signing_keys
    old = sign(old_key)
    new = sign(new_key, kid="synthetic-next")
    keys = {HEADERS["kid"]: public_pem(old_key), "synthetic-next": public_pem(new_key)}
    replay = InMemoryReplayStore()
    overlapping = DelegationVerifier(keys, replay, clock=clock)
    assert overlapping.verify(old).account_id == UUID(ACCOUNT)
    assert overlapping.verify(new).account_id == UUID(ACCOUNT)
    rotated = DelegationVerifier(
        {"synthetic-next": keys["synthetic-next"]}, replay, clock=clock
    )
    rejection(rotated, sign(old_key))
    rejection(rotated, new, "token_replayed")
    assert rotated.verify(sign(new_key, kid="synthetic-next")).account_id == UUID(
        ACCOUNT
    )


def test_rejects_invalid_trust_configuration(signing_keys):
    weak = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    for keys in (
        {},
        {"bad key": public_pem(signing_keys[0])},
        {"synthetic": public_pem(weak)},
    ):
        with pytest.raises(ValueError):
            DelegationVerifier(keys, InMemoryReplayStore())


class BrokenStore:
    def reserve(self, issuer, token_id, *, expires_at, now):
        raise OSError("synthetic-sensitive-storage-value")


def test_store_and_clock_failures_use_a_scrubbed_error(signing_keys, clock):
    def broken_clock():
        raise RuntimeError("synthetic-sensitive-clock-value")

    keys = {HEADERS["kid"]: public_pem(signing_keys[0])}
    token = sign(signing_keys[0])
    rejection(
        DelegationVerifier(keys, BrokenStore(), clock=clock), token, "unavailable"
    )
    rejection(
        DelegationVerifier(keys, InMemoryReplayStore(), clock=broken_clock),
        token,
        "unavailable",
    )


def post(application, token, *, headers=None, **kwargs):
    if isinstance(kwargs.get("json"), dict):
        kwargs["json"] = {
            **kwargs["json"],
            "conversation_id": kwargs["json"].get("conversation_id", CONVERSATION),
        }

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            return await client.post(
                CHAT_PATH,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Idempotency-Key": "synthetic-operation-001",
                    **(headers or {}),
                },
                **kwargs,
            )

    return asyncio.run(request())


def test_only_the_isolated_app_accepts_signed_requests(verifier, signing_keys):
    provider_inputs = []

    class RecordingProvider:
        async def generate(self, content: str, /) -> str:
            provider_inputs.append(content)
            return "Synthetic reply."

        def prepare_chat(self, content: str, /):
            from app.inference import InferenceCall, ProviderReply, TokenCount

            async def send(_limit):
                provider_inputs.append(content)
                return ProviderReply("Synthetic reply.", TokenCount(20), TokenCount(5))

            return InferenceCall(
                "test", "recording", send, input_upper_bound=32, output_limit=32
            )

    async def provide():
        return RecordingProvider()

    async def unread_body():
        pytest.fail(
            "The default app must deny signed requests before reading the body."
        )
        yield b""

    token = sign(signing_keys[0])
    assert post(app, token, content=unread_body()).status_code == 401
    isolated = create_app(
        delegation_verifier=verifier, allow_stateless_signed_chat_for_tests=True
    )
    response = post(isolated, token, json={"content": "Synthetic sample"})
    assert (
        validate_response(response, 200)["reply"] == "Mock response for local testing."
    )
    assert ACCOUNT not in response.text

    isolated.dependency_overrides[get_chat_provider] = provide
    token = sign(signing_keys[0])
    response = post(isolated, token, json={"content": "Synthetic sample"})
    assert validate_response(response, 200)["status"] == "mock"
    assert ACCOUNT not in response.text
    replay = post(isolated, token, json={"content": "Synthetic sample"})
    assert validate_response(replay, 409)["error"]["code"] == "token_replayed"
    assert provider_inputs == ["Synthetic sample"]


def test_authenticated_chat_route_invokes_the_existing_orchestration_adapter(
    verifier, signing_keys
):
    calls = []

    class SyntheticOrchestratorDouble:
        async def invoke(self, principal, content):
            calls.append((principal, content))
            return {
                "route": "urgent",
                "reply": "Please seek emergency care now.",
            }

    class CurrentAuthorizationDouble:
        async def recheck(self, delegation, stage):
            calls.append((delegation.conversation_id, stage))
            return True

    runtime = OrchestratedChatRuntime(
        SyntheticOrchestratorDouble(), CurrentAuthorizationDouble()
    )
    isolated = create_app(delegation_verifier=verifier, chat_runtime=runtime)
    response = post(
        isolated, sign(signing_keys[0]), json={"content": "Synthetic sample"}
    )
    payload = validate_response(response, 200)
    assert payload["status"] == "safety"
    assert payload["reply"] == "Please seek emergency care now."
    assert len(calls) == 3


def test_signed_chat_without_authorized_runtime_fails_closed(verifier, signing_keys):
    isolated = create_app(delegation_verifier=verifier)
    response = post(
        isolated,
        sign(signing_keys[0]),
        json={"content": "Synthetic sample"},
    )
    payload = validate_response(response, 503)
    assert payload["error"]["code"] == "unavailable"


def test_sprint_3c_remains_off_the_http_path(verifier, signing_keys, monkeypatch):
    from app.graph_experiment import SyntheticChatWorkflow

    async def unexpected_graph_call(*args, **kwargs):
        pytest.fail("The HTTP route attempted to use the synthetic graph.")

    monkeypatch.setattr(SyntheticChatWorkflow, "ainvoke", unexpected_graph_call)
    key = signing_keys[0]
    request = {"content": "Synthetic sample"}
    assert post(app, sign(key), json=request).status_code == 401

    isolated = create_app(
        delegation_verifier=verifier, allow_stateless_signed_chat_for_tests=True
    )
    token = sign(key)
    spoofed = {**request, "user_id": "synthetic-spoofed-identity"}
    assert post(isolated, token, json=spoofed).status_code == 401
    admitted = validate_response(post(isolated, token, json=request), 200)
    replay = post(isolated, token, json=request)
    assert validate_response(replay, 409)["error"]["code"] == "token_replayed"
    assert admitted["status"] == "mock"
    assert admitted["reply"] == "Mock response for local testing."
    assert ACCOUNT not in str(admitted)


@pytest.mark.parametrize(
    "store_failure, wrong_scope, expected",
    [(False, False, 401), (False, True, 403), (True, False, 503)],
)
def test_signed_auth_failures_precede_body_reads_and_scrub_errors(
    signing_keys, clock, store_failure, wrong_scope, expected, caplog
):
    key = signing_keys[0]
    store = BrokenStore() if store_failure else InMemoryReplayStore()
    verifier = DelegationVerifier({HEADERS["kid"]: public_pem(key)}, store, clock=clock)
    claims = new_claims(scope="chat:read") if wrong_scope else new_claims()
    token = sign(signing_keys[1] if expected == 401 else key, claims)
    response = post(
        create_app(delegation_verifier=verifier),
        token,
        json={"content": "Synthetic sample"},
    )
    validate_response(response, expected)
    if expected == 401:
        assert response.headers["www-authenticate"] == "Bearer"
    if expected == 403:
        assert response.headers["www-authenticate"] == (
            'Bearer error="insufficient_scope", scope="chat:run"'
        )
    for sensitive in ("synthetic-sensitive-storage-value", token, ACCOUNT):
        assert sensitive not in response.text
        assert sensitive not in caplog.text


def test_full_replay_store_is_unavailable_after_body_binding(signing_keys, clock):
    key = signing_keys[0]
    verifier = DelegationVerifier(
        {HEADERS["kid"]: public_pem(key)}, InMemoryReplayStore(capacity=1), clock=clock
    )
    verifier.verify(sign(key))
    isolated = create_app(delegation_verifier=verifier)
    response = post(isolated, sign(key), json={"content": "Synthetic sample"})
    assert validate_response(response, 503)["error"]["code"] == "unavailable"


def test_signed_oversize_stream_returns_scrubbed_error_and_consumes_token(
    verifier, signing_keys
):
    async def oversized_body():
        yield b'{"content":"synthetic-sensitive-prompt'
        yield b"x" * (32 * 1024)
        pytest.fail("Reader consumed another chunk after exceeding the limit.")

    token = sign(signing_keys[0])
    isolated = create_app(
        delegation_verifier=verifier, allow_stateless_signed_chat_for_tests=True
    )
    response = post(isolated, token, content=oversized_body())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert "synthetic-sensitive-prompt" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert (
        post(isolated, token, json={"content": "Synthetic sample"}).status_code == 200
    )


def test_ambiguous_http_framing_closes_connection_without_reading_body(
    verifier, signing_keys
):
    async def unread_body():
        pytest.fail("The reader should reject ambiguous framing before reading.")
        yield b""

    key = signing_keys[0]
    headers = {"Content-Length": "30", "Transfer-Encoding": "chunked"}
    isolated = create_app(delegation_verifier=verifier)
    for application, status in ((app, 401), (isolated, 422)):
        response = post(application, sign(key), headers=headers, content=unread_body())
        validate_response(response, status)
        assert response.headers["connection"] == "close"


def test_candidate_wire_limit_rejects_valid_escaped_message(verifier, signing_keys):
    message = {"conversation_id": CONVERSATION, "content": "😀" * 4000}
    schema = OPERATION["requestBody"]["content"]["application/json"]["schema"]
    validate_contract(schema, message)
    escaped = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode()
    utf8 = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode()
    assert len(escaped) > 48000
    assert len(utf8) > 16000

    isolated = create_app(
        delegation_verifier=verifier, allow_stateless_signed_chat_for_tests=True
    )
    key = signing_keys[0]
    validate_response(post(isolated, sign(key), content=escaped), 422)
    claims = new_claims(body_sha256=hashlib.sha256(utf8).hexdigest())
    validate_response(post(isolated, sign(key, claims), content=utf8), 200)
