"""Owner-scoped observation persistence, replay receipts, and bounded history."""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import and_, or_, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, SettingsConfigurationError
from app.models import (
    BleedingObservation,
    ObservationReceipt,
    Period,
    SymptomObservation,
)

ObservationKind = Literal["symptoms", "bleeding"]
Observation = SymptomObservation | BleedingObservation
_AAD = b"sakhi-observation-cursor-v1\x00"


class ObservationConflict(ValueError):
    pass


class ObservationMissing(LookupError):
    pass


class ObservationGone(LookupError):
    pass


class ObservationUnavailable(RuntimeError):
    pass


class InvalidObservationCursor(ValueError):
    pass


def model_for(kind: ObservationKind):
    return SymptomObservation if kind == "symptoms" else BleedingObservation


def observation_body(record: Observation) -> dict[str, Any]:
    observation: dict[str, Any] = {
        "date": record.date.isoformat(),
        "timezone": record.timezone,
        "period_id": str(record.period_id) if record.period_id else None,
    }
    fields = (
        ("kind", "severity")
        if isinstance(record, SymptomObservation)
        else (
            "flow",
            "overflow",
            "leakage_count",
            "product_type",
            "product_change_count",
            "observation_minutes",
            "window_complete",
            "window_start",
        )
    )
    for field in fields:
        value = getattr(record, field)
        if value is None:
            continue
        if field == "window_start":
            value = value.astimezone(ZoneInfo(record.timezone)).isoformat()
        observation[field] = value
    return {
        "id": str(record.id),
        "observation": observation,
        "source": record.source,
        "revision": record.revision,
    }


def _fingerprint(label: bytes, payload: dict[str, Any], settings: Settings) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=lambda value: (
            value.isoformat() if isinstance(value, (date, datetime)) else str(value)
        ),
    ).encode("utf-8")
    return hmac.new(
        settings.auth_secret_key.encode(), label + encoded, hashlib.sha256
    ).hexdigest()


def request_fingerprint(
    operation: str, payload: dict[str, Any], settings: Settings
) -> str:
    return _fingerprint(
        b"sakhi-observation-request-v1\x00" + operation.encode() + b"\x00",
        payload,
        settings,
    )


def state_fingerprint(body: dict[str, Any], settings: Settings) -> str:
    return _fingerprint(b"sakhi-observation-state-v1\x00", body, settings)


def operation_name(
    kind: ObservationKind, action: str, resource_id: UUID | None = None
) -> str:
    return f"observations.{kind}.{action}" + (f":{resource_id}" if resource_id else "")


def _lock_receipt(
    session: Session, account_id: UUID, operation: str, key: str, settings: Settings
) -> None:
    name = f"sakhi-observation-v1:{account_id}:{operation}:{key}"
    try:
        session.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"),
            {"timeout": f"{settings.consent_lock_timeout_seconds * 1000}ms"},
        )
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": name},
        )
    except DBAPIError:
        session.rollback()
        raise ObservationUnavailable from None


def _receipt(
    session: Session, account_id: UUID, operation: str, key: str
) -> ObservationReceipt | None:
    record = session.scalar(
        select(ObservationReceipt).where(
            ObservationReceipt.account_id == account_id,
            ObservationReceipt.operation == operation,
            ObservationReceipt.idempotency_key == key,
        )
    )
    if record is not None and record.expires_at <= datetime.now(UTC):
        session.delete(record)
        session.flush()
        return None
    return record


def _owned_record(
    session: Session,
    kind: ObservationKind,
    account_id: UUID,
    resource_id: UUID,
    *,
    lock: bool = False,
) -> Observation:
    model = model_for(kind)
    query = select(model).where(model.id == resource_id, model.account_id == account_id)
    if lock:
        query = query.with_for_update()
    record = session.scalar(query)
    if record is None:
        raise ObservationMissing
    return record


def _replay(
    session: Session,
    kind: ObservationKind,
    account_id: UUID,
    receipt: ObservationReceipt,
    fingerprint: str,
    settings: Settings,
) -> tuple[int, dict[str, Any] | None]:
    if not hmac.compare_digest(receipt.request_fingerprint, fingerprint):
        raise ObservationConflict
    if receipt.response_status == 204:
        return 204, None
    try:
        record = _owned_record(session, kind, account_id, receipt.resource_id)
    except ObservationMissing:
        raise ObservationGone from None
    body = observation_body(record)
    if (
        record.revision != receipt.resource_revision
        or not receipt.state_fingerprint
        or not hmac.compare_digest(
            receipt.state_fingerprint, state_fingerprint(body, settings)
        )
    ):
        raise ObservationConflict
    return receipt.response_status, body


