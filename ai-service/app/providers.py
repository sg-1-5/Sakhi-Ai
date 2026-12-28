from collections.abc import Callable
from typing import Protocol, runtime_checkable

from app.inference import InferenceCall

PrepareJSON = Callable[[str, str, dict[str, object]], InferenceCall]


class ChatProvider(Protocol):
    async def generate(self, content: str, /) -> str: ...


@runtime_checkable
class MeteredChatProvider(Protocol):
    def prepare_chat(self, content: str, /) -> InferenceCall: ...


class MockChatProvider:
    async def generate(self, content: str, /) -> str:
        return "Mock response for local testing."

    def prepare_chat(self, content: str, /) -> InferenceCall:
        async def send(output_limit: int | None):
            from app.inference import ProviderReply, TokenCount

            if output_limit is None:
                raise RuntimeError("Output token budget is required.")
            return ProviderReply(
                await self.generate(content), TokenCount(1), TokenCount(1)
            )

        return InferenceCall(
            "mock",
            "deterministic",
            send,
            input_upper_bound=1,
            output_limit=1,
            local=True,
        )
