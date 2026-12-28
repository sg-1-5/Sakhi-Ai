"""Authenticated, append-only consent endpoints."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    AuthenticatedAccount,
    get_authenticated_account,
    require_csrf_and_origin,
)
from app.config import Settings, get_settings
from app.consents import (
    APPROVED_CONSENT_SCOPES,
    SYNTHETIC_AI_CONSENT_SCOPES,
    ConsentLockUnavailable,
    append_consent_event,
    consent_fingerprint,
    consent_response_body,
    is_current_consent_policy,
    latest_consent_events,
    replay_consent_change,
    store_consent_replay,
)
from app.database import get_db

router = APIRouter(prefix="/api/v1/consents", tags=["consents"])
ConsentScope = Literal[
    "semantic_memory",
    "reminders",
    "history_retention",
    "ai_chat",
    "conversation_retention",
    "cycle_history_ai",
    "observation_ai",
]


class ConsentChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: ConsentScope
    granted: StrictBool
    policy_version: str = Field(min_length=1, max_length=40)


class ConsentResponse(BaseModel):
    scope: ConsentScope
    granted: bool
    policy_version: str
    updated_at: datetime
    revision: int = Field(ge=1)


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("", response_model=list[ConsentResponse])
def list_consents(
    response: Response,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ConsentResponse]:
    no_store(response)
    events = latest_consent_events(db, context.account.id)
    return [
        ConsentResponse.model_validate(consent_response_body(events[scope]))
        for scope in APPROVED_CONSENT_SCOPES
        if scope in events
    ]


@router.put("", response_model=ConsentResponse)
def set_consent(
    change: ConsentChange,
    request: Request,
    response: Response,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=16, max_length=128
    ),
) -> ConsentResponse:
    require_csrf_and_origin(request, context, settings)
    if (
        change.scope in SYNTHETIC_AI_CONSENT_SCOPES
        and change.granted
        and (
            not settings.synthetic_ai_enabled
            or not context.account.email.endswith("@example.test")
        )
    ):
        raise HTTPException(status_code=403, detail="synthetic_ai_unavailable")
    if not is_current_consent_policy(change.scope, change.policy_version):
        raise HTTPException(status_code=422, detail="unsupported_policy_version")
    fingerprint = consent_fingerprint(
        change.scope, change.granted, change.policy_version, settings
    )
    try:
        replay = replay_consent_change(
            db, context.account.id, idempotency_key, fingerprint
        )
        if replay is not None:
            no_store(response)
            return ConsentResponse.model_validate(replay)
        event = append_consent_event(
            db,
            context.account.id,
            change.scope,
            change.granted,
            change.policy_version,
            settings.consent_lock_timeout_seconds,
        )
        body = consent_response_body(event)
        store_consent_replay(db, context.account.id, idempotency_key, fingerprint, body)
        db.commit()
    except ValueError as error:
        db.rollback()
        if str(error) == "idempotency_conflict":
            raise HTTPException(
                status_code=409, detail="idempotency_conflict"
            ) from None
        raise
    except IntegrityError:
        db.rollback()
        try:
            replay = replay_consent_change(
                db, context.account.id, idempotency_key, fingerprint
            )
        except ValueError as error:
            if str(error) == "idempotency_conflict":
                raise HTTPException(
                    status_code=409, detail="idempotency_conflict"
                ) from None
            raise
        if replay is not None:
            no_store(response)
            return ConsentResponse.model_validate(replay)
        raise HTTPException(status_code=409, detail="consent_conflict") from None
    except ConsentLockUnavailable:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="consent_unavailable",
            headers={"Retry-After": "1"},
        ) from None
    no_store(response)
    return ConsentResponse.model_validate(body)
