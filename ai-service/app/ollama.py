import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from app.chat_schemas import CHAT_TEXT_MAX_LENGTH
from app.inference import (
    InferenceCall,
    InferenceFailed,
    ProviderReply,
    TokenCount,
    valid_token_count,
)
from app.prompts import SAKHI_SYSTEM_PROMPT_V1
from app.provider_config import OllamaSettings

MAX_RESPONSE_BYTES = 64 * 1024


class OllamaUnavailable(InferenceFailed):
    def __str__(self) -> str:
        return "The chat provider is unavailable."


def _token_count(value: object) -> TokenCount | None:
    count = valid_token_count(value)
    return None if count is None else TokenCount(count)


class OllamaChatProvider:
    def __init__(self, settings: OllamaSettings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def generate(self, content: str, /) -> str:
        reply = await self._generate(
            SAKHI_SYSTEM_PROMPT_V1, content, None, self._settings.max_output_tokens
        )
        return reply.text.strip()

    async def generate_json(
        self, system_prompt: str, content: str, schema: dict[str, object], /
    ) -> str:
        """Accept the experiment's application-owned prompt and output schema."""
        reply = await self._generate(
            system_prompt, content, schema, self._settings.max_output_tokens
        )
        return reply.text

    def prepare_chat(self, content: str, /) -> InferenceCall:
        return self._prepare(SAKHI_SYSTEM_PROMPT_V1, content, None)

    def prepare_json(
        self, system_prompt: str, content: str, schema: dict[str, object], /
    ) -> InferenceCall:
        return self._prepare(system_prompt, content, schema)

    def _prepare(
        self, system_prompt: str, content: str, schema: dict[str, object] | None
    ) -> InferenceCall:
        async def send(output_limit: int | None) -> ProviderReply:
            if output_limit is None:
                raise OllamaUnavailable
            reply = await self._generate(system_prompt, content, schema, output_limit)
            if schema is None:
                return ProviderReply(
                    reply.text.strip(), reply.input_tokens, reply.output_tokens
                )
            return reply

        return InferenceCall(
            "ollama",
            self._settings.model,
            send,
            input_upper_bound=(
                len(system_prompt.encode("utf-8"))
                + len(content.encode("utf-8"))
                + (
                    len(json.dumps(schema, separators=(",", ":")).encode("utf-8"))
                    if schema is not None
                    else 0
                )
                + 256
            ),
            output_limit=self._settings.max_output_tokens,
            local=True,
        )

    async def _generate(
        self,
        system_prompt: str,
        content: str,
        schema: dict[str, object] | None,
        output_limit: int,
    ) -> ProviderReply:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.timeout_seconds
        try:
            async with asyncio.timeout_at(deadline) as timer:
                reply = await self._request_reply(
                    system_prompt, content, schema, output_limit
                )
        except (TimeoutError, httpx.TimeoutException):
            raise OllamaUnavailable("timeout") from None
        except (
            httpx.HTTPError,
            httpx.StreamError,
            ValueError,
            RecursionError,
        ):
            raise OllamaUnavailable from None
        if timer.expired() or loop.time() >= deadline:
            raise OllamaUnavailable(
                "timeout",
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
            )
        return reply

    async def _request_reply(
        self,
        system_prompt: str,
        content: str,
        schema: dict[str, object] | None,
        output_limit: int,
    ) -> ProviderReply:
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
                "num_predict": output_limit,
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
        input_tokens = _token_count(result.get("prompt_eval_count"))
        output_tokens = _token_count(result.get("eval_count"))

        # Ollama marks token-limited replies done even when it cuts off the text.
        message = result.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        try:
            if (
                result.get("done_reason") != "length"
                and isinstance(text, str)
                and message.get("role") == "assistant"
                and len(text) <= CHAT_TEXT_MAX_LENGTH
                and text.strip()
            ):
                text.encode("utf-8")
                return ProviderReply(text, input_tokens, output_tokens)
        except UnicodeError:
            pass
        raise OllamaUnavailable(input_tokens=input_tokens, output_tokens=output_tokens)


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
