import asyncio

import anyio
import anyio.lowlevel
from fastapi import Response

from app.auth import (
    csrf_for_session,
    hash_password,
    issue_session,
    password_work_limiter,
    token_hash,
    verify_password,
)
from app.config import Settings
from app.models import Account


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
    )
    issue_session(response, Account(email="cookie@example.test", password_hash="synthetic"), Recorder(), production)

    cookie = response.headers["set-cookie"].lower()
    assert added and "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie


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
