"""Bounded, synthetic deployment readiness; never log exception contents."""

import logging
from urllib.request import urlopen

import psycopg
from fastapi.responses import JSONResponse

from app.config import SettingsConfigurationError, get_settings

logger = logging.getLogger("uvicorn.error")
_previous: tuple[str, str] | None = None


def database_ready(settings) -> bool:
    url = str(settings.database_url).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    with (
        psycopg.connect(
            url, connect_timeout=3, options="-c statement_timeout=2000"
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb "
            "AND NOT has_schema_privilege(current_user, 'public', 'CREATE') "
            "AND NOT has_table_privilege(current_user, 'alembic_version', 'UPDATE') "
            "FROM pg_roles WHERE rolname = current_user"
        )
        restricted = cursor.fetchone() == (True,)
        # Runtime deliberately cannot read Alembic metadata. Probe required tables instead.
        cursor.execute("SELECT 1 FROM accounts LIMIT 0")
        cursor.execute("SELECT 1 FROM periods LIMIT 0")
        cursor.execute("SELECT 1 FROM symptom_observations LIMIT 0")
        cursor.execute("SELECT 1 FROM bleeding_observations LIMIT 0")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='btree_gist')"
        )
        return restricted and cursor.fetchone() == (True,)


def readiness() -> JSONResponse:
    global _previous
    component, status = "backend", "configuration_invalid"
    try:
        settings = get_settings()
    except SettingsConfigurationError:
        status = "configuration_invalid"
    else:
        component, status = "database", "unavailable_or_incompatible"
        try:
            available = database_ready(settings)
        except psycopg.Error:
            available = False
        if available:
            component, status = "frontend", "unavailable"
            try:
                with urlopen("http://127.0.0.1:3000/", timeout=5) as response:
                    if response.status == 200:
                        component, status = "application", "ready"
            except OSError:
                status = "unavailable"
    state = (component, status)
    if state != _previous:
        logger.info("readiness component=%s status=%s", component, status)
        _previous = state
    return JSONResponse(
        {"component": component, "status": status},
        status_code=200 if status == "ready" else 503,
        headers={"Cache-Control": "no-store"},
    )
