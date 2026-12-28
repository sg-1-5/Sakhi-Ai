import json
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

    def prepare(
        self, system: str, content: str, schema: dict[str, object]
    ) -> InferenceCall:
        """Prepare the typed orchestration's deterministic mock JSON response."""
        del schema
        try:
            request = json.loads(content)
            observations = request.get("observations", [])
        except (AttributeError, TypeError, ValueError):
            observations = []
        cycle_tool_available = '"name":"cycle_analytics"' in system
        cycle_tool_used = (
            any(
                isinstance(item, dict) and item.get("tool") == "cycle_analytics"
                for item in observations
            )
            if isinstance(observations, list)
            else False
        )
        if cycle_tool_available and not cycle_tool_used:
            response = {
                "kind": "tool",
                "name": "cycle_analytics",
                "arguments": {"recent_count": 12},
            }
        else:
            response = {
                "kind": "final",
                "answer": {
                    "response_text": (
                        "I can share general educational information. This "
                        "synthetic prototype does not interpret personal records."
                    ),
                    "language": "en",
                    "intent": "other",
                    "requires_professional_care": False,
                },
            }
        payload = json.dumps(response, separators=(",", ":"))

        async def send(output_limit: int | None):
            from app.inference import ProviderReply, TokenCount

            if output_limit is None or output_limit < 1:
                raise RuntimeError("Output token budget is required.")
            return ProviderReply(payload, TokenCount(1), TokenCount(1))

        return InferenceCall(
            "mock",
            "deterministic-typed",
            send,
            input_upper_bound=1,
            output_limit=256,
            local=True,
        )
