import asyncio
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from app.chat_schemas import ChatInput, ChatReply, MockChatReply
from app.inference import InferenceSession, legacy_call
from app.providers import ChatProvider, MeteredChatProvider


class UnsupportedConfirmation(Exception):
    pass


class ProviderUnavailable(Exception):
    pass


async def generate_chat_reply(
    message: ChatInput,
    provider: ChatProvider,
    *,
    timeout_seconds: float = 2.0,
    status: Literal["mock", "answered"] = "mock",
    session: InferenceSession | None = None,
) -> ChatReply:
    if message.confirm_proposal_id is not None:
        raise UnsupportedConfirmation

    try:
        if session is None:
            reply = await _legacy_reply(message.content, provider, timeout_seconds)
        else:
            call = (
                provider.prepare_chat(message.content)
                if isinstance(provider, MeteredChatProvider)
                else legacy_call(lambda: provider.generate(message.content))
            )
            reply = (await session.dispatch(call)).text
    except Exception:  # noqa: BLE001
        # Provider SDK exceptions can contain prompts or credentials.
        raise ProviderUnavailable from None

    reply_model = MockChatReply if status == "mock" else ChatReply
    try:
        return reply_model(
            conversation_id=message.conversation_id or uuid4(),
            message_id=uuid4(),
            reply=reply,
            status=status,
            proposal=None,
            citations=(),
        )
    except ValidationError:
        raise ProviderUnavailable from None


async def _legacy_reply(content: str, provider: ChatProvider, seconds: float) -> str:
    loop = asyncio.get_running_loop()
    expires_at = loop.time() + seconds
    async with asyncio.timeout_at(expires_at) as timeout:
        reply = await provider.generate(content)
    # An adapter can suppress cancellation or return without yielding to the timer.
    if timeout.expired() or loop.time() >= expires_at:
        raise ProviderUnavailable
    return reply
