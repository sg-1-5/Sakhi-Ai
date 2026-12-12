from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.chat_api import ChatHTTPError, chat_error_response
from app.chat_api import router as chat_router


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["ai-service"] = "ai-service"


async def health() -> HealthResponse:
    return HealthResponse()


def create_app() -> FastAPI:
    app = FastAPI(title="Sakhi AI Service", version="0.1.0")
    app.get("/health", response_model=HealthResponse, tags=["operations"])(health)
    app.include_router(chat_router)
    app.add_exception_handler(ChatHTTPError, chat_error_response)
    return app


app = create_app()
