import hashlib
import json
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.ai_delegation import DelegationSigner
from app.config import Settings


@pytest.fixture(scope="module")
def signing_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return key, pem


def test_signer_binds_exact_request_and_consent(signing_key):
    key, pem = signing_key
    account, conversation, request = uuid4(), uuid4(), uuid4()
    body = json.dumps(
        {"content": "synthetic", "conversation_id": str(conversation)}
    ).encode()
    token, token_id = DelegationSigner(key_id="test-key", private_key_pem=pem).issue(
        account_id=account,
        conversation_id=conversation,
        request_id=request,
        consent=[("ai_chat", 1, "v1"), ("conversation_retention", 2, "v1")],
        body=body,
        idempotency_key="synthetic-test-key",
        now=100,
    )
    header = jwt.get_unverified_header(token)
    assert header == {
        "alg": "RS256",
        "kid": "test-key",
        "typ": "sakhi-chat-delegation+jwt",
    }
    claims = jwt.decode(
        token,
        key.public_key(),
        algorithms=["RS256"],
        options={
            "verify_exp": False,
            "verify_iat": False,
            "verify_nbf": False,
            "verify_aud": False,
        },
    )
    assert claims["sub"] == str(account) and claims["conversation_id"] == str(
        conversation
    )
    assert claims["request_id"] == str(request) and claims["jti"] == str(token_id)
    assert claims["body_sha256"] == hashlib.sha256(body).hexdigest()
    assert claims["exp"] - claims["iat"] == 60
    assert claims["consent"] == [
        {"scope": "ai_chat", "revision": 1, "policy_version": "v1"},
        {"scope": "conversation_retention", "revision": 2, "policy_version": "v1"},
    ]


@pytest.mark.parametrize(
    "vector",
    [
        [("ai_chat", 1, "v1")],
        [("conversation_retention", 1, "v1"), ("ai_chat", 1, "v1")],
        [("ai_chat", True, "v1"), ("conversation_retention", 1, "v1")],
        [
            ("ai_chat", 1, "v1"),
            ("ai_chat", 1, "v1"),
            ("conversation_retention", 1, "v1"),
        ],
    ],
)
def test_signer_rejects_invalid_consent_vector(signing_key, vector):
    _, pem = signing_key
    conversation = uuid4()
    with pytest.raises(ValueError):
        DelegationSigner(key_id="test", private_key_pem=pem).issue(
            account_id=uuid4(),
            conversation_id=conversation,
            request_id=uuid4(),
            consent=vector,
            body=json.dumps({"conversation_id": str(conversation)}).encode(),
            idempotency_key="synthetic-test-key",
        )


def test_signer_rejects_untrusted_keys(signing_key):
    _, pem = signing_key
    with pytest.raises(ValueError):
        DelegationSigner(key_id="bad/key", private_key_pem=pem)
    with pytest.raises(ValueError):
        DelegationSigner(key_id="key", private_key_pem=b"not a key")


def test_signer_rejects_mismatched_or_duplicate_conversation(signing_key):
    _, pem = signing_key
    conversation = uuid4()
    signer = DelegationSigner(key_id="test", private_key_pem=pem)
    for body in [
        json.dumps({"conversation_id": str(uuid4())}).encode(),
        (
            '{"conversation_id":"'
            + str(conversation)
            + '","conversation_id":"'
            + str(conversation)
            + '"}'
        ).encode(),
    ]:
        with pytest.raises(ValueError):
            signer.issue(
                account_id=uuid4(),
                conversation_id=conversation,
                request_id=uuid4(),
                consent=[("ai_chat", 1, "v1"), ("conversation_retention", 1, "v1")],
                body=body,
                idempotency_key="synthetic-test-key",
            )


def test_synthetic_ai_configuration_is_restricted_to_test_databases():
    from pydantic import ValidationError

    base = {"auth_secret_key": "s" * 32, "synthetic_ai_enabled": True}
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://u:p@localhost/real_data", **base)
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql://u:p@localhost/sakhi_test",
            environment="production",
            **base,
        )
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql://u:p@localhost/sakhi_test",
            sakhi_demo_mode=True,
            **base,
        )
    assert Settings(
        database_url="postgresql://u:p@localhost/sakhi_test", **base
    ).synthetic_ai_enabled
