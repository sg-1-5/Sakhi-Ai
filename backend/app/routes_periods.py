"""Contract-defined authenticated period tracking routes."""

import re
from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    AuthenticatedAccount,
    get_authenticated_account,
    require_csrf_and_origin,
)
from app.config import Settings, get_settings
from app.database import get_db
from app.periods import (
    PeriodConflict,
    PeriodLockUnavailable,
    correct_period,
    delete_period,
    end_period,
    lock_period_operation,
    owned_period_for_update,
    period_fingerprint,
    period_operation,
    period_response_body,
    replay_period_operation,
    start_period,
    store_period_replay,
)

router = APIRouter(prefix="/api/v1/periods", tags=["periods"])
IdempotencyKey = Annotated[
    str, Header(..., alias="Idempotency-Key", min_length=16, max_length=128)
]


class PeriodStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("date", mode="before")
    @classmethod
    def strict_date(cls, value: object) -> object:
        return strict_calendar_date(value)


class PeriodEndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date

    @field_validator("date", mode="before")
    @classmethod
    def strict_date(cls, value: object) -> object:
        return strict_calendar_date(value)


class PeriodCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date | None
    timezone: str = Field(min_length=1, max_length=64)
    expected_revision: StrictInt = Field(ge=1)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def strict_date(cls, value: object) -> object:
        if value is None:
            return value
        return strict_calendar_date(value)

    @model_validator(mode="after")
    def validate_dates(self) -> "PeriodCorrectionRequest":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("end date precedes start date")
        return self


def strict_calendar_date(value: object) -> object:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError("expected calendar date")
    return value


def _timezone(value: str) -> ZoneInfo:
    try:
        return ZoneInfo(value)
    except ZoneInfoNotFoundError as error:
        raise ValueError("invalid_timezone") from error


def _validate_observation(value: date, timezone: str) -> None:
    try:
        today = datetime.now(_timezone(timezone)).date()
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_timezone") from None
    if value > today:
        raise HTTPException(status_code=422, detail="future_observation")


class PeriodResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    start_date: date
    end_date: date | None
    timezone: str
    source: str
    revision: int = Field(ge=1)


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def conflict(code: str) -> HTTPException:
    return HTTPException(status_code=409, detail=code)


def lock_or_unavailable(
    db: Session, account_id: UUID, operation: str, key: str, settings: Settings
) -> None:
    try:
        lock_period_operation(
            db, account_id, operation, key, settings.consent_lock_timeout_seconds
        )
    except PeriodLockUnavailable:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="period_unavailable",
            headers={"Retry-After": "1"},
        ) from None


def replay_or_conflict(
    db: Session, account_id: UUID, operation: str, key: str, fingerprint: str
):
    try:
        return replay_period_operation(db, account_id, operation, key, fingerprint)
    except PeriodConflict as error:
        raise conflict(str(error)) from None


def replay_response(response: Response, record) -> PeriodResponse | Response:
    no_store(response)
    if record.response_status == 204:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return PeriodResponse.model_validate(record.response_body)


def integrity_replay_or_conflict(
    db: Session, account_id: UUID, operation: str, key: str, fingerprint: str
):
    db.rollback()
    record = replay_or_conflict(db, account_id, operation, key, fingerprint)
    if record is not None:
        return record
    raise conflict("period_conflict")


