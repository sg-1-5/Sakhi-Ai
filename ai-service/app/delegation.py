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
from pydantic import ValidationError

from app.chat_schemas import ChatInput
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
_REQUIRED_CLAIMS = {"iss", "aud", "sub", "act", "scope", "iat", "exp", "jti"}
_ALLOWED_CLAIMS = _REQUIRED_CLAIMS | {"nbf"}

DelegationErrorCode = Literal[
    "unauthenticated", "forbidden", "token_replayed", "unavailable", "invalid_input"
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


@dataclass(frozen=True, slots=True, repr=False)
class ConsentRevision:
    scope: str
    policy_version: str
    revision: int


@dataclass(frozen=True, slots=True, repr=False)
class TrustedRequestContext(TrustedChatContext):
    request_id: UUID
    conversation_id: UUID
    purpose: str
    consent: tuple[ConsentRevision, ...]
    method: str
    path: str
    body_sha256: str
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class RequestBinding:
    method: str
    path: str
    body: bytes
    idempotency_key: str


_REQUEST_CLAIMS = {
    "request_id",
    "conversation_id",
    "purpose",
    "consent",
    "method",
    "path",
    "body_sha256",
    "idempotency_key",
}
_PURPOSES = frozenset(
    {
        "ai_chat",
        "cycle_history_ai",
        "observation_ai",
        "conversation_retention",
        "semantic_memory",
        "reminders",
        "history_retention",
    }
)
_HASH = re.compile(r"[0-9a-f]{64}")
_IDEMPOTENCY_KEY = re.compile(r"[\x21-\x7e]{16,128}")
_POLICY_VERSION = re.compile(r"v[1-9][0-9]{0,7}")


def _consent_revisions(value: object) -> tuple[ConsentRevision, ...]:
    if not isinstance(value, list) or len(value) > 7:
        raise ValueError("Invalid consent revision vector.")
    entries: list[ConsentRevision] = []
    for item in value:
        if not isinstance(item, dict) or item.keys() != {
            "scope",
            "policy_version",
            "revision",
        }:
            raise ValueError("Invalid consent revision entry.")
        scope = item["scope"]
        policy_version = item["policy_version"]
        revision = item["revision"]
        if (
            not isinstance(scope, str)
            or scope not in _PURPOSES
            or not isinstance(policy_version, str)
            or _POLICY_VERSION.fullmatch(policy_version) is None
            or type(revision) is not int
            or revision < 1
        ):
            raise ValueError("Invalid consent revision entry.")
        if policy_version != "v1":
            raise PermissionError("Unsupported consent policy version.")
        entries.append(ConsentRevision(scope, policy_version, revision))
    if [entry.scope for entry in entries] != sorted({entry.scope for entry in entries}):
        raise ValueError("Consent revisions must be unique and sorted.")
    required_scopes = {"ai_chat", "conversation_retention"}
    if not required_scopes <= {entry.scope for entry in entries}:
        raise PermissionError("Persistent chat consent is required.")
    return tuple(entries)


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

    def verify_authorization(self, values: Sequence[str]) -> TrustedChatContext:
        """Verify a request's complete list of Authorization header values."""
        if len(values) != 1:
            raise DelegationError("unauthenticated")
        scheme, _, token = values[0].partition(" ")
        if scheme.lower() != "bearer":
            raise DelegationError("unauthenticated")
        return self.verify(token.lstrip(" "))

    def verify(self, token: str) -> TrustedChatContext:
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
            scope = claims["scope"]
            if not isinstance(scope, str) or _SCOPE.fullmatch(scope) is None:
                raise ValueError("Malformed delegation scope.")
            issued_at, expires_at = claims["iat"], claims["exp"]
            not_before = claims.get("nbf", issued_at)
            if (
                type(issued_at) is not int
                or type(expires_at) is not int
                or type(not_before) is not int
            ):
                raise ValueError("Expected integer delegation timestamps.")
            if not 0 < expires_at - issued_at <= MAX_LIFETIME_SECONDS:
                raise ValueError("Invalid delegation lifetime.")
            if not issued_at <= not_before < expires_at:
                raise ValueError("Invalid delegation activation time.")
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
        return TrustedChatContext(account_id=account_id, actor=ACTOR, scope=scope)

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


class RequestBoundDelegationVerifier(DelegationVerifier):
    """ADR-011 request-bound profile for isolated synthetic integration tests.

    This class is deliberately not wired into normal FastAPI startup. The claim
    names are an AI-side draft of the ratified binding terms and require Person 2
    coordination before cross-service activation.
    """

    def verify_request_authorization(
        self, values: Sequence[str], binding: RequestBinding
    ) -> TrustedRequestContext:
        if len(values) != 1:
            raise DelegationError("unauthenticated")
        scheme, _, token = values[0].partition(" ")
        if scheme.lower() != "bearer":
            raise DelegationError("unauthenticated")
        return self.verify_request(token.lstrip(" "), binding)

    def verify_request(
        self, token: str, binding: RequestBinding
    ) -> TrustedRequestContext:
        try:
            claims = self._verified_claims(token)
            required = _REQUIRED_CLAIMS | _REQUEST_CLAIMS
            allowed = _ALLOWED_CLAIMS | _REQUEST_CLAIMS
            if not required <= claims.keys() <= allowed:
                raise ValueError("Unexpected delegation claims.")
            if claims["iss"] != ISSUER or claims["aud"] != AUDIENCE:
                raise ValueError("Incorrect delegation issuer or audience.")
            if claims["act"] != {"sub": ACTOR}:
                raise ValueError("Incorrect delegation actor.")
            account_id = _uuid_claim(claims["sub"])
            token_id = _uuid_claim(claims["jti"])
            request_id = _uuid_claim(claims["request_id"])
            conversation_id = _uuid_claim(claims["conversation_id"])
            if token_id.version != 4:
                raise ValueError("Expected a UUIDv4 token identifier.")
            scope = claims["scope"]
            if scope != CHAT_SCOPE:
                raise PermissionError("The delegation does not allow chat.")
            issued_at, expires_at = claims["iat"], claims["exp"]
            not_before = claims.get("nbf", issued_at)
            if (
                type(issued_at) is not int
                or type(expires_at) is not int
                or type(not_before) is not int
                or not 0 < expires_at - issued_at <= MAX_LIFETIME_SECONDS
                or not issued_at <= not_before < expires_at
            ):
                raise ValueError("Invalid delegation timestamps.")

            purpose = claims["purpose"]
            method = claims["method"]
            path = claims["path"]
            body_sha256 = claims["body_sha256"]
            idempotency_key = claims["idempotency_key"]
            if purpose != "ai_chat":
                raise PermissionError("The delegation purpose is not chat.")
            if (
                method != binding.method
                or path != binding.path
                or method != "POST"
                or path != "/internal/v1/chat/messages"
            ):
                raise ValueError("Request target mismatch.")
            if len(binding.body) > 32768:
                raise DelegationError("invalid_input")
            if (
                not isinstance(body_sha256, str)
                or _HASH.fullmatch(body_sha256) is None
                or body_sha256 != hashlib.sha256(binding.body).hexdigest()
            ):
                raise ValueError("Request body hash mismatch.")
            if (
                not isinstance(idempotency_key, str)
                or _IDEMPOTENCY_KEY.fullmatch(idempotency_key) is None
                or idempotency_key != binding.idempotency_key
            ):
                raise ValueError("Idempotency binding mismatch.")
            try:
                message = ChatInput.model_validate(_json_object(binding.body))
            except (TypeError, ValueError, ValidationError, RecursionError):
                raise DelegationError("invalid_input") from None
            if message.conversation_id != conversation_id:
                raise ValueError("Conversation binding mismatch.")
            if message.confirm_proposal_id is not None:
                raise DelegationError("invalid_input")
            consent = _consent_revisions(claims["consent"])
        except DelegationError:
            raise
        except PermissionError:
            raise DelegationError("forbidden") from None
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
        try:
            result = self._replay_store.reserve(
                ISSUER, token_id, expires_at=accept_until, now=now
            )
        except Exception:  # noqa: BLE001
            raise DelegationError("unavailable") from None
        if result is Reservation.REPLAYED:
            raise DelegationError("token_replayed")
        if result is Reservation.EXPIRED:
            raise DelegationError("unauthenticated")
        if result is not Reservation.RESERVED:
            raise DelegationError("unavailable")
        return TrustedRequestContext(
            account_id=account_id,
            actor=ACTOR,
            scope=scope,
            request_id=request_id,
            conversation_id=conversation_id,
            purpose=purpose,
            consent=consent,
            method=method,
            path=path,
            body_sha256=body_sha256,
            idempotency_key=idempotency_key,
        )
