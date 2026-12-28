"""mTLS-only ASGI entry point for private AI platform operations.

Run this application only with Uvicorn's TLS listener configured with
``ssl_cert_reqs=ssl.CERT_REQUIRED`` and the isolated service CA. Uvicorn sets
the ASGI ``scheme`` from its TLS transport state; this module never reads
caller-supplied certificate or forwarding headers.
"""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import SettingsConfigurationError, get_settings
from app.internal_ai import app as private_ai_app
from app.internal_ai import require_service


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if not settings.synthetic_ai_enabled:
        raise SettingsConfigurationError("private synthetic integration is disabled")
    yield


app = FastAPI(
    title="Sakhi private synthetic service",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


def trusted_transport_scope(scope: dict) -> dict:
    """Overwrite any incoming marker using only server-owned ASGI scheme."""
    trusted_scope = dict(scope)
    trusted_scope["sakhi.mtls_verified"] = scope.get("scheme") == "https"
    return trusted_scope


@app.middleware("http")
async def trust_verified_tls_transport(request: Request, call_next):
    # Uvicorn derives ``https`` from the accepted TLS connection. The only
    # configured server for this app requires and validates a client cert.
    # This metadata is assigned by the ASGI application, never parsed from a
    # request header. Plain HTTP remains untrusted and fails closed below.
    request.scope.update(trusted_transport_scope(request.scope))
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/_private/transport-check", include_in_schema=False)
async def transport_check(request: Request):
    settings = get_settings()
    try:
        require_service(request, "authorization:lease", settings)
    except HTTPException:
        raise
    return JSONResponse({"authenticated_transport": "mutual_tls"})


# Private operations are only reachable through this ASGI entry point. The
# public ``app.main:app`` never mounts this sub-application.
app.mount("/", private_ai_app)
