import asyncio

from httpx import ASGITransport, AsyncClient

from app.config import Settings, get_settings
from app.database import get_db
from app.main import app


def test_health_contract() -> None:
    async def request_health():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/health")

    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "backend"}


def test_validation_error_does_not_reflect_password() -> None:
    configured = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
    )

    async def request_invalid_credentials():
        app.dependency_overrides[get_db] = lambda: None
        app.dependency_overrides[get_settings] = lambda: configured
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                return await client.post(
                    "/api/v1/auth/login",
                    headers={"Origin": "http://127.0.0.1:3000"},
                    json={"email": "demo@example.test", "password": "too-short"},
                )
        finally:
            app.dependency_overrides.clear()

    response = asyncio.run(request_invalid_credentials())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "too-short" not in response.text
