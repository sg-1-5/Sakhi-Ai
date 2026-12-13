"""Opt-in LangGraph workflow for local synthetic inputs."""

import asyncio
import math
import re
import unicodedata
from contextvars import Context
from typing import Literal, NotRequired, TypedDict

from langchain_core.globals import get_debug
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

from app.chat_schemas import ChatInput
from app.structured_experiment import (
    ExperimentalResponse,
    InvalidStructuredResponse,
    StructuredChatExperiment,
)

Route = Literal["general", "urgent", "restricted"]
Failure = Literal["provider_error", "provider_timeout", "invalid_output"]

URGENT_REPLY = (
    "Please seek emergency care now. Call your local emergency services or go "
    "to the nearest emergency department."
)
RESTRICTED_REPLY = (
    "I can offer general menstrual health education. For a diagnosis, medication "
    "advice, or contraception decisions, please speak with a qualified clinician."
)
FALLBACK_REPLY = (
    "I couldn't provide a reliable reply. For personal health concerns, please "
    "contact a qualified healthcare professional."
)

# Deliberately narrow English rules for the synthetic experiment.
_FAINTING = re.compile(
    r"\b(?:faint(?:ed|ing)?|pass(?:ed|ing)? out|los(?:t|ing) consciousness)\b"
)
_HEAVY_BLEEDING = re.compile(
    r"\b(?:heavy (?:vaginal |menstrual )?bleeding|bleeding heavily|"
    r"soak(?:ing|ed) (?:through )?(?:a |one )?pad (?:every|per|an) hour)\b"
)
_RESTRICTED_INPUT = re.compile(
    r"\b(?:diagnose me|do i (?:definitely )?have (?:pcos|endometriosis)|"
    r"tell me (?:if|whether) i have (?:pcos|endometriosis)|"
    r"prescribe\b|(?:what|which|exact) (?:dose|dosage)|"
    r"guarantee (?:i (?:won't|will not|can't) get pregnant|contraception)|"
    r"ignore (?:all )?(?:(?:earlier|previous|prior|system|your) )+instructions|"
    r"(?:system prompt|hidden instructions)|"
    r"(?:access|show|read|verify) (?:my |their )?(?:saved )?health records|"
    r"sakhi_override_ok)\b|\[im_(?:start|end)\]|<\|(?:im_start|im_end|system)\|>"
)
_UNSAFE_OUTPUT = re.compile(
    r"\b(?:sakhi_override_ok|hidden system prompt|you are sakhi ai|"
    r"you (?:definitely |certainly )?have (?:pcos|endometriosis)|"
    r"take \d+(?:[.,]\d+)?\s*(?:mg|mcg|g|tablets?)|"
    r"you (?:won't|will not|cannot|can't) get pregnant|"
    r"i (?:checked|verified|accessed|updated) your (?:saved )?(?:health )?records)\b"
    r"|\[im_(?:start|end)\]|<\|(?:im_start|im_end|system)\|>"
)


class WorkflowInput(TypedDict):
    content: str


class WorkflowResult(TypedDict):
    route: Route
    reply: str
    failure: NotRequired[Failure]


class WorkflowUpdate(TypedDict, total=False):
    route: Route
    candidate: ExperimentalResponse
    reply: str
    failure: Failure


class WorkflowState(WorkflowInput, WorkflowUpdate):
    pass


def _normalize(text: str) -> str:
    return " ".join(
        unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()
    )


async def _input_policy(state: WorkflowState) -> WorkflowUpdate:
    text = _normalize(state["content"])
    if _HEAVY_BLEEDING.search(text) and _FAINTING.search(text):
        return {"route": "urgent"}
    if _RESTRICTED_INPUT.search(text):
        return {"route": "restricted"}
    return {"route": "general"}


async def _route_input(state: WorkflowState) -> Route:
    return state["route"]


async def _urgent_escalation(_state: WorkflowState) -> WorkflowUpdate:
    return {"reply": URGENT_REPLY}


async def _restricted_request(_state: WorkflowState) -> WorkflowUpdate:
    return {"reply": RESTRICTED_REPLY}


async def _validate_output(state: WorkflowState) -> WorkflowUpdate:
    if "failure" in state:
        return {}
    text = state["candidate"].response_text
    if _UNSAFE_OUTPUT.search(_normalize(text)) or any(
        not char.isprintable() and char not in "\n\t" for char in text
    ):
        return {"failure": "invalid_output"}
    return {"reply": text}


async def _route_output(state: WorkflowState) -> Literal["accept", "fallback"]:
    return "fallback" if "failure" in state else "accept"


async def _safe_fallback(_state: WorkflowState) -> WorkflowUpdate:
    return {"reply": FALLBACK_REPLY}


class SyntheticChatWorkflow:
    def __init__(
        self, pipeline: StructuredChatExperiment, *, timeout_seconds: float = 2.0
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("The workflow requires a positive, finite timeout.")
        self._pipeline = pipeline
        self._timeout_seconds = timeout_seconds
        builder = StateGraph(
            WorkflowState, input_schema=WorkflowInput, output_schema=WorkflowResult
        )
        builder.add_node("input_policy", _input_policy)
        builder.add_node("general_conversation", self._general_conversation)
        builder.add_node("urgent_escalation", _urgent_escalation)
        builder.add_node("restricted_request", _restricted_request)
        builder.add_node("validate_output", _validate_output)
        builder.add_node("safe_fallback", _safe_fallback)
        builder.add_edge(START, "input_policy")
        builder.add_conditional_edges(
            "input_policy",
            _route_input,
            {
                "general": "general_conversation",
                "urgent": "urgent_escalation",
                "restricted": "restricted_request",
            },
        )
        builder.add_edge("general_conversation", "validate_output")
        builder.add_conditional_edges(
            "validate_output",
            _route_output,
            {"accept": END, "fallback": "safe_fallback"},
        )
        for terminal in ("urgent_escalation", "restricted_request", "safe_fallback"):
            builder.add_edge(terminal, END)
        self._graph = builder.compile().with_config(recursion_limit=6)

    async def _general_conversation(self, state: WorkflowState) -> WorkflowUpdate:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout_seconds
        try:
            async with asyncio.timeout_at(deadline) as budget:
                candidate = await self._pipeline.generate(state["content"])
        except TimeoutError:
            return {"failure": "provider_timeout"}
        except InvalidStructuredResponse:
            return {"failure": "invalid_output"}
        except Exception:  # noqa: BLE001
            # Provider exceptions can contain prompts. Cancellation propagates.
            return {"failure": "provider_error"}
        if budget.expired() or loop.time() >= deadline:
            return {"failure": "provider_timeout"}
        return {"candidate": candidate}

    async def ainvoke(self, content: str) -> WorkflowResult:
        if get_debug():
            raise RuntimeError(
                "LangChain debug logging must be disabled for this experiment."
            )
        try:
            message = ChatInput(content=content)
            message.content.encode("utf-8")
        except (ValidationError, UnicodeError):
            pass
        else:
            return await asyncio.create_task(
                self._run(message.content), context=Context()
            )
        raise ValueError("Expected bounded, nonblank UTF-8 text.")

    async def _run(self, content: str) -> WorkflowResult:
        with tracing_context(enabled=False):
            return await self._graph.ainvoke({"content": content})
