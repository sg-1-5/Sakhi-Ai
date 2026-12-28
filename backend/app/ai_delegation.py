"""Synthetic integration delegation signing primitive; not wired to HTTP."""

import hashlib
import json
import re
import time
from collections.abc import Sequence
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

_SCOPES = frozenset(
    {
        "ai_chat",
        "conversation_retention",
        "cycle_history_ai",
        "observation_ai",
        "history_retention",
        "semantic_memory",
        "reminders",
    }
)


class DelegationSigner:
    """Sign only already-authorized synthetic requests using a configured key."""

    def __init__(self, *, key_id: str, private_key_pem: bytes) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key_id):
            raise ValueError("invalid signing configuration")
        try:
            key = load_pem_private_key(private_key_pem, password=None)
            if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("invalid signing configuration") from None
        self._key_id = key_id
        self._key = key

    def issue(
        self,
        *,
        account_id: UUID,
        conversation_id: UUID,
        request_id: UUID,
        consent: Sequence[tuple[str, int, str]],
        body: bytes,
        idempotency_key: str,
        now: int | None = None,
    ) -> tuple[str, UUID]:
        if not all(
            isinstance(value, UUID)
            for value in (account_id, conversation_id, request_id)
        ):
            raise ValueError("invalid delegation request")
        if (
            not isinstance(body, bytes)
            or len(body) > 32768
            or not 16 <= len(idempotency_key) <= 128
        ):
            raise ValueError("invalid delegation request")

        def unique_members(pairs):
            result = {}
            for name, value in pairs:
                if name in result:
                    raise ValueError("duplicate JSON member")
                result[name] = value
            return result

        try:
            request_body = json.loads(
                body.decode("utf-8"), object_pairs_hook=unique_members
            )
            if not isinstance(request_body, dict) or request_body.get(
                "conversation_id"
            ) != str(conversation_id):
                raise ValueError
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise ValueError("invalid delegation request") from None
        if not consent or len(consent) > 7:
            raise ValueError("invalid delegation request")
        vector = []
        for scope, revision, version in consent:
            if (
                scope not in _SCOPES
                or type(revision) is not int
                or revision < 1
                or not isinstance(version, str)
                or not 1 <= len(version) <= 40
            ):
                raise ValueError("invalid delegation request")
            vector.append(
                {"scope": scope, "revision": revision, "policy_version": version}
            )
        scopes = [item["scope"] for item in vector]
        if scopes != sorted(set(scopes)) or not {
            "ai_chat",
            "conversation_retention",
        } <= set(scopes):
            raise ValueError("invalid delegation request")
        issued = int(time.time()) if now is None else now
        if type(issued) is not int or issued < 0:
            raise ValueError("invalid delegation request")
        token_id = uuid4()
        claims = {
            "iss": "sakhi-backend",
            "aud": "sakhi-ai-service",
            "sub": str(account_id),
            "act": {"sub": "sakhi-backend"},
            "scope": "chat:run",
            "iat": issued,
            "nbf": issued,
            "exp": issued + 60,
            "jti": str(token_id),
            "purpose": "ai_chat",
            "consent": vector,
            "request_id": str(request_id),
            "conversation_id": str(conversation_id),
            "method": "POST",
            "path": "/internal/v1/chat/messages",
            "body_sha256": hashlib.sha256(body).hexdigest(),
            "idempotency_key": idempotency_key,
        }
        token = jwt.encode(
            claims,
            self._key,
            algorithm="RS256",
            headers={"typ": "sakhi-chat-delegation+jwt", "kid": self._key_id},
        )
        return token, token_id
