import hashlib
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.delegation import (
    DelegationError,
    RequestBinding,
    RequestBoundDelegationVerifier,
)
from app.replay import InMemoryReplayStore, Reservation

NOW = 1893456000
ISSUER = "sakhi-backend"
KEY_ID = "synthetic-current"
ACCOUNT_ID = "ab000000-0000-4000-8000-000000000001"
CONVERSATION_ID = UUID("bc000000-0000-4000-8000-000000000002")
BODY = (
    b'{"conversation_id":"bc000000-0000-4000-8000-000000000002","content":"fictional"}'
)
IDEMPOTENCY_KEY = "synthetic-idempotency-0001"
PATH = "/internal/v1/chat/messages"


@dataclass
class FakeClock:
    now: float = NOW

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_pem(key):
    return key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )


def binding(**overrides):
    values = {
        "method": "POST",
        "path": PATH,
        "body": BODY,
        "idempotency_key": IDEMPOTENCY_KEY,
    }
    return RequestBinding(**(values | overrides))


def claims(**overrides):
    return {
        "iss": ISSUER,
        "aud": "sakhi-ai-service",
        "sub": ACCOUNT_ID,
        "act": {"sub": ISSUER},
        "scope": "chat:run",
        "iat": NOW,
        "exp": NOW + 30,
        "jti": str(uuid4()),
        "request_id": str(uuid4()),
        "conversation_id": str(CONVERSATION_ID),
        "purpose": "ai_chat",
        "consent": [
            {"scope": "ai_chat", "policy_version": "v1", "revision": 3},
            {
                "scope": "conversation_retention",
                "policy_version": "v1",
                "revision": 2,
            },
        ],
        "method": "POST",
        "path": PATH,
        "body_sha256": hashlib.sha256(BODY).hexdigest(),
        "idempotency_key": IDEMPOTENCY_KEY,
        **overrides,
    }


def sign(key, payload=None):
    return jwt.encode(
        claims() if payload is None else payload,
        key,
        algorithm="RS256",
        headers={"typ": "sakhi-chat-delegation+jwt", "kid": KEY_ID},
    )


def sign_raw(key, payload: bytes):
    return jwt.api_jws.encode(
        payload,
        key,
        algorithm="RS256",
        headers={"typ": "sakhi-chat-delegation+jwt", "kid": KEY_ID},
    )


@pytest.fixture
def replay_store():
    return InMemoryReplayStore()


@pytest.fixture
def verifier(signing_key, replay_store):
    return RequestBoundDelegationVerifier(
        {KEY_ID: public_pem(signing_key)}, replay_store, clock=FakeClock()
    )


def test_verified_context_is_request_bound_and_keeps_identity_out_of_repr(
    verifier, signing_key
):
    context = verifier.verify_request(sign(signing_key), binding())

    assert context.account_id == UUID(ACCOUNT_ID)
    assert context.purpose == "ai_chat"
    assert context.consent[0].revision == 3
    assert context.request_id
    assert ACCOUNT_ID not in repr(context)
    assert BODY.decode() not in repr(context)


@pytest.mark.parametrize(
    "changed_binding",
    [
        {"method": "PUT"},
        {"path": "/internal/v1/chat/other"},
        {"body": BODY + b" "},
        {"idempotency_key": "synthetic-idempotency-0002"},
    ],
)
def test_binding_mismatch_fails_before_replay_reservation(
    verifier, signing_key, changed_binding
):
    token = sign(signing_key)
    with pytest.raises(DelegationError, match="^unauthenticated$"):
        verifier.verify_request(token, binding(**changed_binding))

    # A corrected retry can still reserve the jti: invalid bindings consumed none.
    assert verifier.verify_request(token, binding()).purpose == "ai_chat"


def test_signed_conversation_id_must_match_validated_body(verifier, signing_key):
    token = sign(
        signing_key,
        claims(conversation_id="bc000000-0000-4000-8000-000000000003"),
    )
    with pytest.raises(DelegationError, match="^unauthenticated$"):
        verifier.verify_request(token, binding())


