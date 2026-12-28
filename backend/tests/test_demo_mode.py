import asyncio
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/auth/register"),
        ("POST", "/api/v1/periods"),
        ("PUT", "/api/v1/consents"),
        ("DELETE", "/api/v1/symptoms/00000000-0000-4000-8000-000000000000"),
        ("POST", "/api/v1/chat"),
    ],
)
def test_demo_rejects_mutations_before_parsing(monkeypatch, method, path):
    monkeypatch.setenv("SAKHI_DEMO_MODE", "true")
    monkeypatch.setattr(
        "app.main.get_settings", lambda: SimpleNamespace(sakhi_demo_mode=True)
    )

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.request(method, path, content=b"private free text")

    response = asyncio.run(exercise())
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "private free text" not in response.text


def test_demo_does_not_block_health(monkeypatch):
    async def health():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get("/health")

    monkeypatch.setenv("SAKHI_DEMO_MODE", "true")
    monkeypatch.setattr(
        "app.main.get_settings", lambda: SimpleNamespace(sakhi_demo_mode=True)
    )
    assert asyncio.run(health()).status_code == 200


def test_invalid_demo_mode_fails_closed(monkeypatch):
    monkeypatch.setenv("SAKHI_DEMO_MODE", "invalid")

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post("/api/v1/periods", json={})

    response = asyncio.run(exercise())
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"


def test_enabled_demo_with_invalid_server_configuration_fails_closed(monkeypatch):
    from app.config import SettingsConfigurationError

    monkeypatch.setenv("SAKHI_DEMO_MODE", "true")

    def invalid_settings():
        raise SettingsConfigurationError("invalid server configuration")

    monkeypatch.setattr("app.main.get_settings", invalid_settings)

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post("/api/v1/periods", json={})

    response = asyncio.run(exercise())
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"


def test_demo_requires_dedicated_database():
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql://user:password@localhost/real_data",
            auth_secret_key="s" * 32,
            sakhi_demo_mode=True,
        )
    assert (
        Settings(
            database_url="postgresql://user:password@localhost/real_data",
            auth_secret_key="s" * 32,
            sakhi_demo_mode=False,
        ).sakhi_demo_mode
        is False
    )