def _check_period(session: Session, account_id: UUID, period_id: UUID | None) -> None:
    if period_id is None:
        return
    period = session.scalar(
        select(Period.id)
        .where(Period.id == period_id, Period.account_id == account_id)
        .with_for_update(read=True, key_share=True)
    )
    if period is None:
        raise ObservationMissing


def _store_receipt(
    session: Session,
    account_id: UUID,
    operation: str,
    key: str,
    fingerprint: str,
    status: int,
    record: Observation,
    settings: Settings,
) -> None:
    current_state = (
        state_fingerprint(observation_body(record), settings) if status != 204 else None
    )
    session.execute(
        text("""
            WITH stamp AS MATERIALIZED (SELECT clock_timestamp() AS recorded_at)
            INSERT INTO observation_receipts
            (id, account_id, operation, idempotency_key, request_fingerprint,
             state_fingerprint, response_status, resource_id, resource_revision,
             recorded_at, expires_at)
            SELECT CAST(:id AS uuid), CAST(:account_id AS uuid), :operation, :key,
                   :fingerprint, :state, :status, CAST(:resource_id AS uuid), :revision,
                   stamp.recorded_at, stamp.recorded_at + interval '604800 seconds'
            FROM stamp
        """),
        {
            "id": str(uuid4()),
            "account_id": str(account_id),
            "operation": operation,
            "key": key,
            "fingerprint": fingerprint,
            "state": current_state,
            "status": status,
            "resource_id": str(record.id),
            "revision": record.revision if status != 204 else None,
        },
    )


def mutate_observation(
    session: Session,
    kind: ObservationKind,
    action: Literal["create", "correct", "delete"],
    account_id: UUID,
    key: str,
    payload: dict[str, Any],
    settings: Settings,
    resource_id: UUID | None = None,
) -> tuple[int, dict[str, Any] | None]:
    operation = operation_name(kind, action, resource_id)
    fingerprint = request_fingerprint(operation, payload, settings)
    _lock_receipt(session, account_id, operation, key, settings)
    try:
        receipt = _receipt(session, account_id, operation, key)
        if receipt is not None:
            result = _replay(session, kind, account_id, receipt, fingerprint, settings)
            session.rollback()
            return result
        if action == "create":
            _check_period(session, account_id, payload.get("period_id"))
            model = model_for(kind)
            record = model(account_id=account_id, source="manual", **payload)
            session.add(record)
            status = 201
        else:
            assert resource_id is not None
            record = _owned_record(session, kind, account_id, resource_id, lock=True)
            expected_revision = payload["expected_revision"]
            if record.revision != expected_revision:
                raise ObservationConflict
            if action == "delete":
                session.delete(record)
                status = 204
            else:
                _check_period(session, account_id, payload.get("period_id"))
                for field, value in payload.items():
                    if field != "expected_revision":
                        setattr(record, field, value)
                record.revision += 1
                status = 200
        session.flush()
        body = None if status == 204 else observation_body(record)
        _store_receipt(
            session, account_id, operation, key, fingerprint, status, record, settings
        )
        session.commit()
        return status, body
    except IntegrityError:
        session.rollback()
        raise ObservationConflict from None
    except Exception:
        session.rollback()
        raise


def get_observation(
    session: Session, kind: ObservationKind, account_id: UUID, resource_id: UUID
) -> dict[str, Any]:
    return observation_body(_owned_record(session, kind, account_id, resource_id))


def _cursor_keys(settings: Settings) -> dict[str, bytes]:
    keys = settings.cursor_keys
    if not keys or settings.cycle_history_active_key_id not in keys:
        raise SettingsConfigurationError("invalid server configuration")
    return keys


def _encode_cursor(
    settings: Settings,
    kind: ObservationKind,
    account_id: UUID,
    from_date: date | None,
    through_date: date | None,
    limit: int,
    last: Observation,
) -> str:
    keys = _cursor_keys(settings)
    key_id = settings.cycle_history_active_key_id
    payload = {
        "v": 1,
        "q": int(time.time()),
        "k": kind,
        "a": str(account_id),
        "f": from_date.isoformat() if from_date else None,
        "t": through_date.isoformat() if through_date else None,
        "n": limit,
        "d": last.date.isoformat(),
        "i": str(last.id),
        "w": last.window_start.isoformat()
        if kind == "bleeding" and last.window_start
        else None,
    }
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(keys[key_id]).encrypt(
        nonce,
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(),
        _AAD + key_id.encode(),
    )
    return (
        key_id
        + "."
        + base64.urlsafe_b64encode(nonce + ciphertext).rstrip(b"=").decode()
    )


