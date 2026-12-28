import hmac
from datetime import UTC, datetime

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    DUMMY_PASSWORD_HASH,
    SESSION_COOKIE,
    AuthenticatedAccount,
    csrf_for_session,
    enforce_auth_rate_limit,
    get_authenticated_account,
    hash_password,
    issue_session,
    normalize_email,
    registration_fingerprint,
    reject_untrusted_origin,
    require_csrf_and_origin,
    session_expired,
    token_hash,
    verify_password,
)
from app.config import Settings, get_settings
from app.database import get_db
from app.models import Account, IdempotencyRecord, Profile
from app.models import Session as DbSession

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    password: str = Field(min_length=15, max_length=128)

    @field_validator("email")
    @classmethod
    def validated_email(cls, value: str) -> str:
        try:
            return normalize_email(value)
        except ValueError as error:
            raise ValueError("invalid email") from error


class AccountResponse(BaseModel):
    id: str
    email: str


class SessionResponse(BaseModel):
    user: AccountResponse
    expires_at: datetime
    csrf_token: str


def account_response(account: Account) -> AccountResponse:
    return AccountResponse(id=str(account.id), email=account.email)


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def registration_replay(
    db: Session, email: str, idempotency_key: str, fingerprint: str
) -> AccountResponse | None:
    """Return the durable result of an identical registration request, if one exists."""
    record = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.operation == "auth.register",
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
    )
    if record is not None:
        if not hmac.compare_digest(record.request_fingerprint, fingerprint):
            raise HTTPException(status_code=409, detail="idempotency_conflict")
        return AccountResponse.model_validate(record.response_body)
    if db.scalar(select(Account.id).where(Account.email == email)) is not None:
        raise HTTPException(status_code=409, detail="email_unavailable")
    return None


@router.post("/register", response_model=AccountResponse, status_code=201)
def register(
    credentials: Credentials,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128),
) -> AccountResponse:
    reject_untrusted_origin(request, settings)
    enforce_auth_rate_limit(request, "register", settings)
    fingerprint = registration_fingerprint(credentials.email, credentials.password, settings)
    replay = registration_replay(db, credentials.email, idempotency_key, fingerprint)
    if replay is not None:
        no_store(response)
        return replay
    # Release the read transaction and its connection before memory-hard password work.
    db.rollback()
    password_hash = anyio.from_thread.run(hash_password, credentials.password, settings)
    account = Account(email=credentials.email, password_hash=password_hash)
    account.profile = Profile(display_name="Member", timezone="UTC", locale="en")
    try:
        db.add(account)
        db.flush()
        body = account_response(account).model_dump()
        db.add(
            IdempotencyRecord(
                account_id=account.id,
                operation="auth.register",
                idempotency_key=idempotency_key,
                request_fingerprint=fingerprint,
                response_status=201,
                response_body=body,
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        replay = registration_replay(db, credentials.email, idempotency_key, fingerprint)
        if replay is not None:
            no_store(response)
            return replay
        raise HTTPException(status_code=409, detail="email_unavailable") from None
    no_store(response)
    return account_response(account)


@router.post("/login", response_model=SessionResponse)
def login(
    credentials: Credentials,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> SessionResponse:
    if settings.sakhi_demo_mode and credentials.email != "demo@example.test":
        raise HTTPException(status_code=401, detail="authentication_failed")
    reject_untrusted_origin(request, settings)
    enforce_auth_rate_limit(request, "login", settings)
    account_data = db.execute(
        select(Account.id, Account.password_hash, Account.is_active).where(Account.email == credentials.email)
    ).one_or_none()
    # Do not hold a synchronous SQLAlchemy checkout while waiting on Argon2.
    db.rollback()
    # Run a real Argon2 verification even for an unknown email to narrow timing differences.
    password_hash = account_data.password_hash if account_data else DUMMY_PASSWORD_HASH
    verified, needs_rehash = anyio.from_thread.run(verify_password, password_hash, credentials.password, settings)
    if not account_data or not verified or not account_data.is_active:
        raise HTTPException(status_code=401, detail="authentication_failed")
    account = db.get(Account, account_data.id)
    if account is None or not account.is_active or account.password_hash != password_hash:
        raise HTTPException(status_code=401, detail="authentication_failed")
    if needs_rehash:
        db.rollback()
        account = db.get(Account, account_data.id)
        if account is None or not account.is_active or account.password_hash != password_hash:
            raise HTTPException(status_code=401, detail="authentication_failed")
        account.password_hash = anyio.from_thread.run(hash_password, credentials.password, settings)
    session, csrf_token = issue_session(response, account, db, settings)
    db.commit()
    no_store(response)
    return SessionResponse(user=account_response(account), expires_at=session.expires_at, csrf_token=csrf_token)


@router.get("/session", response_model=SessionResponse)
def current_session(
    response: Response,
    context: AuthenticatedAccount = Depends(get_authenticated_account),  # noqa: B008
) -> SessionResponse:
    no_store(response)
    return SessionResponse(
        user=account_response(context.account), expires_at=context.session.expires_at, csrf_token=context.csrf_token
    )


@router.delete("/session", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> Response:
    # Logout is intentionally idempotent even if the session was already absent or expired.
    reject_untrusted_origin(request, settings)
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        session = db.scalar(select(DbSession).where(DbSession.token_hash == token_hash(raw_token)))
        if session and session.revoked_at is None and not session_expired(session):
            account = db.get(Account, session.account_id)
            if account is not None:
                context = AuthenticatedAccount(
                    account=account,
                    session=session,
                    csrf_token=csrf_for_session(raw_token, settings),
                )
                require_csrf_and_origin(request, context, settings)
            session.revoked_at = datetime.now(UTC)
            db.commit()
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    no_store(response)
    response.status_code = 204
    return response
