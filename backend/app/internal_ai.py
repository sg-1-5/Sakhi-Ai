"""Private synthetic service handlers, disabled without verified mTLS metadata.

This ASGI application is deliberately separate from the public backend app.
Its server must set the trusted ``sakhi.mtls_verified`` scope entry only after
successful client-certificate verification. Ordinary HTTP requests cannot set
ASGI scope entries. No such server is configured by default.
"""

import hmac
import json
import os
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.ai_authorization import AuthorizationDenied, recheck_lease
from app.ai_context import assemble_context
from app.config import Settings, get_settings
from app.consents import ConsentLockUnavailable
from app.database import get_db

app = FastAPI(
    title="Sakhi synthetic private integration",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        headers={"Cache-Control": "no-store"},
        content={
            "error": {"code": code, "message": "Request cannot be completed."},
            "request_id": str(uuid4()),
        },
    )


@app.exception_handler(HTTPException)
async def denied(_: Request, exc: HTTPException) -> JSONResponse:
    return _error(exc.status_code, "forbidden")


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, __: RequestValidationError) -> JSONResponse:
    return _error(422, "invalid_input")


@app.exception_handler(DBAPIError)
@app.exception_handler(PoolTimeoutError)
@app.exception_handler(ConsentLockUnavailable)
async def unavailable(_: Request, __: Exception) -> JSONResponse:
    response = _error(503, "unavailable")
    response.headers["Retry-After"] = "1"
    return response


class LeaseLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    delegation_jti: UUID
    subject: UUID
    conversation_id: UUID


class ContextLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    conversation_id: UUID
    lease_id: UUID


class ConsentRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    scope: str
    revision: int
    policy_version: str


class RecheckRequest(LeaseLookup):
    lease_id: UUID
    purpose: Literal["ai_chat"]
    consent: list[ConsentRevision]


class CitationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)
    source_version: str = Field(min_length=1, max_length=64)
    locator: str = Field(min_length=1, max_length=256)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    conversation_id: UUID
    citations: list[CitationCandidate] = Field(max_length=5)


def require_service(request: Request, scope: str, settings: Settings) -> None:
    """Require synthetic mode, independently scoped token and trusted mTLS."""
    if (
        not settings.synthetic_ai_enabled
        or request.scope.get("sakhi.mtls_verified") is not True
    ):
        raise HTTPException(status_code=403, detail="service_denied")
    try:
        tokens = json.loads(os.environ.get("SAKHI_PLATFORM_SERVICE_TOKENS_JSON", "{}"))
        if (
            not isinstance(tokens, dict)
            or not tokens
            or any(
                not isinstance(k, str) or not isinstance(v, str) or len(v) < 32
                for k, v in tokens.items()
            )
            or len(set(tokens.values())) != len(tokens)
        ):
            raise ValueError
        expected = tokens[scope]
        supplied = request.headers.get("authorization", "")
        if not hmac.compare_digest(supplied, "Bearer " + expected):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=403, detail="service_denied") from None


@app.middleware("http")
async def private_no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


def _lease(
    db: Session,
    *,
    request_id: UUID,
    conversation_id: UUID,
    lease_id: UUID | None = None,
):
    row = db.execute(
        text("""
            SELECT id, account_id, conversation_id, request_id, delegation_jti,
                   consent_vector, expires_at
            FROM ai_authorization_leases
            WHERE request_id = :request_id AND conversation_id = :conversation_id
              AND (CAST(:lease_id AS uuid) IS NULL OR id = CAST(:lease_id AS uuid))
        """),
        {
            "request_id": request_id,
            "conversation_id": conversation_id,
            "lease_id": lease_id,
        },
    ).one_or_none()
    if row is None:
        raise AuthorizationDenied
    return row


def _recheck(db: Session, settings: Settings, row) -> None:
    try:
        vector = tuple(
            (c["scope"], c["revision"], c["policy_version"]) for c in row.consent_vector
        )
    except (TypeError, KeyError):
        raise AuthorizationDenied from None
    recheck_lease(
        db,
        settings,
        lease_id=row.id,
        request_id=row.request_id,
        delegation_jti=row.delegation_jti,
        account_id=row.account_id,
        conversation_id=row.conversation_id,
        expected_consent=vector,
    )


