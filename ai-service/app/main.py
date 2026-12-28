from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.chat_api import ChatHTTPError, chat_error_response
from app.chat_api import router as chat_router
from app.delegation import DelegationVerifier
from app.inference import InferenceBudget, PricingProfile
from app.inference_metrics import InferenceMetrics
from app.ollama import open_ollama_provider
from app.provider_config import ProviderSettings
from app.provider_registry import HTTP_MOCK_PROFILE, ProviderRegistry, ollama_profile
from app.providers import MockChatProvider
from app.runtime_adapter import OrchestratedChatRuntime


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["ai-service"] = "ai-service"


class ReadinessResponse(BaseModel):
    status: Literal["ready"] = "ready"
    mode: Literal["mock", "configured"]


async def health() -> HealthResponse:
    return HealthResponse()


async def ready(mode: Literal["mock", "configured"]) -> ReadinessResponse:
    return ReadinessResponse(mode=mode)


def create_app(
    *,
    delegation_verifier: DelegationVerifier | None = None,
    settings: ProviderSettings | None = None,
    inference_budget: InferenceBudget | None = None,
    inference_prices: tuple[PricingProfile, ...] = (),
    chat_runtime: OrchestratedChatRuntime | None = None,
) -> FastAPI:
    settings = settings if settings is not None else ProviderSettings()
    ollama = settings.ollama
    registry = ProviderRegistry(
        (HTTP_MOCK_PROFILE,)
        if ollama is None
        else (HTTP_MOCK_PROFILE, ollama_profile(ollama))
    )
    selected = (
        registry.for_chat()
        if ollama is None
        else registry.for_chat(("ollama", ollama.model))
    )
    if inference_budget is not None:
        budget = inference_budget
    else:
        model_window = 4096 if ollama is None else min(4096, ollama.context_limit)
        output_ceiling = (
            1024
            if ollama is None
            else min(1024, ollama.max_output_tokens, model_window)
        )
        budget = InferenceBudget(
            max_input_tokens=min(3072, model_window - output_ceiling),
            max_output_tokens=output_ceiling,
            max_total_tokens=model_window,
        )
    if budget.max_duration_seconds > 2:
        raise ValueError("The HTTP inference deadline is at most two seconds.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if selected.provider == "mock":
            yield
            return
        assert ollama is not None
        async with open_ollama_provider(ollama) as provider:
            app.state.chat_provider = provider
            try:
                yield
            finally:
                app.state.chat_provider = None

    app = FastAPI(title="Sakhi AI Service", version="0.1.0", lifespan=lifespan)
    app.state.chat_provider = (
        MockChatProvider() if selected.provider == "mock" else None
    )
    app.state.chat_runtime = chat_runtime
    app.state.inference_budget = budget
    app.state.inference_prices = inference_prices
    app.state.inference_metrics = InferenceMetrics(currency=budget.currency)
    app.state.chat_reply_status = "mock" if selected.provider == "mock" else "answered"
    # Supply a verifier only when constructing an isolated synthetic test app.
    app.state.delegation_verifier = delegation_verifier
    app.get("/health", response_model=HealthResponse, tags=["operations"])(health)

    async def readiness() -> ReadinessResponse:
        return await ready("mock" if selected.provider == "mock" else "configured")

    app.get("/readyz", response_model=ReadinessResponse, tags=["operations"])(readiness)
    app.include_router(chat_router)
    app.add_exception_handler(ChatHTTPError, chat_error_response)
    return app


app = create_app(settings=ProviderSettings.from_env())
