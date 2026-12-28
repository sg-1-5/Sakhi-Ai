import asyncio
import json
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
from app.runtime_adapter import ChatRuntimeUnavailable

router = APIRouter()


def _unique_json_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member.")
        result[key] = value
    return result


def _one_header(request: Request, name: str) -> str | None:
    values = request.headers.getlist(name)
    return values[0] if len(values) == 1 else None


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
    if request.url.query:
        raise ChatHTTPError(422, "invalid_input", "Query parameters are not accepted.")
    verifier = getattr(request.app.state, "delegation_verifier", None)
    if verifier is None:
        raise ChatHTTPError(
            401, "unauthenticated", "A verified service delegation is required."
        )

    idempotency_key = _one_header(request, "Idempotency-Key")
    if idempotency_key is None or not 16 <= len(idempotency_key) <= 128:
        raise ChatHTTPError(
            422, "invalid_input", "A valid Idempotency-Key is required."
        )
    content_type = _one_header(request, "Content-Type")
    media_type = (
        "" if content_type is None else content_type.partition(";")[0].strip().lower()
    )
    if media_type != "application/json":
        raise ChatHTTPError(
            422, "invalid_input", "Expected an application/json request."
        )
    try:
        body = await read_bounded_body(request)
    except InvalidChatBody:
        raise ChatHTTPError(
            422, "invalid_input", "The chat request is invalid."
        ) from None

    try:
        context = verifier.verify_authorization(
            request.headers.getlist("authorization"),
            method=request.method,
            path=request.url.path,
            body=body,
            idempotency_key=idempotency_key,
        )
        request.state.chat_body = body
        return context
    except DelegationError as error:
        status, message = {
            "unauthenticated": (401, "A verified service delegation is required."),
            "forbidden": (403, "The delegation does not allow chat."),
            "token_replayed": (409, "The service delegation was already used."),
            "unavailable": (503, "Chat authorization is unavailable."),
        }[error.code]
        raise ChatHTTPError(status, error.code, message) from None


async def parse_chat_input(
    request: Request,
    delegation: Annotated[TrustedChatContext, Depends(require_chat_delegation)],
) -> ChatInput:
    key = _one_header(request, "Idempotency-Key")
    if key is None or not 16 <= len(key) <= 128:
        raise ChatHTTPError(
            422, "invalid_input", "A valid Idempotency-Key is required."
        )
    content_type = _one_header(request, "Content-Type")
    media_type = (
        "" if content_type is None else content_type.partition(";")[0].strip().lower()
    )
    if media_type != "application/json":
        raise ChatHTTPError(
            422, "invalid_input", "Expected an application/json request."
        )
    if request.headers.getlist("X-Action-Grant"):
        raise ChatHTTPError(
            422, "invalid_input", "Action grants are unsupported in this chat mode."
        )
    try:
        body = getattr(request.state, "chat_body", None)
        if body is None:
            body = await read_bounded_body(request)
        message = ChatInput.model_validate(
            json.loads(body.decode("utf-8"), object_pairs_hook=_unique_json_members)
        )
        if delegation is None:
            return message
        if (
            message.conversation_id is not None
            and message.conversation_id != delegation.conversation_id
        ):
            raise ValueError("Conversation binding mismatch.")
        return message.model_copy(
            update={"conversation_id": delegation.conversation_id}
        )
    except (
        AttributeError,
        UnicodeError,
        ValidationError,
        ValueError,
        json.JSONDecodeError,
    ):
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
    delegation: Annotated[TrustedChatContext | None, Depends(require_chat_delegation)],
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
        runtime = getattr(state, "chat_runtime", None)
        if runtime is not None:
            reply = await runtime.invoke(delegation, message)
        elif delegation is not None and not getattr(
            state, "allow_stateless_signed_chat_for_tests", False
        ):
            raise ChatHTTPError(
                503,
                "unavailable",
                "The authorized chat runtime is unavailable.",
            )
        else:
            reply = await generate_chat_reply(
                message, provider, status=state.chat_reply_status, session=session
            )
        outcome = "success"
    except ChatRuntimeUnavailable:
        raise ChatHTTPError(
            503, "unavailable", "Chat authorization or runtime is unavailable."
        ) from None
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
