import hashlib
import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from jwt import InvalidTokenError, api_jws
from jwt.utils import base64url_decode

from app.replay import ReplayStore, Reservation

# Provisional Sprint 2A profile. The normal app does not wire this verifier.
ISSUER = "sakhi-backend"
AUDIENCE = "sakhi-ai-service"
ACTOR = "sakhi-backend"
CHAT_SCOPE = "chat:run"
TOKEN_TYPE = "sakhi-chat-delegation+jwt"
ALGORITHM = "RS256"
MAX_TOKEN_LENGTH = 4096
MAX_LIFETIME_SECONDS = 60
CLOCK_SKEW_SECONDS = 5

_KID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_COMPACT_TOKEN = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2}")
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+(?: [\x21\x23-\x5b\x5d-\x7e]+)*")
_REQUIRED_CLAIMS = {
    "iss",
    "aud",
    "sub",
    "act",
    "scope",
    "iat",
    "nbf",
    "exp",
    "jti",
    "purpose",
    "consent",
    "request_id",
    "method",
    "path",
    "body_sha256",
    "idempotency_key",
    "conversation_id",
}
_ALLOWED_CLAIMS = _REQUIRED_CLAIMS
_CONSENT_SCOPES = (
    "ai_chat",
    "conversation_retention",
    "cycle_history_ai",
    "history_retention",
    "observation_ai",
    "reminders",
    "semantic_memory",
)

DelegationErrorCode = Literal[
    "unauthenticated", "forbidden", "token_replayed", "unavailable"
]


class DelegationError(Exception):
    def __init__(self, code: DelegationErrorCode) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True, repr=False)
class TrustedChatContext:
    account_id: UUID
    actor: str
    scope: str
    token_id: UUID
    request_id: UUID
    conversation_id: UUID
    purpose: str
    consent: tuple[tuple[str, int, str], ...]
    idempotency_key: str


def _unique_json_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError("Duplicate JSON member.")
        fields[name] = value
    return fields


def _json_object(raw: bytes) -> dict[str, object]:
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_members)
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object.")
    return value


def _uuid_claim(value: object) -> UUID:
    if not isinstance(value, str):
        raise TypeError("Expected a UUID string.")
    parsed = UUID(value)
    if str(parsed) != value:
        raise ValueError("Expected canonical lowercase UUID text.")
    return parsed


