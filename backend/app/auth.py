"""Opaque browser-session authentication; no account identity comes from request bodies."""

import hashlib
import hmac
import math
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.models import Account
from app.models import Session as DbSession

PASSWORD_HASHER = PasswordHasher()  # Argon2id defaults: memory-hard, salted, versioned hashes.
# A fixed non-secret value used only to make unknown-account login attempts perform a verification.
# It is generated during process initialization rather than on an ASGI request path.
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("sakhi-auth-timing-placeholder")
SESSION_COOKIE = "sakhi_session"
CSRF_HEADER = "X-CSRF-Token"
_password_limiters: dict[int, anyio.CapacityLimiter] = {}
_auth_rate_limit_lock = threading.Lock()
_auth_rate_limit_events: dict[tuple[str, str], deque[float]] = {}


@dataclass(frozen=True)
class AuthenticatedAccount:
    account: Account
    session: DbSession
    csrf_token: str


def normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if not normalized or len(normalized) > 254 or "@" not in normalized:
        raise ValueError("invalid email")
    return normalized


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_for_session(token: str, settings: Settings) -> str:
    """Derive a CSRF value bound to one session, with a dedicated protocol label."""
    message = b"sakhi-auth-csrf-v1\x00" + token.encode("utf-8")
    return hmac.new(settings.auth_secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def registration_fingerprint(email: str, password: str, settings: Settings) -> str:
    """Keyed comparison value for replay detection; it cannot recover the request payload."""
    message = b"sakhi-auth-register-v1\x00" + email.encode("utf-8") + b"\x00" + password.encode("utf-8")
    return hmac.new(settings.auth_secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def password_work_limiter(settings: Settings) -> anyio.CapacityLimiter:
    """Return the process-local capacity limiter for memory-hard password operations."""
    limit = int(settings.auth_password_max_concurrency)
    limiter = _password_limiters.get(limit)
    if limiter is None:
        limiter = anyio.CapacityLimiter(limit)
        _password_limiters[limit] = limiter
    return limiter


async def run_password_work(function, *args, settings: Settings):
    """Keep a permit owned by the active password operation until its worker completes."""
    limiter = password_work_limiter(settings)
    borrower = object()
    await limiter.acquire_on_behalf_of(borrower)
    try:
        # Do not abandon the worker on cancellation: it may still consume Argon2 memory.
        return await anyio.to_thread.run_sync(function, *args, abandon_on_cancel=False)
    finally:
        limiter.release_on_behalf_of(borrower)


async def hash_password(password: str, settings: Settings) -> str:
    return await run_password_work(PASSWORD_HASHER.hash, password, settings=settings)


async def verify_password(password_hash: str, password: str, settings: Settings) -> tuple[bool, bool]:
    def verify() -> tuple[bool, bool]:
        try:
            valid = PASSWORD_HASHER.verify(password_hash, password)
            return valid, valid and PASSWORD_HASHER.check_needs_rehash(password_hash)
        except (InvalidHashError, VerificationError, VerifyMismatchError):
            return False, False

    return await run_password_work(verify, settings=settings)


def reset_auth_rate_limits() -> None:
    """Test-only reset for the process-local public authentication limiter."""
    with _auth_rate_limit_lock:
        _auth_rate_limit_events.clear()


def enforce_auth_rate_limit(request: Request, operation: str, settings: Settings) -> None:
    """Apply a bounded per-client, per-operation limit before expensive password work."""
    client = request.client.host if request.client else "unknown"
    key = (operation, client)
    now = time.monotonic()
    window = int(settings.auth_rate_limit_window_seconds)
    with _auth_rate_limit_lock:
        events = _auth_rate_limit_events.setdefault(key, deque())
        while events and events[0] <= now - window:
            events.popleft()
        if len(events) >= int(settings.auth_rate_limit_requests):
            retry_after = max(1, math.ceil(events[0] + window - now))
            raise HTTPException(
                status_code=429,
                detail="rate_limited",
                headers={"Retry-After": str(retry_after)},
            )
        events.append(now)


def reject_untrusted_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if origin not in settings.allowed_origins:
        raise HTTPException(status_code=403, detail="origin_denied")


def session_expired(session: DbSession) -> bool:
    return session.expires_at <= datetime.now(UTC)


def get_authenticated_account(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> AuthenticatedAccount:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="authentication_failed")
    row = db.execute(
        select(DbSession, Account)
        .join(Account, DbSession.account_id == Account.id)
        .where(DbSession.token_hash == token_hash(raw_token))
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail="authentication_failed")
    session, account = row
    if session.revoked_at is not None or session_expired(session) or not account.is_active or (settings.sakhi_demo_mode and account.email != "demo@example.test"):
        raise HTTPException(status_code=401, detail="authentication_failed")
    csrf_token = csrf_for_session(raw_token, settings)
    if not hmac.compare_digest(token_hash(csrf_token), session.csrf_token_hash):
        raise HTTPException(status_code=401, detail="authentication_failed")
    return AuthenticatedAccount(account=account, session=session, csrf_token=csrf_token)


def require_csrf_and_origin(request: Request, context: AuthenticatedAccount, settings: Settings) -> None:
    reject_untrusted_origin(request, settings)
    supplied = request.headers.get(CSRF_HEADER)
    if not supplied or not hmac.compare_digest(supplied, context.csrf_token):
        raise HTTPException(status_code=403, detail="csrf_denied")


def issue_session(response: Response, account: Account, db: Session, settings: Settings) -> tuple[DbSession, str]:
    raw_token = secrets.token_urlsafe(32)
    csrf_token = csrf_for_session(raw_token, settings)
    session = DbSession(
        account_id=account.id,
        token_hash=token_hash(raw_token),
        csrf_token_hash=token_hash(csrf_token),
        expires_at=datetime.now(UTC) + timedelta(hours=settings.auth_session_hours),
    )
    db.add(session)
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
        max_age=settings.auth_session_hours * 3600,
    )
    return session, csrf_token
