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

APPROVED_CONSENT_SCOPES = ("semantic_memory", "reminders", "history_retention")
CONSENT_SET_OPERATION = "consents.set"


def consent_fingerprint(scope: str, granted: bool, policy_version: str, settings: Settings) -> str:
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


def latest_consent_events(session: Session, account_id: UUID) -> dict[str, ConsentEvent]:
    """Return each scope's effective event using revision then UUID as a deterministic tie-breaker."""
    events = session.scalars(
        select(ConsentEvent)
        .where(ConsentEvent.account_id == account_id)
        .order_by(ConsentEvent.scope, ConsentEvent.revision.desc(), ConsentEvent.id.desc())
    )
    effective: dict[str, ConsentEvent] = {}
    for event in events:
        effective.setdefault(event.scope, event)
    return effective


def has_affirmative_consent(session: Session, account_id: UUID, scope: str) -> bool:
    """Fail closed: an absent scope or latest withdrawal is not affirmative consent."""
    if scope not in APPROVED_CONSENT_SCOPES:
        return False
    event = latest_consent_events(session, account_id).get(scope)
    return bool(event and event.granted)


def _lock_scope(session: Session, account_id: UUID, scope: str) -> None:
    # PostgreSQL transaction advisory lock serializes concurrent appends for one account/scope.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"sakhi-consent-v1:{account_id}:{scope}"},
    )


def append_consent_event(
    session: Session,
    account_id: UUID,
    scope: str,
    granted: bool,
    policy_version: str,
) -> ConsentEvent:
    _lock_scope(session, account_id, scope)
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
