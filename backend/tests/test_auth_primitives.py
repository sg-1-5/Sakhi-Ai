import asyncio
import logging
import os
import uuid
from types import SimpleNamespace

import anyio
import anyio.lowlevel
import pytest
from fastapi import HTTPException, Request, Response
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.access_log import install_history_access_log_redaction
from app.auth import (
    csrf_for_session,
    enforce_auth_rate_limit,
    hash_password,
    issue_session,
    password_work_limiter,
    reset_auth_rate_limits,
    token_hash,
    verify_password,
)
from app.config import Settings, SettingsConfigurationError, get_settings
from app.consents import is_current_consent_policy
from app.main import application_error, unavailable_database
from app.models import Account
from app.routes_consents import ConsentChange
from app.routes_cycle_history import cycle_history


def settings() -> Settings:
    return Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
    )


def test_argon2id_hashing_and_verification() -> None:
    password = "synthetic-password-2030"
    configured = settings()
    password_hash = asyncio.run(hash_password(password, configured))
    valid, rehash = asyncio.run(verify_password(password_hash, password, configured))

    assert password not in password_hash
    assert password_hash.startswith("$argon2id$")
    assert valid
    assert not rehash
    assert (
        asyncio.run(verify_password(password_hash, "wrong-password-2030", configured))[
            0
        ]
        is False
    )


def test_session_and_csrf_tokens_are_not_plaintext_storage_values() -> None:
    raw_token = "synthetic-session-token"
    csrf_token = csrf_for_session(raw_token, settings())

    assert token_hash(raw_token) != raw_token
    assert csrf_token != raw_token
    assert token_hash(csrf_token) != csrf_token


def test_csrf_token_is_bound_to_its_own_session() -> None:
    configured = settings()

    assert csrf_for_session("synthetic-session-a", configured) != csrf_for_session(
        "synthetic-session-b", configured
    )


def test_production_session_cookie_is_secure_http_only_and_lax() -> None:
    added = []

    class Recorder:
        def add(self, value) -> None:
            added.append(value)

    response = Response()
    production = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
        environment="production",
        auth_allowed_origins="https://app.example.test",
    )
    issue_session(
        response,
        Account(email="cookie@example.test", password_hash="synthetic"),
        Recorder(),
        production,
    )

    cookie = response.headers["set-cookie"].lower()
    assert (
        added
        and "secure" in cookie
        and "httponly" in cookie
        and "samesite=lax" in cookie
    )


def test_production_rejects_non_https_allowed_origins() -> None:
    with pytest.raises(ValueError, match="production origins"):
        Settings(
            database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
            auth_secret_key="s" * 32,
            environment="production",
            auth_allowed_origins="http://localhost:3000",
        )


def test_password_work_limiter_releases_cancelled_waiters() -> None:
    configured = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
        auth_password_max_concurrency=1,
    )

    async def exercise() -> None:
        limiter = password_work_limiter(configured)
        await limiter.acquire()

        async def waiting_operation() -> None:
            async with limiter:
                raise AssertionError("cancelled work must not acquire capacity")

        task = asyncio.create_task(waiting_operation())
        await anyio.lowlevel.checkpoint()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert limiter.borrowed_tokens == 1
        limiter.release()
        assert limiter.borrowed_tokens == 0

    asyncio.run(exercise())


def test_auth_rate_limit_sets_retry_after() -> None:
    from fastapi import HTTPException
    from starlette.requests import Request

    configured = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
        auth_rate_limit_requests=1,
    )
    request = Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": []})
    reset_auth_rate_limits()
    enforce_auth_rate_limit(request, "login", configured)
    try:
        enforce_auth_rate_limit(request, "login", configured)
    except HTTPException as error:
        assert error.status_code == 429
        assert error.headers == {"Retry-After": "60"}
    else:
        raise AssertionError("expected rate limit")
    finally:
        reset_auth_rate_limits()