def _decode_cursor(
    token: str,
    settings: Settings,
    kind: ObservationKind,
    account_id: UUID,
    from_date: date | None,
    through_date: date | None,
    limit: int,
) -> tuple[date, datetime | None, UUID]:
    keys = _cursor_keys(settings)
    try:
        if len(token) > 512 or "." not in token:
            raise InvalidObservationCursor
        key_id, encoded = token.split(".", 1)
        if key_id not in keys or not encoded:
            raise InvalidObservationCursor
        raw = base64.b64decode(
            encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
        )
        if (
            base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != encoded
            or len(raw) < 29
        ):
            raise InvalidObservationCursor
        payload = json.loads(
            AESGCM(keys[key_id]).decrypt(raw[:12], raw[12:], _AAD + key_id.encode())
        )
        if not isinstance(payload, dict) or set(payload) != {
            "v",
            "q",
            "k",
            "a",
            "f",
            "t",
            "n",
            "d",
            "i",
            "w",
        }:
            raise InvalidObservationCursor
        issued = payload["q"]
        if not (
            type(payload["v"]) is int
            and payload["v"] == 1
            and type(issued) is int
            and issued
            <= int(time.time())
            < issued + settings.cycle_history_cursor_ttl_seconds
            and payload["k"] == kind
            and isinstance(payload["a"], str)
            and hmac.compare_digest(payload["a"], str(account_id))
            and payload["f"] == (from_date.isoformat() if from_date else None)
            and payload["t"] == (through_date.isoformat() if through_date else None)
            and type(payload["n"]) is int
            and payload["n"] == limit
        ):
            raise InvalidObservationCursor
        day = date.fromisoformat(payload["d"])
        resource_id = UUID(payload["i"])
        instant = (
            datetime.fromisoformat(payload["w"]) if payload["w"] is not None else None
        )
        if (
            day.isoformat() != payload["d"]
            or str(resource_id) != payload["i"]
            or (instant is not None and instant.utcoffset() is None)
        ):
            raise InvalidObservationCursor
        if kind == "symptoms" and instant is not None:
            raise InvalidObservationCursor
        return day, instant, resource_id
    except (
        InvalidObservationCursor,
        InvalidTag,
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        binascii.Error,
    ):
        raise InvalidObservationCursor("invalid_cursor") from None


def list_observations(
    session: Session,
    kind: ObservationKind,
    account_id: UUID,
    from_date: date | None,
    through_date: date | None,
    limit: int,
    cursor: str | None,
    settings: Settings,
) -> dict[str, Any]:
    model = model_for(kind)
    query = select(model).where(model.account_id == account_id)
    if from_date is not None:
        query = query.where(model.date >= from_date)
    if through_date is not None:
        query = query.where(model.date <= through_date)
    if cursor:
        last_day, last_instant, last_id = _decode_cursor(
            cursor, settings, kind, account_id, from_date, through_date, limit
        )
        if kind == "symptoms":
            query = query.where(
                or_(
                    model.date < last_day,
                    and_(model.date == last_day, model.id < last_id),
                )
            )
        elif last_instant is None:
            query = query.where(
                or_(
                    model.date < last_day,
                    and_(
                        model.date == last_day,
                        model.window_start.is_(None),
                        model.id < last_id,
                    ),
                )
            )
        else:
            query = query.where(
                or_(
                    model.date < last_day,
                    and_(
                        model.date == last_day,
                        or_(
                            model.window_start < last_instant,
                            model.window_start.is_(None),
                            and_(
                                model.window_start == last_instant, model.id < last_id
                            ),
                        ),
                    ),
                )
            )
    if kind == "symptoms":
        query = query.order_by(model.date.desc(), model.id.desc())
    else:
        query = query.order_by(
            model.date.desc(), model.window_start.desc().nulls_last(), model.id.desc()
        )
    rows = session.scalars(query.limit(limit + 1)).all()
    items = rows[:limit]
    return {
        "items": [observation_body(record) for record in items],
        "next_cursor": _encode_cursor(
            settings, kind, account_id, from_date, through_date, limit, items[-1]
        )
        if len(rows) > limit
        else None,
    }
