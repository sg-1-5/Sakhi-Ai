from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Sakhi AI Application Backend", version="0.1.0")


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["backend"] = "backend"


@app.get("/health", response_model=HealthResponse, tags=["operations"])
async def health() -> HealthResponse:
    return HealthResponse()
