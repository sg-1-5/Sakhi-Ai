import asyncio
import os

import anyio
import anyio.lowlevel
import pytest
from fastapi import HTTPException, Request, Response
from pydantic import ValidationError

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
from app.main import application_error
from app.models import Account
from app.routes_consents import ConsentChange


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
    assert asyncio.run(verify_password(password_hash, "wrong-password-2030", configured))[0] is False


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
    issue_session(response, Account(email="cookie@example.test", password_hash="synthetic"), Recorder(), production)

    cookie = response.headers["set-cookie"].lower()
    assert added and "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie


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
