"""Append-only consent state and authorization helpers."""

import hashlib
import hmac
import json
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import ConsentEvent, IdempotencyRecord

SYNTHETIC_AI_CONSENT_SCOPES = (
    "ai_chat",
    "conversation_retention",
    "cycle_history_ai",
    "observation_ai",
)
APPROVED_CONSENT_SCOPES = (
    "semantic_memory",
    "reminders",
    "history_retention",
    *SYNTHETIC_AI_CONSENT_SCOPES,
)
CURRENT_CONSENT_POLICY_VERSIONS = {
    "semantic_memory": "v1",
    "reminders": "v1",
    "history_retention": "v1",
    "ai_chat": "v1",
    "conversation_retention": "v1",
    "cycle_history_ai": "v1",
    "observation_ai": "v1",
}
CONSENT_SET_OPERATION = "consents.set"


class ConsentLockUnavailable(RuntimeError):
    """The transaction could not acquire its short-lived advisory lock."""


def is_current_consent_policy(scope: str, policy_version: str) -> bool:
    return CURRENT_CONSENT_POLICY_VERSIONS.get(scope) == policy_version


def consent_fingerprint(
    scope: str, granted: bool, policy_version: str, settings: Settings
) -> str:
    """Keyed, canonical replay fingerprint for non-sensitive consent changes."""
    payload = json.dumps(
        {"granted": granted, "policy_version": policy_version, "scope": scope},
        separators=(",", ":"),
        sort_keys=True,
    )
    return hmac.new(
        settings.auth_secret_key.encode("utf-8"),
        b"sakhi-consent-set-v1\x00" + payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def latest_consent_events(
    session: Session, account_id: UUID
) -> dict[str, ConsentEvent]:
    """Return each scope's effective event using revision then UUID as a deterministic tie-breaker."""
    events = session.scalars(
        select(ConsentEvent)
        .where(ConsentEvent.account_id == account_id)
        .order_by(
            ConsentEvent.scope, ConsentEvent.revision.desc(), ConsentEvent.id.desc()
        )
    )
    effective: dict[str, ConsentEvent] = {}
    for event in events:
        effective.setdefault(event.scope, event)
    return effective


def has_affirmative_consent(
    session: Session,
    account_id: UUID,
    scope: str,
    *,
    synthetic_ai_enabled: bool = False,
) -> bool:
    """Fail closed: an absent scope or latest withdrawal is not affirmative consent."""
    if scope not in APPROVED_CONSENT_SCOPES or (
        scope in SYNTHETIC_AI_CONSENT_SCOPES and not synthetic_ai_enabled
    ):
        return False
    event = latest_consent_events(session, account_id).get(scope)
    return bool(
        event
        and event.granted
        and is_current_consent_policy(scope, event.policy_version)
    )


def _lock_scope(
    session: Session, account_id: UUID, scope: str, timeout_seconds: int
) -> None:
    # PostgreSQL transaction advisory lock serializes concurrent appends for one account/scope.
    session.execute(
        text("SELECT set_config('lock_timeout', :timeout, true)"),
        {"timeout": f"{timeout_seconds * 1000}ms"},
    )
    try:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"sakhi-consent-v1:{account_id}:{scope}"},
        )
    except Exception as error:
        raise ConsentLockUnavailable from error


def lock_subject_authorization(
    session: Session, account_id: UUID, timeout_seconds: int
) -> None:
    """Serialize consent changes with future protected synthetic turn commits."""
    session.execute(
        text("SELECT set_config('lock_timeout', :timeout, true)"),
        {"timeout": f"{timeout_seconds * 1000}ms"},
    )
    try:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"sakhi-ai-authorization-v1:{account_id}"},
        )
    except Exception as error:
        raise ConsentLockUnavailable from error


def append_consent_event(
    session: Session,
    account_id: UUID,
    scope: str,
    granted: bool,
    policy_version: str,
    lock_timeout_seconds: int,
) -> ConsentEvent:
    lock_subject_authorization(session, account_id, lock_timeout_seconds)
    _lock_scope(session, account_id, scope, lock_timeout_seconds)
    current_revision = session.scalar(
        select(ConsentEvent.revision)
        .where(ConsentEvent.account_id == account_id, ConsentEvent.scope == scope)
        .order_by(ConsentEvent.revision.desc(), ConsentEvent.id.desc())
        .limit(1)
    )
    event = ConsentEvent(
        account_id=account_id,
        scope=scope,
        granted=granted,
        policy_version=policy_version,
        revision=(current_revision or 0) + 1,
    )
    session.add(event)
    session.flush()
    return event


def consent_response_body(event: ConsentEvent) -> dict[str, Any]:
    assert event.created_at is not None
    return {
        "scope": event.scope,
        "granted": event.granted,
        "policy_version": event.policy_version,
        "updated_at": event.created_at.isoformat(),
        "revision": event.revision,
    }


def replay_consent_change(
    session: Session, account_id: UUID, idempotency_key: str, fingerprint: str
) -> dict[str, Any] | None:
    record = session.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.account_id == account_id,
            IdempotencyRecord.operation == CONSENT_SET_OPERATION,
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
    )
    if record is None:
        return None
    if not hmac.compare_digest(record.request_fingerprint, fingerprint):
        raise ValueError("idempotency_conflict")
    return record.response_body


def store_consent_replay(
    session: Session,
    account_id: UUID,
    idempotency_key: str,
    fingerprint: str,
    response_body: dict[str, Any],
) -> None:
    session.add(
        IdempotencyRecord(
            account_id=account_id,
            operation=CONSENT_SET_OPERATION,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            response_status=200,
            response_body=response_body,
        )
    )