class DelegationVerifier:
    def __init__(
        self,
        public_keys: Mapping[str, bytes],
        replay_store: ReplayStore,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not public_keys:
            raise ValueError("At least one trusted delegation key is required.")
        self._keys: dict[str, RSAPublicKey] = {}
        for key_id, pem in public_keys.items():
            if not isinstance(key_id, str) or _KID.fullmatch(key_id) is None:
                raise ValueError("Invalid delegation key identifier in configuration.")
            try:
                key = load_pem_public_key(pem)
            except (TypeError, ValueError, UnsupportedAlgorithm):
                raise ValueError(
                    "Invalid delegation public key in configuration."
                ) from None
            if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
                raise ValueError(
                    "Delegation requires an RSA public key of at least 2048 bits."
                )
            self._keys[key_id] = key
        self._replay_store = replay_store
        self._clock = clock

    def verify_authorization(
        self,
        values: Sequence[str],
        *,
        method: str,
        path: str,
        body: bytes,
        idempotency_key: str,
    ) -> TrustedChatContext:
        """Verify a request's complete list of Authorization header values."""
        if len(values) != 1:
            raise DelegationError("unauthenticated")
        scheme, _, token = values[0].partition(" ")
        if scheme.lower() != "bearer":
            raise DelegationError("unauthenticated")
        return self.verify(
            token.lstrip(" "),
            method=method,
            path=path,
            body=body,
            idempotency_key=idempotency_key,
        )

    def verify(
        self,
        token: str,
        *,
        method: str = "POST",
        path: str = "/internal/v1/chat/messages",
        body: bytes = (
            b'{"content":"Synthetic sample",'
            b'"conversation_id":"ab000000-0000-4000-8000-000000000002"}'
        ),
        idempotency_key: str = "synthetic-operation-001",
    ) -> TrustedChatContext:
        try:
            claims = self._verified_claims(token)
            if not _REQUIRED_CLAIMS <= claims.keys() <= _ALLOWED_CLAIMS:
                raise ValueError("Unexpected delegation claims.")
            if claims["iss"] != ISSUER or claims["aud"] != AUDIENCE:
                raise ValueError("Incorrect delegation issuer or audience.")
            if claims["act"] != {"sub": ACTOR}:
                raise ValueError("Incorrect delegation actor.")
            account_id = _uuid_claim(claims["sub"])
            token_id = _uuid_claim(claims["jti"])
            if token_id.version != 4:
                raise ValueError("Expected a UUIDv4 token identifier.")
            request_id = _uuid_claim(claims["request_id"])
            conversation_id = _uuid_claim(claims["conversation_id"])
            scope = claims["scope"]
            if not isinstance(scope, str) or _SCOPE.fullmatch(scope) is None:
                raise ValueError("Malformed delegation scope.")
            issued_at, expires_at = claims["iat"], claims["exp"]
            not_before = claims.get("nbf", issued_at)
            if (
                type(issued_at) is not int
                or type(expires_at) is not int
                or type(not_before) is not int
                or issued_at < 0
                or not_before < 0
                or expires_at < 1
            ):
                raise ValueError("Expected integer delegation timestamps.")
            if not 0 < expires_at - issued_at <= MAX_LIFETIME_SECONDS:
                raise ValueError("Invalid delegation lifetime.")
            if not issued_at <= not_before < expires_at:
                raise ValueError("Invalid delegation activation time.")
            if claims["purpose"] != "ai_chat":
                raise ValueError("Incorrect delegation purpose.")
            consent = self._validate_consent(claims["consent"])
            if (
                claims["method"] != method
                or claims["path"] != path
                or claims["body_sha256"] != hashlib.sha256(body).hexdigest()
                or claims["idempotency_key"] != idempotency_key
            ):
                raise ValueError("Request does not match delegation.")
            if (
                not isinstance(idempotency_key, str)
                or not 16 <= len(idempotency_key) <= 128
                or claims["idempotency_key"] != idempotency_key
            ):
                raise ValueError("Invalid idempotency key.")
            body_object = _json_object(body)
            if body_object.get("conversation_id") != str(conversation_id):
                raise ValueError("Conversation does not match delegation.")
        except (InvalidTokenError, TypeError, ValueError, RecursionError):
            raise DelegationError("unauthenticated") from None

        try:
            now = self._clock()
            if not math.isfinite(now):
                raise ValueError("Invalid verifier clock.")
        except Exception:  # noqa: BLE001
            raise DelegationError("unavailable") from None
        accept_until = expires_at + CLOCK_SKEW_SECONDS
        if now < not_before - CLOCK_SKEW_SECONDS or now >= accept_until:
            raise DelegationError("unauthenticated")
        if scope != CHAT_SCOPE:
            raise DelegationError("forbidden")

        try:
            result = self._replay_store.reserve(
                ISSUER, token_id, expires_at=accept_until, now=now
            )
        except Exception:  # noqa: BLE001
            # Storage drivers may put credentials, IDs, or topology in exceptions.
            raise DelegationError("unavailable") from None
        if result is Reservation.REPLAYED:
            raise DelegationError("token_replayed")
        if result is Reservation.EXPIRED:
            raise DelegationError("unauthenticated")
        if result is not Reservation.RESERVED:
            raise DelegationError("unavailable")
        return TrustedChatContext(
            account_id=account_id,
            actor=ACTOR,
            scope=scope,
            token_id=token_id,
            request_id=request_id,
            conversation_id=conversation_id,
            purpose="ai_chat",
            consent=consent,
            idempotency_key=idempotency_key,
        )

    @staticmethod
    def _validate_consent(value: object) -> tuple[tuple[str, int, str], ...]:
        if not isinstance(value, list) or not 1 <= len(value) <= 7:
            raise ValueError("Invalid consent revision vector.")
        result: list[tuple[str, int, str]] = []
        for binding in value:
            if not isinstance(binding, dict) or binding.keys() != {
                "scope",
                "revision",
                "policy_version",
            }:
                raise ValueError("Invalid consent binding.")
            scope, revision, policy = (
                binding["scope"],
                binding["revision"],
                binding["policy_version"],
            )
            if (
                not isinstance(scope, str)
                or scope not in _CONSENT_SCOPES
                or type(revision) is not int
                or revision < 1
                or not isinstance(policy, str)
                or policy != "v1"
            ):
                raise ValueError("Invalid consent binding.")
            result.append((scope, revision, policy))
        scopes = [item[0] for item in result]
        if scopes != sorted(scopes) or len(set(scopes)) != len(scopes):
            raise ValueError("Consent vector must be sorted and unique.")
        if not {"ai_chat", "conversation_retention"}.issubset(scopes):
            raise ValueError("Persistent chat consent is required.")
        return tuple(result)

    def _verified_claims(self, token: str) -> dict[str, object]:
        if len(token) > MAX_TOKEN_LENGTH or _COMPACT_TOKEN.fullmatch(token) is None:
            raise ValueError("Invalid compact delegation token.")
        protected = token.partition(".")[0].encode("ascii")
        header = _json_object(base64url_decode(protected))
        if header.keys() != {"alg", "typ", "kid"}:
            raise ValueError("Unexpected delegation header.")
        if header["alg"] != ALGORITHM or header["typ"] != TOKEN_TYPE:
            raise ValueError("Incorrect delegation algorithm or type.")
        key_id = header["kid"]
        if not isinstance(key_id, str) or key_id not in self._keys:
            raise ValueError("Untrusted delegation key identifier.")

        # PyJWT verifies the signed bytes. This profile validates the claims and
        # their timing against the injected clock after signature verification.
        verified = api_jws.decode_complete(
            token, key=self._keys[key_id], algorithms=[ALGORITHM]
        )
        return _json_object(verified["payload"])
