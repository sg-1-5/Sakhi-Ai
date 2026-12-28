"""Fail-closed authorization checks for synthetic integration transactions.

Callers must commit or roll back promptly: the subject lock is held until the
transaction ends and must never be held across an inference or network call.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.consents import (
    is_current_consent_policy,
    latest_consent_events,
    lock_subject_authorization,
)
from app.models import Account, BleedingObservation, Period, SymptomObservation
from app.models import Session as BrowserSession


class AuthorizationDenied(Exception):
    """The current synthetic authorization state is unavailable or insufficient."""


def recheck_authorization(
    db: Session,
    settings: Settings,
    *,
    account_id: UUID,
    session_id: UUID,
    scopes: frozenset[str],
    expected_consent: tuple[tuple[str, int, str], ...] | None = None,
    dependencies: tuple[tuple[str, UUID, int], ...] = (),
) -> tuple[tuple[str, int, str], ...]:
    """Revalidate live session, consent and owned revisions under the subject lock."""
    required = frozenset({"ai_chat", "conversation_retention"})
    allowed = required | {"cycle_history_ai", "observation_ai", "semantic_memory"}
    if (
        not settings.synthetic_ai_enabled
        or not required <= scopes
        or not scopes <= allowed
    ):
        raise AuthorizationDenied
    lock_subject_authorization(db, account_id, settings.consent_lock_timeout_seconds)
    current = db.execute(
        select(Account, BrowserSession)
        .join(BrowserSession, BrowserSession.account_id == Account.id)
        .where(Account.id == account_id, BrowserSession.id == session_id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if current is None:
        raise AuthorizationDenied
    account, browser_session = current
    if (
        not account.is_active
        or not account.email.endswith("@example.test")
        or browser_session.revoked_at is not None
        or browser_session.expires_at <= datetime.now(UTC)
    ):
        raise AuthorizationDenied
    events = latest_consent_events(db, account_id)
    vector = []
    for scope in sorted(scopes):
        event = events.get(scope)
        if (
            event is None
            or not event.granted
            or not is_current_consent_policy(scope, event.policy_version)
        ):
            raise AuthorizationDenied
        vector.append((scope, event.revision, event.policy_version))
    result = tuple(vector)
    if expected_consent is not None and result != expected_consent:
        raise AuthorizationDenied
    models = {
        "period": Period,
        "symptom": SymptomObservation,
        "bleeding": BleedingObservation,
    }
    for kind, record_id, revision in dependencies:
        model = models.get(kind)
        if (
            model is None
            or (kind == "period" and "cycle_history_ai" not in scopes)
            or (kind != "period" and "observation_ai" not in scopes)
        ):
            raise AuthorizationDenied
        current_revision = db.scalar(
            select(model.revision).where(
                model.id == record_id, model.account_id == account_id
            )
        )
        if current_revision != revision:
            raise AuthorizationDenied
    return result
