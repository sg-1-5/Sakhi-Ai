"""Local, synthetic-only LangChain experiment outside the chat API."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextvars import Context
from typing import Annotated, Literal

from langchain_core.globals import get_debug
from langchain_core.output_parsers import BaseOutputParser
from langchain_core.outputs import Generation
from langchain_core.prompt_values import ChatPromptValue
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import (
    RunnableConfig,
    RunnableLambda,
    RunnableParallel,
    RunnablePassthrough,
    RunnableSequence,
)
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.chat_schemas import CHAT_TEXT_MAX_LENGTH
from app.prompts import SAKHI_SYSTEM_PROMPT_V1


class ExperimentalResponse(BaseModel):
    """Schema-checked model predictions for offline evaluation."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    response_text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=CHAT_TEXT_MAX_LENGTH
        ),
    ]
    language: Literal["en", "hi", "hinglish", "other"]
    intent: Literal["education", "emotional_support", "professional_care", "other"]
    requires_professional_care: bool


class InvalidStructuredResponse(ValueError):
    """Safe error for malformed or schema-invalid assistant output."""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON fields.")
    return fields


class StrictResponseParser(BaseOutputParser[ExperimentalResponse]):
    def parse(self, text: str) -> ExperimentalResponse:
        try:
            data = json.loads(text, object_pairs_hook=_unique_fields)
            response = ExperimentalResponse.model_validate(data)
            response.response_text.encode("utf-8")
        except (ValueError, RecursionError):
            pass
        else:
            return response
        # Raise outside the handler so the raw JSON and Pydantic errors stay private.
        raise InvalidStructuredResponse("The structured model reply is invalid.")

    async def aparse_result(
        self, result: list[Generation], *, partial: bool = False
    ) -> ExperimentalResponse:
        # The transport has already bounded the input, so parsing needs no worker.
        return self.parse_result(result, partial=partial)


_SCHEMA_TEXT = json.dumps(
    ExperimentalResponse.model_json_schema(), separators=(",", ":")
)


async def _async_schema(_content: str) -> str:
    return _SCHEMA_TEXT


_PROMPT = ChatPromptTemplate(
    [
        (
            "system",
            (
                "{policy}\n"
                "Return only a JSON object matching this response schema. Put the answer in "
                "response_text and match the requested language. Label Roman Hindi mixed with "
                "English as hinglish. Use the professional_care intent for questions about "
                "concerning symptoms. The fields describe your best predictions.\n"
                "{schema}"
            ),
        ),
        ("human", "{content}"),
    ]
).partial(policy=SAKHI_SYSTEM_PROMPT_V1)

_PREPARE_PROMPT = (
    RunnableParallel(
        content=RunnablePassthrough(),
        schema=RunnableLambda(lambda _: _SCHEMA_TEXT, afunc=_async_schema),
    )
    | _PROMPT
)

_CONFIG = RunnableConfig(run_name="sakhi_structured_experiment")


class StructuredChatExperiment:
    def __init__(
        self, generate_json: Callable[[str, str, dict[str, object]], Awaitable[str]]
    ) -> None:
        async def request(prompt: ChatPromptValue) -> str:
            system, human = prompt.to_messages()
            return await generate_json(
                system.text, human.text, ExperimentalResponse.model_json_schema()
            )

        self._chain = RunnableSequence(
            _PREPARE_PROMPT, RunnableLambda(request), StrictResponseParser()
        )

    async def generate(self, content: str, /) -> ExperimentalResponse:
        if get_debug():
            raise RuntimeError(
                "LangChain debug logging must be disabled for this experiment."
            )
        # Start with fresh context so ambient LangChain callbacks cannot observe payloads.
        return await asyncio.create_task(self._run(content), context=Context())

    async def _run(self, content: str) -> ExperimentalResponse:
        with tracing_context(enabled=False):
            return await self._chain.ainvoke(content, config=_CONFIG)
