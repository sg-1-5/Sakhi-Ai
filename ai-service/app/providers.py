from collections.abc import Callable
from typing import Protocol, runtime_checkable

from app.inference import InferenceCall, legacy_call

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
        return legacy_call(lambda: self.generate(content), provider="mock", local=True)