def test_invalid_server_configuration_does_not_include_secret(monkeypatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("DATABASE_URL", "not-a-database-url-with-secret")
    monkeypatch.setenv("AUTH_SECRET_KEY", "s" * 32)
    try:
        try:
            get_settings()
        except SettingsConfigurationError as error:
            assert "secret" not in str(error).lower()
            assert "database" not in str(error).lower()
        else:
            raise AssertionError("expected safe configuration error")
    finally:
        get_settings.cache_clear()
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("AUTH_SECRET_KEY", None)


@pytest.mark.parametrize("value", ["true", "false", 0, 1])
def test_consent_granted_requires_a_json_boolean(value: object) -> None:
    with pytest.raises(ValidationError):
        ConsentChange.model_validate(
            {"scope": "semantic_memory", "granted": value, "policy_version": "v1"}
        )


def test_consent_policy_versions_are_server_owned() -> None:
    assert is_current_consent_policy("semantic_memory", "v1")
    assert not is_current_consent_policy("semantic_memory", "unrecognized")


def test_application_errors_are_not_cached() -> None:
    request = Request({"type": "http", "headers": []})
    response = asyncio.run(application_error(request, HTTPException(status_code=409)))
    assert response.headers["cache-control"] == "no-store"


def test_history_access_log_redacts_query_string() -> None:
    install_history_access_log_redaction()
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1",
            "GET",
            "/api/v1/cycles?from_date=2020-01-01&cursor=private",
            "1.1",
            200,
        ),
        None,
    )
    for filter_ in logging.getLogger("uvicorn.access").filters:
        filter_.filter(record)
    assert "2020" not in record.getMessage()
    assert "private" not in record.getMessage()
    assert "/api/v1/cycles HTTP/1.1" in record.getMessage()


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/api/v1/periods?date=2020-01-01", "/api/v1/periods"),
        (
            "/api/v1/periods/123e4567-e89b-12d3-a456-426614174000",
            "/api/v1/periods/{record}",
        ),
        (
            "/api/v1/periods/123e4567-e89b-12d3-a456-426614174000/end?x=private",
            "/api/v1/periods/{record}/end",
        ),
        ("/api/v1/periods/not-a-uuid?date=2020-01-01", "/api/v1/periods/{record}"),
    ],
)
def test_period_access_log_redacts_record_identifier(
    target: str, expected: str
) -> None:
    install_history_access_log_redaction()
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", "PUT", target, "1.1", 200),
        None,
    )
    for filter_ in logging.getLogger("uvicorn.access").filters:
        filter_.filter(record)
    assert record.args[2] == expected
    assert "123e4567" not in record.getMessage()
    assert "private" not in record.getMessage()


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/api/v1/symptoms?from_date=2020-01-01&cursor=private", "/api/v1/symptoms"),
        ("/api/v1/bleeding?through_date=2020-01-01", "/api/v1/bleeding"),
        (
            "/api/v1/symptoms/123e4567-e89b-12d3-a456-426614174000?x=private",
            "/api/v1/symptoms/{record}",
        ),
        (
            "/api/v1/bleeding/123e4567-e89b-12d3-a456-426614174000",
            "/api/v1/bleeding/{record}",
        ),
    ],
)
def test_observation_access_log_redacts_query_and_record(
    target: str, expected: str
) -> None:
    install_history_access_log_redaction()
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", "GET", target, "1.1", 200),
        None,
    )
    for filter_ in logging.getLogger("uvicorn.access").filters:
        filter_.filter(record)
    assert record.args[2] == expected
    assert "123e4567" not in record.getMessage()
    assert "private" not in record.getMessage()
    assert "2020" not in record.getMessage()


@pytest.mark.parametrize("pool_timeout", [False, True])
@pytest.mark.parametrize("rollback_fails", [False, True])
def test_cycle_history_database_failures_are_sanitized_and_release_session(
    pool_timeout: bool, rollback_fails: bool
) -> None:
    class FailingSession:
        rolled_back = False
        invalidated = False

        def scalars(self, _query):
            if pool_timeout:
                raise PoolTimeoutError("synthetic private pool detail")
            raise OperationalError(
                "SELECT synthetic private query", {}, RuntimeError("private")
            )

        def rollback(self):
            self.rolled_back = True
            if rollback_fails:
                raise OperationalError("ROLLBACK", {}, RuntimeError("private"))

        def invalidate(self):
            self.invalidated = True

    db = FailingSession()
    context = SimpleNamespace(account=SimpleNamespace(id=uuid.uuid4()))
    with pytest.raises(HTTPException) as caught:
        cycle_history(
            Response(),
            limit=20,
            cursor=None,
            from_date=None,
            through_date=None,
            context=context,
            db=db,
            settings=settings(),
        )
    assert caught.value.status_code == 503
    assert caught.value.detail == "service_unavailable"
    assert caught.value.headers == {"Retry-After": "1"}
    assert db.rolled_back
    assert db.invalidated is rollback_fails
    rendered = asyncio.run(
        application_error(Request({"type": "http", "headers": []}), caught.value)
    )
    assert rendered.headers["cache-control"] == "no-store"
    assert rendered.headers["retry-after"] == "1"
    assert "private" not in rendered.body.decode()
    assert "SELECT" not in rendered.body.decode()


def test_authentication_database_failure_is_sanitized() -> None:
    error = OperationalError(
        "SELECT private", {}, RuntimeError("synthetic private detail")
    )
    response = asyncio.run(
        unavailable_database(Request({"type": "http", "headers": []}), error)
    )
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["retry-after"] == "1"
    assert "private" not in response.body.decode()


def test_observation_strict_window_and_timezone_validation() -> None:

    from app.routes_observations import BleedingCorrection, BleedingInput, SymptomInput

    base = {
        "date": "2020-03-09",
        "timezone": "America/New_York",
        "overflow": False,
        "window_start": "2020-03-09T09:00:00-04:00",
        "observation_minutes": 60,
        "window_complete": True,
    }
    accepted = BleedingInput.model_validate(base)
    assert accepted.overflow is False and accepted.window_complete is True
    assert (
        SymptomInput.model_validate(
            {"date": "2020-03-09", "timezone": "UTC", "kind": "pain", "severity": 0}
        ).severity
        == 0
    )
    for invalid in (
        {**base, "window_start": "2020-03-09T09:00:00+00:00"},
        {**base, "window_start": "2020-03-09T09:00:00"},
        {**base, "window_complete": False},
        {**base, "overflow": 0},
        {**base, "overflow": None},
        {**base, "date": 1583712000},
        {**base, "date": "2020-02-30"},
        {**base, "timezone": "Invalid/Nowhere"},
        {**base, "product_change_count": 1, "product_type": "other"},
    ):
        with pytest.raises(ValidationError):
            BleedingInput.model_validate(invalid)
    for invalid in (True, "1", 1.5):
        with pytest.raises(ValidationError):
            BleedingCorrection.model_validate({**base, "expected_revision": invalid})
