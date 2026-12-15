"""Groq Chat Completions adapter for the isolated synthetic evaluator."""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.chat_schemas import CHAT_TEXT_MAX_LENGTH
from app.inference import (
    InferenceCall,
    InferenceFailed,
    PricingProfile,
    ProviderReply,
    TokenCount,
    valid_token_count,
)
from app.provider_registry import ProviderProfile, ProviderSelectionError

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GroqModel = Literal["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
MAX_REQUEST_BYTES = 32 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
_API_KEY = re.compile(r"[!-~]{1,512}")


class GroqSettings(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True
    )

    model: GroqModel = "openai/gpt-oss-20b"
    enabled: bool = False
    max_output_tokens: int = Field(default=1024, ge=1, le=8192)
    timeout_seconds: float = Field(default=15.0, gt=0, le=120, allow_inf_nan=False)
    api_key: SecretStr | None = Field(default=None, exclude=True)

    @classmethod
    def from_env(cls) -> "GroqSettings":
        enabled = os.getenv("SAKHI_GROQ_ENABLED", "false")
        if enabled not in {"true", "false"}:
            raise ValueError("SAKHI_GROQ_ENABLED must be true or false.")
        key = os.getenv("GROQ_API_KEY") if enabled == "true" else None
        try:
            cap = int(os.getenv("SAKHI_GROQ_MAX_OUTPUT_TOKENS", "1024"))
            timeout = float(os.getenv("SAKHI_GROQ_TIMEOUT_SECONDS", "15"))
        except ValueError:
            raise ValueError("Invalid Groq output or timeout configuration.") from None
        return cls(
            model=os.getenv("SAKHI_GROQ_MODEL", "openai/gpt-oss-20b"),
            enabled=enabled == "true",
            max_output_tokens=cap,
            timeout_seconds=timeout,
            api_key=SecretStr(key) if key else None,
        )

    def profile(self, *, pricing: PricingProfile | None = None) -> ProviderProfile:
        return ProviderProfile(
            provider="groq",
            model=self.model,
            local=False,
            structured_output=True,
            output_limit=self.max_output_tokens,
            reports_usage=True,
            pricing=pricing,
            timeout_seconds=self.timeout_seconds,
            enabled=self.enabled,
        )


def _tokens(value: object) -> TokenCount | None:
    count = valid_token_count(value)
    return None if count is None else TokenCount(count)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON fields.")
    return fields


def _reject_nonfinite(_constant: str) -> None:
    raise ValueError("Non-finite JSON value.")


def _parse_reply(body: bytes, model: str) -> ProviderReply:
    result = json.loads(
        body.decode("utf-8"),
        object_pairs_hook=_unique_fields,
        parse_constant=_reject_nonfinite,
    )
    if (
        not isinstance(result, dict)
        or result.get("object") != "chat.completion"
        or result.get("model") != model
    ):
        raise InferenceFailed(retryable=False)
    usage = result.get("usage")
    input_tokens = (
        _tokens(usage.get("prompt_tokens")) if isinstance(usage, dict) else None
    )
    output_tokens = (
        _tokens(usage.get("completion_tokens")) if isinstance(usage, dict) else None
    )

    choices = result.get("choices")
    if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict):
        choice = choices[0]
        message = choice.get("message")
        index = choice.get("index")
        if (
            type(index) is int
            and index == 0
            and choice.get("finish_reason") == "stop"
            and isinstance(message, dict)
            and message.get("role") == "assistant"
            and all(
                message.get(field) is None
                for field in ("tool_calls", "function_call", "refusal")
            )
        ):
            content = message.get("content")
            if (
                isinstance(content, str)
                and content.strip()
                and len(content) <= CHAT_TEXT_MAX_LENGTH
            ):
                try:
                    content.encode("utf-8")
                except UnicodeError:
                    pass
                else:
                    return ProviderReply(content, input_tokens, output_tokens)

    raise InferenceFailed(
        input_tokens=input_tokens, output_tokens=output_tokens, retryable=False
    )


@dataclass(frozen=True, slots=True)
class _GroqProvider:
    _settings: GroqSettings
    _client: httpx.AsyncClient = field(repr=False)

    def prepare_json(
        self, system: str, content: str, schema: dict[str, object]
    ) -> InferenceCall:
        async def send(output_limit: int | None) -> ProviderReply:
            if (
                output_limit is None
                or not 1 <= output_limit <= self._settings.max_output_tokens
            ):
                raise InferenceFailed(retryable=False)
            return await self._generate(system, content, schema, output_limit)

        return InferenceCall(
            "groq",
            self._settings.model,
            send,
            output_limit=self._settings.max_output_tokens,
        )

    async def _generate(
        self, system: str, content: str, schema: dict[str, object], output_limit: int
    ) -> ProviderReply:
        deadline = asyncio.get_running_loop().time() + self._settings.timeout_seconds
        try:
            async with asyncio.timeout_at(deadline) as timer:
                reply = await self._request(system, content, schema, output_limit)
        except (TimeoutError, httpx.TimeoutException):
            raise InferenceFailed("timeout", retryable=False) from None
        except (
            httpx.HTTPError,
            httpx.StreamError,
            ValueError,
            RecursionError,
            TypeError,
        ):
            raise InferenceFailed(retryable=False) from None
        if timer.expired() or asyncio.get_running_loop().time() >= deadline:
            raise InferenceFailed(
                "timeout",
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
                retryable=False,
            )
        return reply

    async def _request(
        self, system: str, content: str, schema: dict[str, object], output_limit: int
    ) -> ProviderReply:
        payload = {
            "model": self._settings.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "stream": False,
            "max_completion_tokens": output_limit,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "sakhi_reply",
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(body) > MAX_REQUEST_BYTES:
            raise InferenceFailed(retryable=False)

        async with self._client.stream("POST", GROQ_ENDPOINT, content=body) as response:
            # Rate-limited and unavailable responses are accounted for with unknown usage.
            if not response.is_success:
                raise InferenceFailed(retryable=False)
            media_type = response.headers.get("content-type", "").split(";", 1)[0]
            encoding = response.headers.get("content-encoding", "identity")
            if (
                media_type.strip().lower() != "application/json"
                or encoding.lower() != "identity"
            ):
                raise InferenceFailed(retryable=False)
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise InferenceFailed(retryable=False)
                raw.extend(chunk)
        return _parse_reply(raw, self._settings.model)


@asynccontextmanager
async def open_groq_evaluation_provider(
    settings: GroqSettings, *, transport: httpx.MockTransport | None = None
) -> AsyncIterator[_GroqProvider]:
    # Sprint 3E exercises the hosted protocol without an external connection.
    if not settings.enabled or type(transport) is not httpx.MockTransport:
        raise ProviderSelectionError
    key = settings.api_key.get_secret_value() if settings.api_key is not None else ""
    if not _API_KEY.fullmatch(key):
        raise ProviderSelectionError

    async with httpx.AsyncClient(
        transport=transport,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(
            settings.timeout_seconds, connect=min(2, settings.timeout_seconds)
        ),
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Content-Type": "application/json",
        },
    ) as client:
        yield _GroqProvider(settings, client)
