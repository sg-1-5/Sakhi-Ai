import asyncio
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from app.chat_schemas import ChatInput, ChatReply, MockChatReply
from app.providers import ChatProvider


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
) -> ChatReply:
    if message.confirm_proposal_id is not None:
        raise UnsupportedConfirmation

    loop = asyncio.get_running_loop()
    expires_at = loop.time() + timeout_seconds
    try:
        async with asyncio.timeout_at(expires_at) as timeout:
            reply = await provider.generate(message.content)
    except Exception:  # noqa: BLE001
        # Provider SDK exceptions can contain prompts or credentials.
        raise ProviderUnavailable from None

    # An adapter can suppress cancellation or return without yielding to the timer.
    if timeout.expired() or loop.time() >= expires_at:
        raise ProviderUnavailable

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
