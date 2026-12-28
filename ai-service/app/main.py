from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.backend_integration import BackendServiceClient
from app.chat_api import ChatHTTPError, chat_error_response
from app.chat_api import router as chat_router
from app.delegation import DelegationVerifier
from app.inference import InferenceBudget, PricingProfile
from app.inference_metrics import InferenceMetrics
from app.integration_config import RuntimeIntegrationSettings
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
    backend_service_client: BackendServiceClient | None = None,
    allow_stateless_signed_chat_for_tests: bool = False,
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
            try:
                yield
            finally:
                if backend_service_client is not None:
                    await backend_service_client.aclose()
            return
        assert ollama is not None
        async with open_ollama_provider(ollama) as provider:
            app.state.chat_provider = provider
            try:
                yield
            finally:
                app.state.chat_provider = None
                if backend_service_client is not None:
                    await backend_service_client.aclose()

    app = FastAPI(title="Sakhi AI Service", version="0.1.0", lifespan=lifespan)
    app.state.chat_provider = (
        MockChatProvider() if selected.provider == "mock" else None
    )
    app.state.chat_runtime = chat_runtime
    app.state.backend_service_client = backend_service_client
    app.state.allow_stateless_signed_chat_for_tests = (
        allow_stateless_signed_chat_for_tests
    )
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


def _configured_app() -> FastAPI:
    settings = ProviderSettings.from_env()
    integration = RuntimeIntegrationSettings.from_env()
    if integration is None:
        return create_app(settings=settings)
    if settings.provider != "mock":
        raise ValueError(
            "ADR-011 local runtime integration requires the mock provider."
        )
    runtime, backend_client = integration.build_chat_runtime(MockChatProvider())
    return create_app(
        settings=settings,
        delegation_verifier=integration.build_delegation_verifier(),
        chat_runtime=runtime,
        backend_service_client=backend_client,
    )


app = _configured_app()