@app.post("/internal/v1/platform/authorization/leases/resolve")
def resolve_lease(
    payload: LeaseLookup,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    require_service(request, "authorization:lease", settings)
    try:
        row = _lease(
            db, request_id=payload.request_id, conversation_id=payload.conversation_id
        )
        if (
            row.account_id != payload.subject
            or row.delegation_jti != payload.delegation_jti
        ):
            raise AuthorizationDenied
        _recheck(db, settings, row)
        return {
            "lease_id": row.id,
            "request_id": row.request_id,
            "delegation_jti": row.delegation_jti,
            "subject": row.account_id,
            "conversation_id": row.conversation_id,
            "expires_at": row.expires_at,
        }
    except AuthorizationDenied:
        raise HTTPException(status_code=403, detail="authorization_denied") from None
    finally:
        db.rollback()


@app.get("/internal/v1/platform/conversations/{conversation_id}")
def read_conversation(
    conversation_id: UUID,
    request: Request,
    request_id: Annotated[UUID, Header(alias="X-Request-ID")],
    lease_id: Annotated[UUID, Header(alias="X-Authorization-Lease-ID")],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    require_service(request, "chat:read", settings)
    try:
        lease = _lease(
            db,
            request_id=request_id,
            conversation_id=conversation_id,
            lease_id=lease_id,
        )
        _recheck(db, settings, lease)
        conversation = db.execute(
            text(
                "SELECT id, created_at, expires_at, revision FROM ai_conversations WHERE id = :id AND account_id = :owner AND deleted_at IS NULL AND expires_at > clock_timestamp()"
            ),
            {"id": conversation_id, "owner": lease.account_id},
        ).one_or_none()
        if conversation is None:
            raise AuthorizationDenied
        return {
            "conversation_id": conversation.id,
            "created_at": conversation.created_at,
            "expires_at": conversation.expires_at,
            "revision": conversation.revision,
        }
    except AuthorizationDenied:
        raise HTTPException(status_code=403, detail="authorization_denied") from None
    finally:
        db.rollback()


@app.post("/internal/v1/platform/context")
def read_context(
    payload: ContextLookup,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    require_service(request, "context:read", settings)
    try:
        row = _lease(
            db,
            request_id=payload.request_id,
            conversation_id=payload.conversation_id,
            lease_id=payload.lease_id,
        )
        _recheck(db, settings, row)
        scopes = {entry["scope"] for entry in row.consent_vector}
        context, dependencies = assemble_context(
            db,
            row.account_id,
            include_cycles="cycle_history_ai" in scopes,
            include_observations="observation_ai" in scopes,
            as_of_utc=datetime.now(UTC),
        )
        for kind, record_id, revision in dependencies:
            db.execute(
                text(
                    "INSERT INTO ai_context_dependencies (lease_id, record_kind, record_id, revision) VALUES (:lease, :kind, :id, :revision) ON CONFLICT DO NOTHING"
                ),
                {"lease": row.id, "kind": kind, "id": record_id, "revision": revision},
            )
        _recheck(db, settings, row)
        db.commit()
        row = _lease(
            db,
            request_id=payload.request_id,
            conversation_id=payload.conversation_id,
            lease_id=payload.lease_id,
        )
        _recheck(db, settings, row)
        db.commit()
        return context
    except (AuthorizationDenied, ValueError):
        db.rollback()
        raise HTTPException(status_code=403, detail="authorization_denied") from None


@app.post("/internal/v1/platform/authorization/recheck")
def recheck(
    payload: RecheckRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    require_service(request, "authorization:recheck", settings)
    try:
        row = _lease(
            db,
            request_id=payload.request_id,
            conversation_id=payload.conversation_id,
            lease_id=payload.lease_id,
        )
        supplied = [c.model_dump() for c in payload.consent]
        if (
            row.account_id != payload.subject
            or row.delegation_jti != payload.delegation_jti
            or row.consent_vector != supplied
        ):
            raise AuthorizationDenied
        _recheck(db, settings, row)
        return {
            "authorized": True,
            "cancel_request": False,
            "reason": "current",
            "authorization_lease": {
                "lease_id": row.id,
                "delegation_jti": row.delegation_jti,
                "request_id": row.request_id,
                "subject": row.account_id,
                "conversation_id": row.conversation_id,
                "purpose": payload.purpose,
                "consent": supplied,
                "expires_at": row.expires_at,
            },
        }
    except AuthorizationDenied:
        return {"authorized": False, "cancel_request": True, "reason": "unavailable"}
    finally:
        db.rollback()


@app.post("/internal/v1/platform/citations/validate")
def citations(
    payload: CitationRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Deny all candidates until a governed citation registry is integrated."""
    require_service(request, "sources:validate", settings)
    try:
        row = _lease(
            db, request_id=payload.request_id, conversation_id=payload.conversation_id
        )
        _recheck(db, settings, row)
        return {
            "request_id": payload.request_id,
            "conversation_id": payload.conversation_id,
            "eligible": [],
        }
    except AuthorizationDenied:
        raise HTTPException(status_code=403, detail="authorization_denied") from None
    finally:
        db.rollback()
