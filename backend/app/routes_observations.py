"""Session-owned symptom and bleeding observation APIs."""

import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from app.auth import (
    AuthenticatedAccount,
    get_authenticated_account,
    require_csrf_and_origin,
)
from app.config import Settings, get_settings
from app.database import get_db
from app.observation_service import (
    InvalidObservationCursor,
    ObservationConflict,
    ObservationGone,
    ObservationKind,
    ObservationMissing,
    ObservationUnavailable,
    get_observation,
    list_observations,
    mutate_observation,
)

router = APIRouter(prefix="/api/v1", tags=["observations"])
IdempotencyKey = Annotated[
    str, Header(..., alias="Idempotency-Key", min_length=16, max_length=128)
]


def _strict_date(value: object) -> object:
    if (
        not isinstance(value, str)
        or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None
    ):
        raise ValueError("invalid_date")
    return value


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("invalid_timezone") from None


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    timezone: str = Field(min_length=1, max_length=64)
    period_id: UUID | None = None

    @field_validator("date", mode="before")
    @classmethod
    def strict_date(cls, value: object) -> object:
        return _strict_date(value)

    @model_validator(mode="after")
    def check_local_date(self):
        if self.date > datetime.now(_zone(self.timezone)).date():
            raise ValueError("future_observation")
        return self


class SymptomInput(ObservationInput):
    kind: Literal["cramps", "pain", "mood", "fatigue", "other"]
    severity: StrictInt | None = Field(default=None, ge=0, le=10)

    @model_validator(mode="before")
    @classmethod
    def reject_null_measure(cls, value: object) -> object:
        if (
            isinstance(value, dict)
            and "severity" in value
            and value["severity"] is None
        ):
            raise ValueError("invalid_severity")
        return value


class SymptomCorrection(SymptomInput):
    expected_revision: StrictInt = Field(ge=1)


class BleedingInput(ObservationInput):
    flow: Literal["heavy", "light", "moderate", "spotting", "unknown"] | None = None
    overflow: StrictBool | None = None
    leakage_count: StrictInt | None = Field(default=None, ge=0, le=100)
    product_type: Literal["pad", "tampon", "cup", "disc", "other"] | None = None
    product_change_count: StrictInt | None = Field(default=None, ge=0, le=100)
    window_start: datetime | None = None
    observation_minutes: StrictInt | None = Field(default=None, ge=1, le=1440)
    window_complete: StrictBool | None = None

    @model_validator(mode="before")
    @classmethod
    def strict_optional_fields(cls, value: object) -> object:
        if isinstance(value, dict):
            for field in (
                "flow",
                "overflow",
                "leakage_count",
                "product_type",
                "product_change_count",
                "window_start",
                "observation_minutes",
                "window_complete",
            ):
                if field in value and value[field] is None:
                    raise ValueError("invalid_measure")
        return value

    @field_validator("window_start", mode="before")
    @classmethod
    def strict_window_start(cls, value: object) -> object:
        if value is None:
            return value
        if (
            not isinstance(value, str)
            or re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})",
                value,
            )
            is None
        ):
            raise ValueError("invalid_window_start")
        return value

    @model_validator(mode="after")
    def check_window(self):
        if all(
            getattr(self, field) is None
            for field in ("flow", "overflow", "leakage_count", "product_change_count")
        ):
            raise ValueError("missing_measure")
        window = (self.window_start, self.observation_minutes, self.window_complete)
        if any(value is not None for value in window) and not all(
            value is not None for value in window
        ):
            raise ValueError("incomplete_window_fields")
        if any(
            getattr(self, field) is not None
            for field in ("overflow", "leakage_count", "product_change_count")
        ) and (
            not all(value is not None for value in window)
            or self.window_complete is not True
        ):
            raise ValueError("complete_window_required")
        if self.product_change_count is not None and self.product_type not in {
            "pad",
            "tampon",
            "cup",
            "disc",
        }:
            raise ValueError("named_product_required")
        if self.window_start is not None:
            zone = _zone(self.timezone)
            actual = self.window_start.astimezone(zone)
            if (
                self.window_start.utcoffset() is None
                or actual.replace(tzinfo=None) != self.window_start.replace(tzinfo=None)
                or actual.utcoffset() != self.window_start.utcoffset()
                or actual.date() != self.date
                or self.window_start.astimezone(UTC) > datetime.now(UTC)
            ):
                raise ValueError("invalid_window_start")
        return self


class BleedingCorrection(BleedingInput):
    expected_revision: StrictInt = Field(ge=1)


def _query_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        _strict_date(value)
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_request") from None


