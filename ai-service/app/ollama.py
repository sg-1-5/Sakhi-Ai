import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from app.chat_schemas import CHAT_TEXT_MAX_LENGTH
from app.prompts import SAKHI_SYSTEM_PROMPT_V1
from app.provider_config import OllamaSettings

MAX_RESPONSE_BYTES = 64 * 1024


class OllamaUnavailable(Exception):
    def __init__(self) -> None:
        super().__init__("The chat provider is unavailable.")


class OllamaChatProvider:
    def __init__(self, settings: OllamaSettings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def generate(self, content: str, /) -> str:
        reply = await self._generate(SAKHI_SYSTEM_PROMPT_V1, content)
        return reply.strip()

    async def generate_json(
        self, system_prompt: str, content: str, schema: dict[str, object], /
    ) -> str:
        """Accept the experiment's application-owned prompt and output schema."""
        return await self._generate(system_prompt, content, schema)

    async def _generate(
        self, system_prompt: str, content: str, schema: dict[str, object] | None = None
    ) -> str:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.timeout_seconds
        try:
            async with asyncio.timeout_at(deadline):
                reply = await self._request_reply(system_prompt, content, schema)
        except (
            TimeoutError,
            httpx.HTTPError,
            httpx.StreamError,
            ValueError,
            RecursionError,
        ):
            raise OllamaUnavailable from None
        if loop.time() >= deadline:
            raise OllamaUnavailable
        return reply

    async def _request_reply(
        self, system_prompt: str, content: str, schema: dict[str, object] | None
    ) -> str:
        settings = self._settings
        payload: dict[str, object] = {
            "model": settings.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
            "stream": False,
            "options": {
                "temperature": settings.temperature,
                "num_predict": settings.max_output_tokens,
                "num_ctx": settings.context_limit,
            },
        }
        if schema is not None:
            payload["format"] = schema
        async with self._client.stream("POST", "/api/chat", json=payload) as response:
            response.raise_for_status()
            media_type = response.headers.get("content-type", "").split(";", 1)[0]
            encoding = response.headers.get("content-encoding", "identity")
            if (
                media_type.strip().lower() != "application/json"
                or encoding.lower() != "identity"
            ):
                raise OllamaUnavailable

            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise OllamaUnavailable
                body.extend(chunk)

        result = json.loads(body.decode("utf-8"))
        if not isinstance(result, dict) or result.get("done") is not True:
            raise OllamaUnavailable
        # Ollama marks token-limited replies done even when it cuts off the text.
        if result.get("done_reason") == "length":
            raise OllamaUnavailable
        message = result.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise OllamaUnavailable
        text = message.get("content")
        if (
            not isinstance(text, str)
            or len(text) > CHAT_TEXT_MAX_LENGTH
            or not text.strip()
        ):
            raise OllamaUnavailable
        # Reject unpaired surrogates before the API attempts UTF-8 serialization.
        text.encode("utf-8")
        return text


@asynccontextmanager
async def open_ollama_provider(
    settings: OllamaSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> AsyncIterator[OllamaChatProvider]:
    async with httpx.AsyncClient(
        base_url=settings.base_url,
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        timeout=httpx.Timeout(
            settings.timeout_seconds, connect=min(2, settings.timeout_seconds)
        ),
    ) as client:
        yield OllamaChatProvider(settings, client)
