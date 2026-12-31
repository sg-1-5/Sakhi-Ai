import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings, get_settings
from app.database import get_db
from app.main import app


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("POST", "/periods", {"date": "2020-01-01", "timezone": "UTC"}, 401),
        ("POST", "/periods", {"date": "2025-07-01", "timezone": "UTC"}, 403),
        (
            "POST",
            "/symptoms",
            {"date": "2020-01-01", "timezone": "UTC", "kind": "pain"},
            403,
        ),
        ("POST", "/symptoms", {"date": [], "timezone": "UTC"}, 403),
        (
            "POST",
            "/bleeding",
            {"date": "2020-01-01", "timezone": "UTC", "flow": "light"},
            401,
        ),
        ("POST", "/chat/messages", {"message": "fixture"}, 403),
        ("PUT", "/consents", {"scope": "semantic_memory", "granted": True}, 403),
    ],
)
def test_public_write_policy(monkeypatch, method, path, body, status):
    monkeypatch.setenv("SAKHI_PUBLIC_PROTOTYPE", "true")
    monkeypatch.setattr("app.main.get_settings", lambda: None)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: None)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: None)

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.request(method, f"/api/v1{path}", json=body)

    response = asyncio.run(request())
    assert response.status_code == status
    if status == 403:
        assert response.json()["error"]["code"] == "prototype_fixture_required"
        assert response.headers["cache-control"] == "no-store"


def test_public_prototype_requires_separate_database():
    with pytest.raises(ValueError, match="dedicated production database"):
        Settings(
            database_url="postgresql+psycopg://example@localhost/sakhi_synthetic_demo",
            auth_secret_key="synthetic-only-" * 3,
            auth_allowed_origins="https://example.test",
            environment="production",
            sakhi_public_prototype=True,
        )
