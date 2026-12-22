"""Draft authenticated period-history route for the pending Sprint 2D contract."""

import re
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.auth import AuthenticatedAccount, get_authenticated_account
from app.config import Settings, get_settings
from app.cycle_history import (
    InvalidHistoryCursor,
    decode_history_cursor,
    encode_history_cursor,
)
from app.database import get_db
from app.models import Period
from app.periods import period_response_body
from app.routes_periods import PeriodResponse

router = APIRouter(tags=["cycles"])


class CycleHistoryResponse(BaseModel):
    items: list[PeriodResponse]
    next_cursor: str | None


def _calendar_date(value: str | None) -> date | None:
    if value is None:
        return None
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise HTTPException(status_code=422, detail="invalid_request")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_request") from None


@router.get("/api/v1/cycles", response_model=CycleHistoryResponse)
def cycle_history(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    from_date: Annotated[str | None, Query(max_length=10)] = None,
    through_date: Annotated[str | None, Query(max_length=10)] = None,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> CycleHistoryResponse:
    """Read one owner-scoped page; a page is not a frozen snapshot."""
    lower = _calendar_date(from_date)
    upper = _calendar_date(through_date)
    if lower is not None and upper is not None and lower > upper:
        raise HTTPException(status_code=422, detail="invalid_request")

    account_id = context.account.id
    position = None
    if cursor is not None:
        try:
            position = decode_history_cursor(
                cursor, settings, account_id, lower, upper, limit
            )
        except InvalidHistoryCursor:
            raise HTTPException(status_code=422, detail="invalid_cursor") from None

    query = select(Period).where(Period.account_id == account_id)
    if lower is not None:
        query = query.where(Period.start_date >= lower)
    if upper is not None:
        query = query.where(Period.start_date <= upper)
    if position is not None:
        last_date, last_id = position
        query = query.where(
            or_(
                Period.start_date < last_date,
                and_(Period.start_date == last_date, Period.id < last_id),
            )
        )
    try:
        rows = db.scalars(
            query.order_by(Period.start_date.desc(), Period.id.desc()).limit(limit + 1)
        ).all()
    except (DBAPIError, PoolTimeoutError):
        try:
            db.rollback()
        except SQLAlchemyError:
            db.invalidate()
        raise HTTPException(
            status_code=503,
            detail="service_unavailable",
            headers={"Retry-After": "1"},
        ) from None
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = encode_history_cursor(
            settings, account_id, lower, upper, limit, last.start_date, last.id
        )
    response.headers["Cache-Control"] = "no-store"
    return CycleHistoryResponse(
        items=[
            PeriodResponse.model_validate(period_response_body(period))
            for period in page
        ],
        next_cursor=next_cursor,
    )
