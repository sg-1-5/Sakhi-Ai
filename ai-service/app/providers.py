from typing import Protocol


class ChatProvider(Protocol):
    async def generate(self, content: str, /) -> str: ...


class MockChatProvider:
    async def generate(self, content: str, /) -> str:
        return "Mock response for local testing."