@router.post("", response_model=PeriodResponse, status_code=201)
def create_period(
    change: PeriodStartRequest,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> PeriodResponse:
    require_csrf_and_origin(request, context, settings)
    account_id = context.account.id
    _validate_observation(change.date, change.timezone)
    operation = period_operation("start")
    fingerprint = period_fingerprint(
        operation, change.model_dump(mode="json"), settings
    )
    lock_or_unavailable(db, account_id, operation, idempotency_key, settings)
    record = replay_or_conflict(db, account_id, operation, idempotency_key, fingerprint)
    if record is not None:
        return replay_response(response, record)  # type: ignore[return-value]
    try:
        period = start_period(db, account_id, change.date, change.timezone)
        body = period_response_body(period)
        store_period_replay(
            db, account_id, operation, idempotency_key, fingerprint, 201, body
        )
        db.commit()
    except IntegrityError:
        record = integrity_replay_or_conflict(
            db, account_id, operation, idempotency_key, fingerprint
        )
        return replay_response(response, record)  # type: ignore[return-value]
    no_store(response)
    return PeriodResponse.model_validate(body)


@router.put("/{period_id}/end", response_model=PeriodResponse)
def complete_period(
    period_id: UUID,
    change: PeriodEndRequest,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> PeriodResponse:
    require_csrf_and_origin(request, context, settings)
    account_id = context.account.id
    operation = period_operation("end", period_id)
    fingerprint = period_fingerprint(
        operation, change.model_dump(mode="json"), settings
    )
    lock_or_unavailable(db, account_id, operation, idempotency_key, settings)
    record = replay_or_conflict(db, account_id, operation, idempotency_key, fingerprint)
    if record is not None:
        return replay_response(response, record)  # type: ignore[return-value]
    try:
        period = owned_period_for_update(db, account_id, period_id)
        _validate_observation(change.date, period.timezone)
        period = end_period(period, change.date)
        db.flush()
        body = period_response_body(period)
        store_period_replay(
            db, account_id, operation, idempotency_key, fingerprint, 200, body
        )
        db.commit()
    except LookupError:
        db.rollback()
        raise HTTPException(status_code=404, detail="period_not_found") from None
    except PeriodConflict as error:
        db.rollback()
        raise conflict(str(error)) from None
    except IntegrityError:
        record = integrity_replay_or_conflict(
            db, account_id, operation, idempotency_key, fingerprint
        )
        return replay_response(response, record)  # type: ignore[return-value]
    no_store(response)
    return PeriodResponse.model_validate(body)


@router.put("/{period_id}", response_model=PeriodResponse)
def update_period(
    period_id: UUID,
    change: PeriodCorrectionRequest,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> PeriodResponse:
    require_csrf_and_origin(request, context, settings)
    account_id = context.account.id
    _validate_observation(change.start_date, change.timezone)
    if change.end_date is not None:
        _validate_observation(change.end_date, change.timezone)
    operation = period_operation("correct", period_id)
    fingerprint = period_fingerprint(
        operation, change.model_dump(mode="json"), settings
    )
    lock_or_unavailable(db, account_id, operation, idempotency_key, settings)
    record = replay_or_conflict(db, account_id, operation, idempotency_key, fingerprint)
    if record is not None:
        return replay_response(response, record)  # type: ignore[return-value]
    try:
        period = correct_period(
            owned_period_for_update(db, account_id, period_id),
            change.start_date,
            change.end_date,
            change.timezone,
            change.expected_revision,
        )
        db.flush()
        body = period_response_body(period)
        store_period_replay(
            db, account_id, operation, idempotency_key, fingerprint, 200, body
        )
        db.commit()
    except LookupError:
        db.rollback()
        raise HTTPException(status_code=404, detail="period_not_found") from None
    except PeriodConflict as error:
        db.rollback()
        raise conflict(str(error)) from None
    except IntegrityError:
        record = integrity_replay_or_conflict(
            db, account_id, operation, idempotency_key, fingerprint
        )
        return replay_response(response, record)  # type: ignore[return-value]
    no_store(response)
    return PeriodResponse.model_validate(body)


@router.delete("/{period_id}", status_code=204, response_class=Response)
def remove_period(
    period_id: UUID,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str, Header(..., alias="If-Match", pattern=r'^"[1-9][0-9]*"$')],
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> Response:
    require_csrf_and_origin(request, context, settings)
    account_id = context.account.id
    expected_revision = int(if_match[1:-1])
    operation = period_operation("delete", period_id)
    fingerprint = period_fingerprint(
        operation, {"expected_revision": expected_revision}, settings
    )
    lock_or_unavailable(db, account_id, operation, idempotency_key, settings)
    record = replay_or_conflict(db, account_id, operation, idempotency_key, fingerprint)
    if record is not None:
        return replay_response(response, record)  # type: ignore[return-value]
    try:
        delete_period(
            db,
            owned_period_for_update(db, account_id, period_id),
            expected_revision,
        )
        store_period_replay(
            db, account_id, operation, idempotency_key, fingerprint, 204, {}
        )
        db.commit()
    except LookupError:
        db.rollback()
        raise HTTPException(status_code=404, detail="period_not_found") from None
    except PeriodConflict as error:
        db.rollback()
        raise conflict(str(error)) from None
    except IntegrityError:
        record = integrity_replay_or_conflict(
            db, account_id, operation, idempotency_key, fingerprint
        )
        return replay_response(response, record)  # type: ignore[return-value]
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
