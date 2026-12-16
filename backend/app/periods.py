"""Owned period-record operations and durable idempotency helpers."""

import hashlib
import hmac
import json
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import IdempotencyRecord, Period


class PeriodConflict(ValueError):
    """A period operation conflicts with state or database integrity rules."""


class PeriodLockUnavailable(RuntimeError):
    """The operation key could not acquire its bounded transaction lock."""


def lock_period_operation(
    session: Session,
    account_id: UUID,
    operation: str,
    idempotency_key: str,
    timeout_seconds: int,
) -> None:
    key = f"sakhi-period-v1:{account_id}:{operation}:{idempotency_key}"
    session.execute(
        text("SELECT set_config('lock_timeout', :timeout, true)"),
        {"timeout": f"{timeout_seconds * 1000}ms"},
    )
    try:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": key},
        )
    except Exception as error:
        raise PeriodLockUnavailable from error


def period_fingerprint(
    operation: str, payload: dict[str, Any], settings: Settings
) -> str:
    """Create a keyed comparison value without retaining request bodies."""
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return hmac.new(
        settings.auth_secret_key.encode("utf-8"),
        b"sakhi-period-v1\x00"
        + operation.encode("utf-8")
        + b"\x00"
        + encoded.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def period_operation(action: str, period_id: UUID | None = None) -> str:
    return f"periods.{action}" if period_id is None else f"periods.{action}:{period_id}"


def period_response_body(period: Period) -> dict[str, Any]:
    return {
        "id": str(period.id),
        "start_date": period.start_date.isoformat(),
        "end_date": period.end_date.isoformat() if period.end_date else None,
        "timezone": period.timezone,
        "source": period.source,
        "revision": period.revision,
    }


def replay_period_operation(
    session: Session,
    account_id: UUID,
    operation: str,
    idempotency_key: str,
    fingerprint: str,
) -> IdempotencyRecord | None:
    record = session.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.account_id == account_id,
            IdempotencyRecord.operation == operation,
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
    )
    if record is None:
        return None
    if not hmac.compare_digest(record.request_fingerprint, fingerprint):
        raise PeriodConflict("idempotency_conflict")
    return record


def store_period_replay(
    session: Session,
    account_id: UUID,
    operation: str,
    idempotency_key: str,
    fingerprint: str,
    status: int,
    body: dict[str, Any],
) -> None:
    session.add(
        IdempotencyRecord(
            account_id=account_id,
            operation=operation,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            response_status=status,
            response_body=body,
        )
    )


def start_period(
    session: Session, account_id: UUID, start_date: date, timezone: str
) -> Period:
    period = Period(
        account_id=account_id,
        start_date=start_date,
        timezone=timezone,
        source="manual",
    )
    session.add(period)
    session.flush()
    return period


def owned_period_for_update(
    session: Session, account_id: UUID, period_id: UUID
) -> Period:
    period = session.scalar(
        select(Period)
        .where(Period.id == period_id, Period.account_id == account_id)
        .with_for_update()
    )
    if period is None:
        raise LookupError("period_not_found")
    return period


def end_period(period: Period, end_date: date) -> Period:
    if period.end_date is not None:
        raise PeriodConflict("period_already_ended")
    if end_date < period.start_date:
        raise PeriodConflict("invalid_period_dates")
    period.end_date = end_date
    period.revision += 1
    return period


def correct_period(
    period: Period,
    start_date: date,
    end_date: date | None,
    timezone: str,
    expected_revision: int,
) -> Period:
    if period.revision != expected_revision:
        raise PeriodConflict("revision_conflict")
    if end_date is not None and end_date < start_date:
        raise PeriodConflict("invalid_period_dates")
    period.start_date = start_date
    period.end_date = end_date
    period.timezone = timezone
    period.revision += 1
    return period


def delete_period(session: Session, period: Period, expected_revision: int) -> None:
    if period.revision != expected_revision:
        raise PeriodConflict("revision_conflict")
    session.delete(period)
