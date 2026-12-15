from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.chat_api import ChatHTTPError, chat_error_response
from app.chat_api import router as chat_router
from app.delegation import DelegationVerifier
from app.ollama import open_ollama_provider
from app.provider_config import ProviderSettings
from app.providers import MockChatProvider


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["ai-service"] = "ai-service"


async def health() -> HealthResponse:
    return HealthResponse()


def create_app(
    *,
    delegation_verifier: DelegationVerifier | None = None,
    settings: ProviderSettings | None = None,
) -> FastAPI:
    settings = settings if settings is not None else ProviderSettings()
    ollama = settings.ollama

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if ollama is None:
            yield
            return
        async with open_ollama_provider(ollama) as provider:
            app.state.chat_provider = provider
            try:
                yield
            finally:
                app.state.chat_provider = None

    app = FastAPI(title="Sakhi AI Service", version="0.1.0", lifespan=lifespan)
    app.state.chat_provider = MockChatProvider() if ollama is None else None
    app.state.chat_reply_status = "mock" if ollama is None else "answered"
    # Supply a verifier only when constructing an isolated synthetic test app.
    app.state.delegation_verifier = delegation_verifier
    app.get("/health", response_model=HealthResponse, tags=["operations"])(health)
    app.include_router(chat_router)
    app.add_exception_handler(ChatHTTPError, chat_error_response)
    return app


app = create_app(settings=ProviderSettings.from_env())
