import asyncio
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.chat import ProviderUnavailable, UnsupportedConfirmation, generate_chat_reply
from app.chat_schemas import ChatInput, ChatReply
from app.delegation import CHAT_SCOPE, DelegationError, TrustedChatContext
from app.inference import InferenceSession
from app.inference_metrics import WorkflowOutcome
from app.providers import ChatProvider
from app.request_body import InvalidChatBody, read_bounded_body

router = APIRouter()


class ChatHTTPError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


async def chat_error_response(request: Request, exc: ChatHTTPError) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if (
        request.scope.get("http_version") in {"1.0", "1.1"}
        and "content-length" in request.headers
        and "transfer-encoding" in request.headers
    ):
        headers["Connection"] = "close"
    if exc.status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    elif exc.status_code == 403 and exc.code == "forbidden":
        headers["WWW-Authenticate"] = (
            f'Bearer error="insufficient_scope", scope="{CHAT_SCOPE}"'
        )
    return JSONResponse(
        status_code=exc.status_code,
        headers=headers,
        content={
            "error": {"code": exc.code, "message": str(exc)},
            "request_id": str(uuid4()),
        },
    )


async def require_chat_delegation(request: Request) -> TrustedChatContext:
    verifier = getattr(request.app.state, "delegation_verifier", None)
    if verifier is None:
        raise ChatHTTPError(
            401, "unauthenticated", "A verified service delegation is required."
        )

    try:
        return verifier.verify_authorization(request.headers.getlist("authorization"))
    except DelegationError as error:
        status, message = {
            "unauthenticated": (401, "A verified service delegation is required."),
            "forbidden": (403, "The delegation does not allow chat."),
            "token_replayed": (409, "The service delegation was already used."),
            "unavailable": (503, "Chat authorization is unavailable."),
            "invalid_input": (422, "The chat request is invalid."),
        }[error.code]
        raise ChatHTTPError(status, error.code, message) from None


async def parse_chat_input(
    request: Request,
    _delegation: Annotated[TrustedChatContext, Depends(require_chat_delegation)],
) -> ChatInput:
    # Read the body only after the delegation dependency succeeds.
    key = request.headers.get("Idempotency-Key", "")
    if not 16 <= len(key) <= 128:
        raise ChatHTTPError(
            422, "invalid_input", "A valid Idempotency-Key is required."
        )
    if "X-Action-Grant" in request.headers:
        raise ChatHTTPError(
            422, "invalid_input", "Action grants are unsupported in this chat mode."
        )
    media_type = (
        request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    )
    if media_type != "application/json":
        raise ChatHTTPError(
            422, "invalid_input", "Expected an application/json request."
        )

    try:
        return ChatInput.model_validate_json(await read_bounded_body(request))
    except (InvalidChatBody, ValidationError):
        raise ChatHTTPError(
            422, "invalid_input", "The chat request is invalid."
        ) from None


async def get_chat_provider(request: Request) -> ChatProvider:
    provider = request.app.state.chat_provider
    if provider is None:
        raise ChatHTTPError(503, "unavailable", "The chat provider is unavailable.")
    return provider


@router.post(
    "/internal/v1/chat/messages", response_model=ChatReply, include_in_schema=False
)
async def post_chat_message(
    message: Annotated[ChatInput, Depends(parse_chat_input)],
    provider: Annotated[ChatProvider, Depends(get_chat_provider)],
    request: Request,
    response: Response,
) -> ChatReply:
    loop = asyncio.get_running_loop()
    started = loop.time()
    state = request.app.state
    metrics = state.inference_metrics
    outcome: WorkflowOutcome = "error"
    try:
        session = InferenceSession(
            state.inference_budget, metrics, prices=state.inference_prices
        )
        reply = await generate_chat_reply(
            message, provider, status=state.chat_reply_status, session=session
        )
        outcome = "success"
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except UnsupportedConfirmation:
        raise ChatHTTPError(
            422, "invalid_input", "Confirmation is unsupported in this chat mode."
        ) from None
    except ProviderUnavailable:
        raise ChatHTTPError(
            503, "unavailable", "The chat provider is unavailable."
        ) from None

    finally:
        metrics.record_workflow(loop.time() - started, outcome)

    response.headers["Cache-Control"] = "no-store"
    return reply