def test_invalid_body_is_sanitized_before_replay_reservation(signing_key):
    class CountingStore:
        reservations = 0

        def reserve(self, issuer, token_id, *, expires_at, now):
            self.reservations += 1
            return Reservation.RESERVED

    store = CountingStore()
    verifier = RequestBoundDelegationVerifier(
        {KEY_ID: public_pem(signing_key)}, store, clock=FakeClock()
    )
    malformed = b'{"conversation_id":"bc000000-0000-4000-8000-000000000002","content":'
    token = sign(
        signing_key,
        claims(body_sha256=hashlib.sha256(malformed).hexdigest()),
    )
    with pytest.raises(DelegationError, match="^invalid_input$"):
        verifier.verify_request(token, binding(body=malformed))
    assert store.reservations == 0


@pytest.mark.parametrize(
    "consent",
    [
        [{"scope": "ai_chat", "policy_version": "v1", "revision": True}],
        [
            {
                "scope": "conversation_retention",
                "policy_version": "v1",
                "revision": 2,
            },
            {"scope": "ai_chat", "policy_version": "v1", "revision": 3},
        ],
        [
            {"scope": "ai_chat", "policy_version": "v1", "revision": 1},
            {"scope": "ai_chat", "policy_version": "v1", "revision": 3},
            {
                "scope": "conversation_retention",
                "policy_version": "v1",
                "revision": 2,
            },
        ],
    ],
)
def test_invalid_consent_revision_vector_is_rejected(verifier, signing_key, consent):
    with pytest.raises(DelegationError, match="^unauthenticated$"):
        verifier.verify_request(sign(signing_key, claims(consent=consent)), binding())


def test_wrong_purpose_is_forbidden(verifier, signing_key):
    with pytest.raises(DelegationError, match="^forbidden$"):
        verifier.verify_request(
            sign(signing_key, claims(purpose="semantic_memory")), binding()
        )


def test_missing_retention_grant_or_unknown_policy_is_forbidden(verifier, signing_key):
    missing_retention = claims(
        consent=[{"scope": "ai_chat", "policy_version": "v1", "revision": 3}]
    )
    unknown_policy = claims(
        consent=[
            {"scope": "ai_chat", "policy_version": "v2", "revision": 3},
            {
                "scope": "conversation_retention",
                "policy_version": "v1",
                "revision": 2,
            },
        ]
    )
    for payload in (missing_retention, unknown_policy):
        with pytest.raises(DelegationError, match="^forbidden$"):
            verifier.verify_request(sign(signing_key, payload), binding())


@pytest.mark.parametrize("duplicate_member", ["scope", "revision"])
def test_duplicate_claim_or_consent_member_is_rejected(
    verifier, signing_key, duplicate_member
):
    encoded = json.dumps(claims(), separators=(",", ":"))
    if duplicate_member == "scope":
        encoded = encoded[:-1] + ',"scope":"chat:run"}'
    else:
        encoded = encoded.replace('"revision":3', '"revision":3,"revision":4')
    token = sign_raw(signing_key, encoded.encode())
    with pytest.raises(DelegationError, match="^unauthenticated$"):
        verifier.verify_request(token, binding())


def test_replay_is_rejected_after_one_atomic_reservation(verifier, signing_key):
    token = sign(signing_key)
    verifier.verify_request(token, binding())
    with pytest.raises(DelegationError, match="^token_replayed$"):
        verifier.verify_request(token, binding())


def test_replay_store_failure_fails_closed(signing_key):
    class BrokenStore:
        def reserve(self, issuer, token_id, *, expires_at, now):
            raise RuntimeError("synthetic storage details")

    verifier = RequestBoundDelegationVerifier(
        {KEY_ID: public_pem(signing_key)}, BrokenStore(), clock=FakeClock()
    )
    with pytest.raises(DelegationError, match="^unavailable$"):
        verifier.verify_request(sign(signing_key), binding())


def test_replay_store_protocol_result_must_be_reserved(signing_key):
    class InvalidStore:
        def reserve(self, issuer, token_id, *, expires_at, now):
            return Reservation.REPLAYED

    verifier = RequestBoundDelegationVerifier(
        {KEY_ID: public_pem(signing_key)}, InvalidStore(), clock=FakeClock()
    )
    with pytest.raises(DelegationError, match="^token_replayed$"):
        verifier.verify_request(sign(signing_key), binding())