def _map_error(error: Exception) -> HTTPException:
    if isinstance(error, ObservationConflict):
        return HTTPException(status_code=409, detail="observation_conflict")
    if isinstance(error, ObservationGone):
        return HTTPException(status_code=410, detail="result_unavailable")
    if isinstance(error, ObservationMissing):
        return HTTPException(status_code=404, detail="observation_not_found")
    if isinstance(error, ObservationUnavailable):
        return HTTPException(
            status_code=503,
            detail="observation_unavailable",
            headers={"Retry-After": "1"},
        )
    if isinstance(error, InvalidObservationCursor):
        return HTTPException(status_code=422, detail="invalid_cursor")
    raise error


def _mutation(
    kind: ObservationKind,
    action: Literal["create", "correct", "delete"],
    request: Request,
    response: Response,
    context: AuthenticatedAccount,
    db: Session,
    settings: Settings,
    key: str,
    payload: dict,
    resource_id: UUID | None = None,
):
    require_csrf_and_origin(request, context, settings)
    try:
        status, body = mutate_observation(
            db, kind, action, context.account.id, key, payload, settings, resource_id
        )
    except (
        ObservationConflict,
        ObservationGone,
        ObservationMissing,
        ObservationUnavailable,
    ) as error:
        raise _map_error(error) from None
    response.headers["Cache-Control"] = "no-store"
    if status == 204:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return body


def _list(
    kind: ObservationKind,
    response: Response,
    context: AuthenticatedAccount,
    db: Session,
    settings: Settings,
    limit: int,
    cursor: str | None,
    from_date: str | None,
    through_date: str | None,
):
    lower, upper = _query_date(from_date), _query_date(through_date)
    if lower is not None and upper is not None and upper < lower:
        raise HTTPException(status_code=422, detail="invalid_request")
    try:
        page = list_observations(
            db, kind, context.account.id, lower, upper, limit, cursor, settings
        )
    except InvalidObservationCursor as error:
        raise _map_error(error) from None
    response.headers["Cache-Control"] = "no-store"
    return page


@router.post("/symptoms", status_code=201)
def log_symptom(
    change: SymptomInput,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "symptoms",
        "create",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        change.model_dump(),
    )


@router.get("/symptoms")
def list_symptoms(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    from_date: str | None = None,
    through_date: str | None = None,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _list(
        "symptoms",
        response,
        context,
        db,
        settings,
        limit,
        cursor,
        from_date,
        through_date,
    )


@router.get("/symptoms/{symptom_id}")
def get_symptom(
    symptom_id: UUID,
    response: Response,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
):
    try:
        result = get_observation(db, "symptoms", context.account.id, symptom_id)
    except ObservationMissing as error:
        raise _map_error(error) from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put("/symptoms/{symptom_id}")
def correct_symptom(
    symptom_id: UUID,
    change: SymptomCorrection,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "symptoms",
        "correct",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        change.model_dump(),
        symptom_id,
    )


@router.delete("/symptoms/{symptom_id}", status_code=204)
def delete_symptom(
    symptom_id: UUID,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str, Header(..., alias="If-Match", pattern=r'^"[1-9][0-9]*"$')],
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "symptoms",
        "delete",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        {"expected_revision": int(if_match[1:-1])},
        symptom_id,
    )


@router.post("/bleeding", status_code=201)
def log_bleeding(
    change: BleedingInput,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "bleeding",
        "create",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        change.model_dump(),
    )


@router.get("/bleeding")
def list_bleeding(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    from_date: str | None = None,
    through_date: str | None = None,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _list(
        "bleeding",
        response,
        context,
        db,
        settings,
        limit,
        cursor,
        from_date,
        through_date,
    )


@router.get("/bleeding/{bleeding_id}")
def get_bleeding(
    bleeding_id: UUID,
    response: Response,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
):
    try:
        result = get_observation(db, "bleeding", context.account.id, bleeding_id)
    except ObservationMissing as error:
        raise _map_error(error) from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put("/bleeding/{bleeding_id}")
def correct_bleeding(
    bleeding_id: UUID,
    change: BleedingCorrection,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "bleeding",
        "correct",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        change.model_dump(),
        bleeding_id,
    )


@router.delete("/bleeding/{bleeding_id}", status_code=204)
def delete_bleeding(
    bleeding_id: UUID,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str, Header(..., alias="If-Match", pattern=r'^"[1-9][0-9]*"$')],
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
):
    return _mutation(
        "bleeding",
        "delete",
        request,
        response,
        context,
        db,
        settings,
        idempotency_key,
        {"expected_revision": int(if_match[1:-1])},
        bleeding_id,
    )
