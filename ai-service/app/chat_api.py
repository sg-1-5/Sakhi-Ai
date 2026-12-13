from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.chat import ProviderUnavailable, UnsupportedConfirmation, generate_chat_reply
from app.chat_schemas import ChatInput, MockChatReply
from app.providers import ChatProvider, MockChatProvider

router = APIRouter()


class ChatHTTPError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


async def chat_error_response(_request: Request, exc: ChatHTTPError) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if exc.status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        status_code=exc.status_code,
        headers=headers,
        content={
            "error": {"code": exc.code, "message": str(exc)},
            "request_id": str(uuid4()),
        },
    )


async def require_chat_delegation() -> None:
    # Every request is denied until the shared delegation verifier is implemented.
    raise ChatHTTPError(
        401, "unauthenticated", "A verified service delegation is required."
    )


async def parse_chat_input(
    request: Request,
    _delegation: Annotated[None, Depends(require_chat_delegation)],
) -> ChatInput:
    # Read the body only after the delegation dependency succeeds.
    key = request.headers.get("Idempotency-Key", "")
    if not 16 <= len(key) <= 128:
        raise ChatHTTPError(
            422, "invalid_input", "A valid Idempotency-Key is required."
        )
    if "X-Action-Grant" in request.headers:
        raise ChatHTTPError(
            422, "invalid_input", "Action grants are unsupported in mock chat."
        )
    media_type = (
        request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    )
    if media_type != "application/json":
        raise ChatHTTPError(
            422, "invalid_input", "Expected an application/json request."
        )

    try:
        return ChatInput.model_validate_json(await request.body())
    except ValidationError:
        raise ChatHTTPError(
            422, "invalid_input", "The chat request is invalid."
        ) from None


async def get_chat_provider() -> ChatProvider:
    return MockChatProvider()


@router.post(
    "/internal/v1/chat/messages", response_model=MockChatReply, include_in_schema=False
)
async def post_chat_message(
    message: Annotated[ChatInput, Depends(parse_chat_input)],
    provider: Annotated[ChatProvider, Depends(get_chat_provider)],
    response: Response,
) -> MockChatReply:
    try:
        reply = await generate_chat_reply(message, provider)
    except UnsupportedConfirmation:
        raise ChatHTTPError(
            422, "invalid_input", "Confirmation is unsupported in mock chat."
        ) from None
    except ProviderUnavailable:
        raise ChatHTTPError(
            503, "unavailable", "The chat provider is unavailable."
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return reply
