import os
import uuid
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.access_log import install_history_access_log_redaction
from app.config import SettingsConfigurationError, get_settings
from app.prototype import allowed_prototype_write
from app.readiness import readiness
from app.routes_auth import router as auth_router
from app.routes_consents import router as consents_router
from app.routes_cycle_history import router as cycle_history_router
from app.routes_observations import router as observations_router
from app.routes_periods import router as periods_router

install_history_access_log_redaction()
app = FastAPI(title="Sakhi AI Application Backend", version="0.1.0")
app.include_router(auth_router)
app.include_router(consents_router)
app.include_router(cycle_history_router)
app.include_router(periods_router)
app.include_router(observations_router)
app.add_api_route("/ready", readiness, methods=["GET"], include_in_schema=False)


@app.middleware("http")
async def restrict_demo_writes(request: Request, call_next):
    try:
        demo = TypeAdapter(bool).validate_python(os.getenv("SAKHI_DEMO_MODE", "false"))
        prototype = TypeAdapter(bool).validate_python(
            os.getenv("SAKHI_PUBLIC_PROTOTYPE", "false")
        )
        if demo or prototype:
            get_settings()
    except (SettingsConfigurationError, ValidationError):
        return JSONResponse(
            status_code=503,
            headers={"Cache-Control": "no-store"},
            content={
                "error": {
                    "code": "service_unavailable",
                    "message": "Service temporarily unavailable.",
                },
                "request_id": str(uuid.uuid4()),
            },
        )
    if (
        demo
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and not (
            (request.method == "POST" and request.url.path == "/api/v1/auth/login")
            or (
                request.method == "DELETE"
                and request.url.path == "/api/v1/auth/session"
            )
        )
    ):
        return JSONResponse(
            status_code=403,
            headers={"Cache-Control": "no-store"},
            content={
                "error": {
                    "code": "demo_read_only",
                    "message": "Synthetic demo is read-only.",
                },
                "request_id": str(uuid.uuid4()),
            },
        )
    if prototype and not await allowed_prototype_write(request):
        return JSONResponse(
            status_code=403,
            headers={"Cache-Control": "no-store"},
            content={
                "error": {
                    "code": "prototype_fixture_required",
                    "message": "Use a fictional example.",
                },
                "request_id": str(uuid.uuid4()),
            },
        )
    return await call_next(request)


@app.exception_handler(DBAPIError)
@app.exception_handler(PoolTimeoutError)
async def unavailable_database(
    _: Request, __: DBAPIError | PoolTimeoutError
) -> JSONResponse:
    """Keep database and connection-pool details out of public errors."""
    return JSONResponse(
        status_code=503,
        headers={"Cache-Control": "no-store", "Retry-After": "1"},
        content={
            "error": {
                "code": "service_unavailable",
                "message": "Service temporarily unavailable.",
            },
            "request_id": str(uuid.uuid4()),
        },
    )


@app.exception_handler(SettingsConfigurationError)
async def invalid_server_configuration(
    _: Request, __: SettingsConfigurationError
) -> JSONResponse:
    """Do not reveal database URLs or auth secrets when server configuration is invalid."""
    return JSONResponse(
        status_code=503,
        headers={"Cache-Control": "no-store"},
        content={
            "error": {
                "code": "service_unavailable",
                "message": "Service temporarily unavailable.",
            },
            "request_id": str(uuid.uuid4()),
        },
    )


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
    """Do not reflect credentials or other supplied sensitive input in validation responses."""
    return JSONResponse(
        status_code=422,
        headers={"Cache-Control": "no-store"},
        content={
            "error": {"code": "invalid_request", "message": "Invalid request."},
            "request_id": str(uuid.uuid4()),
        },
    )


@app.exception_handler(HTTPException)
async def application_error(_: Request, exception: HTTPException) -> JSONResponse:
    """Return the documented error envelope without reflecting supplied input."""
    code = (
        exception.detail
        if isinstance(exception.detail, str) and exception.detail.isidentifier()
        else "request_failed"
    )
    message = {
        401: "Authentication failed.",
        403: "Request denied.",
        409: "Request conflicts with an existing operation.",
        410: "Result unavailable.",
    }.get(exception.status_code, "Request failed.")
    headers = {"Cache-Control": "no-store"}
    if exception.headers:
        headers.update(exception.headers)
    return JSONResponse(
        status_code=exception.status_code,
        content={
            "error": {"code": code, "message": message},
            "request_id": str(uuid.uuid4()),
        },
        headers=headers,
    )


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["backend"] = "backend"


@app.get("/health", response_model=HealthResponse, tags=["operations"])
async def health() -> HealthResponse:
    return HealthResponse()
