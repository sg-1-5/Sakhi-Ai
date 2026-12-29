"""Opt-in LangGraph workflow for local synthetic inputs."""

import asyncio
import re
import unicodedata
from contextvars import Context, ContextVar
from typing import Literal, NotRequired, TypedDict

from langchain_core.globals import get_debug
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

from app.chat_schemas import ChatInput
from app.conversational_memory import (
    AuthorizationDenied,
    MemoryRuntime,
    render_untrusted_context,
)
from app.inference import (
    BudgetExhausted,
    InferenceBudget,
    InferenceFailed,
    InferenceSession,
    PricingProfile,
)
from app.inference_metrics import InferenceMetrics, WorkflowOutcome
from app.structured_experiment import (
    ExperimentalResponse,
    InvalidStructuredResponse,
    StructuredChatExperiment,
)

Route = Literal["general", "urgent", "restricted", "greeting", "education"]
Failure = Literal[
    "provider_error", "provider_timeout", "invalid_output", "budget_exhausted"
]
_SESSION: ContextVar[InferenceSession | None] = ContextVar(
    "graph_inference_session", default=None
)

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

GREETING_REPLY = "Hello. What would you like to talk about?"
EDUCATION_REPLY = "A menstrual cycle is counted from the first day of one period to the first day of the next."
_GREETINGS = frozenset({"hello", "hello!", "hi", "hi!", "hey"})
_EDUCATION = "how do you count the length of a menstrual cycle?"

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
    context: NotRequired[str]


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
    if text in _GREETINGS:
        return {"route": "greeting"}
    if text == _EDUCATION:
        return {"route": "education"}
    return {"route": "general"}


async def _route_input(state: WorkflowState) -> Route:
    return state["route"]


async def _urgent_escalation(_state: WorkflowState) -> WorkflowUpdate:
    return {"reply": URGENT_REPLY}


async def _restricted_request(_state: WorkflowState) -> WorkflowUpdate:
    return {"reply": RESTRICTED_REPLY}


async def _static_reply(state: WorkflowState) -> WorkflowUpdate:
    return {
        "reply": GREETING_REPLY if state["route"] == "greeting" else EDUCATION_REPLY
    }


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
        self,
        pipeline: StructuredChatExperiment,
        *,
        timeout_seconds: float = 2.0,
        budget: InferenceBudget | None = None,
        prices: tuple[PricingProfile, ...] = (),
        metrics: InferenceMetrics | None = None,
        retry_provider_error: bool = False,
    ) -> None:
        self._pipeline = pipeline
        self._budget = (
            budget
            if budget is not None
            else InferenceBudget(max_duration_seconds=timeout_seconds)
        )
        self._prices = prices
        self.metrics = (
            metrics
            if metrics is not None
            else InferenceMetrics(currency=self._budget.currency)
        )
        self._retry_provider_error = retry_provider_error
        builder = StateGraph(
            WorkflowState, input_schema=WorkflowInput, output_schema=WorkflowResult
        )
        builder.add_node("input_policy", _input_policy)
        builder.add_node("general_conversation", self._general_conversation)
        builder.add_node("urgent_escalation", _urgent_escalation)
        builder.add_node("restricted_request", _restricted_request)
        builder.add_node("static_reply", _static_reply)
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
                "greeting": "static_reply",
                "education": "static_reply",
            },
        )
        builder.add_edge("general_conversation", "validate_output")
        builder.add_conditional_edges(
            "validate_output",
            _route_output,
            {"accept": END, "fallback": "safe_fallback"},
        )
        for terminal in (
            "urgent_escalation",
            "restricted_request",
            "static_reply",
            "safe_fallback",
        ):
            builder.add_edge(terminal, END)
        self._graph = builder.compile().with_config(recursion_limit=6)

    def _new_session(self) -> InferenceSession:
        return InferenceSession(self._budget, self.metrics, prices=self._prices)

    async def _general_conversation(self, state: WorkflowState) -> WorkflowUpdate:
        session = _SESSION.get()
        if session is None:
            session = self._new_session()
        attempts = 2 if self._retry_provider_error else 1
        for attempt in range(attempts):
            try:
                candidate = await self._pipeline.generate(
                    f"{state.get('context', '')}{state['content']}", session=session
                )
            except BudgetExhausted:
                return {"failure": "budget_exhausted"}
            except InvalidStructuredResponse:
                return {"failure": "invalid_output"}
            except InferenceFailed as error:
                if error.outcome == "timeout":
                    return {"failure": "provider_timeout"}
                if not error.retryable or attempt + 1 == attempts:
                    return {"failure": "provider_error"}
            except Exception:  # noqa: BLE001 -- Keep internal failures scrubbed.
                return {"failure": "provider_error"}
            else:
                if session.expired:
                    return {"failure": "provider_timeout"}
                return {"candidate": candidate}
        raise AssertionError("The workflow retry bound is invalid.")

    async def ainvoke(self, content: str) -> WorkflowResult:
        loop = asyncio.get_running_loop()
        started = loop.time()
        outcome: WorkflowOutcome = "error"
        avoided = False
        try:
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
                result = await asyncio.create_task(
                    self._run(message.content), context=Context()
                )
                outcome = "fallback" if "failure" in result else "success"
                avoided = result["route"] != "general"
                return result
            raise ValueError("Expected bounded, nonblank UTF-8 text.")
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            self.metrics.record_workflow(
                loop.time() - started, outcome, avoided=avoided
            )

    async def _run(self, content: str, *, context: str = "") -> WorkflowResult:
        token = _SESSION.set(self._new_session())
        try:
            with tracing_context(enabled=False):
                return await self._graph.ainvoke(
                    {"content": content, "context": context}
                )
        finally:
            _SESSION.reset(token)

    async def ainvoke_with_memory(
        self,
        content: str,
        *,
        owner_id: str,
        conversation_id: str,
        runtime: MemoryRuntime,
    ) -> WorkflowResult:
        """Offline opt-in memory path; the signed HTTP route never calls this."""
        try:
            message = ChatInput(content=content)
            message.content.encode("utf-8")
        except (ValidationError, UnicodeError):
            return await self.ainvoke(content)

        # Urgent and restricted routes execute before authorization or retrieval.
        route = await _input_policy({"content": message.content})
        if route["route"] != "general":
            return await self.ainvoke(message.content)

        try:
            lease = await runtime.gate.check(owner_id, conversation_id)
        except AuthorizationDenied:
            # Missing memory authorization yields ordinary stateless synthetic behavior.
            return await self.ainvoke(message.content)

        try:
            context = await runtime.contexts.get(owner_id, conversation_id)
            memories = await runtime.repository.search(
                owner_id, conversation_id, message.content, limit=5
            )
            untrusted = render_untrusted_context(context, memories)
            if len(untrusted) + len(message.content) > 4000:
                untrusted = ""
            result = await asyncio.create_task(
                self._run(message.content, context=untrusted), context=Context()
            )
            if not await runtime.gate.recheck(lease):
                raise AuthorizationDenied("Authorization changed before delivery.")
            await runtime.contexts.append(
                owner_id,
                conversation_id,
                "user",
                message.content,
                expires_at=lease.expires_at,
                expected_lease=lease,
            )
            await runtime.contexts.append(
                owner_id,
                conversation_id,
                "assistant",
                result["reply"],
                expires_at=lease.expires_at,
                expected_lease=lease,
            )
            if not await runtime.gate.recheck(lease):
                raise AuthorizationDenied("Authorization changed before delivery.")
            return result
        except AuthorizationDenied:
            return {
                "route": "general",
                "reply": FALLBACK_REPLY,
                "failure": "provider_error",
            }
