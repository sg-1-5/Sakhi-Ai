import asyncio

from httpx import ASGITransport, AsyncClient

from app.main import app, create_app


def test_health_contract() -> None:
    async def request_health():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get("/health")

    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ai-service"}


def test_readiness_is_separate_from_liveness() -> None:
    async def request_ready():
        async with AsyncClient(
            transport=ASGITransport(app=create_app()), base_url="http://test"
        ) as client:
            return await client.get("/readyz")

    response = asyncio.run(request_ready())
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "mode": "mock"}
