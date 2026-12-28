"""Injectable synthetic-only composition of the completed AI experiments.

This module is deliberately not wired into the normal HTTP application. Its
interfaces are process-local test seams, not shared contracts or production
authorization mechanisms.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent_experiment import AgentResult, InitialObservation, SyntheticToolWorkflow
from app.agent_tools import ToolModel, ToolRegistry, ToolSpec
from app.analytics_tools import synthetic_analytics_registry
from app.conversational_memory import (
    AuthorizationDenied,
    ConversationContext,
    Identifier,
    MemoryRecord,
    render_untrusted_context,
)
from app.cycle_analytics import SyntheticHistory
from app.inference import InferenceBudget, InferenceCall, PricingProfile
from app.inference_metrics import InferenceMetrics
from app.monitoring import MonitoringRequest, MonitoringResult, monitor
from app.reminders import ReminderPlan, ReminderRequest, plan_reminder
from app.symptom_analytics import (
    SyntheticBleedingHistory,
    SyntheticSymptomHistory,
)
from app.symptom_analytics_tools import (
    synthetic_bleeding_analytics_registry,
    synthetic_symptom_analytics_registry,
)

Capability = Literal["context", "memory"]


class SyntheticPrincipal(ToolModel):
    """Test-only principal supplied by trusted harness code, never the model."""

    owner_id: Identifier
    conversation_id: Identifier


class SyntheticConsentLease(ToolModel):
    owner_id: Identifier
    conversation_id: Identifier
    revision: Annotated[int, Field(strict=True, ge=1)]
    capabilities: tuple[Capability, ...]

    @model_validator(mode="after")
    def unique_capabilities(self) -> SyntheticConsentLease:
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("Consent capabilities must be unique.")
        return self


class ConsentState(Protocol):
    async def acquire(
        self, principal: SyntheticPrincipal
    ) -> SyntheticConsentLease | None: ...

    async def is_current(self, lease: SyntheticConsentLease) -> bool: ...


class SyntheticAuthorizedContext(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    source: Literal["synthetic_fixture"] = "synthetic_fixture"
    cycles: SyntheticHistory | None = None
    symptoms: SyntheticSymptomHistory | None = None
    bleeding: SyntheticBleedingHistory | None = None
    monitoring: MonitoringRequest | None = None
    reminder: ReminderRequest | None = None
    now_utc: datetime | None = None

    @model_validator(mode="after")
    def reminder_clock_is_trusted(self) -> SyntheticAuthorizedContext:
        if self.reminder is not None and (
            self.now_utc is None
            or self.now_utc.tzinfo is None
            or self.now_utc.utcoffset() is None
        ):
            raise ValueError("Synthetic reminder planning requires an aware clock.")
        return self


class AuthorizedContext(Protocol):
    async def load(
        self,
        principal: SyntheticPrincipal,
        lease: SyntheticConsentLease,
    ) -> SyntheticAuthorizedContext | None: ...


class MemoryRead(ToolModel):
    context: ConversationContext
    records: tuple[MemoryRecord, ...] = ()

    @model_validator(mode="after")
    def one_conversation_only(self) -> MemoryRead:
        scope = (self.context.owner_id, self.context.conversation_id)
        if any((item.owner_id, item.conversation_id) != scope for item in self.records):
            raise ValueError("Memory results crossed their owner or conversation.")
        return self


class MemoryRetrieval(Protocol):
    async def retrieve(
        self,
        principal: SyntheticPrincipal,
        lease: SyntheticConsentLease,
        query: str,
    ) -> MemoryRead: ...


class ProviderInference(Protocol):
    """Injected JSON inference seam already used by the typed agent workflow."""

    def prepare(
        self, system: str, content: str, schema: dict[str, object]
    ) -> InferenceCall: ...


class GovernedRetrieval(Protocol):
    def registry(self) -> ToolRegistry: ...


class _EmptyArguments(ToolModel):
    pass


def _monitoring_registry(request: MonitoringRequest) -> ToolRegistry:
    fixture = MonitoringRequest.model_validate(request)

    async def run(_arguments: _EmptyArguments) -> MonitoringResult:
        return monitor(fixture)

    def render(payload: dict[str, object]) -> str:
        result = MonitoringResult.model_validate_json(json.dumps(payload))
        findings = "; ".join(item.explanation for item in result.findings)
        if not findings:
            findings = "No descriptive comparison is available from these entries."
        return f"Synthetic monitoring, recorded observations only: {findings}"

    return ToolRegistry(
        (
            ToolSpec(
                "monitoring_summary",
                "Describe only deterministic relative changes and unknown coverage in the supplied synthetic history.",
                _EmptyArguments,
                MonitoringResult,
                run,
                final_renderer=render,
            ),
        )
    )


def _reminder_registry(request: ReminderRequest, now_utc: datetime) -> ToolRegistry:
    fixture = ReminderRequest.model_validate(request)
    trusted_now = now_utc.astimezone(UTC)

    async def plan(_arguments: _EmptyArguments) -> ReminderPlan:
        return plan_reminder(fixture, now_utc=trusted_now)

    def render(payload: dict[str, object]) -> str:
        result = ReminderPlan.model_validate_json(json.dumps(payload))
        return (
            "Synthetic reminder plan only; no notification is sent. "
            f"Status: {result.status}; reason: {result.reason}."
        )

    return ToolRegistry(
        (
            ToolSpec(
                "reminder_plan",
                "Plan a synthetic reminder with the supplied opt-in and quiet-hour fixture. Never deliver it.",
                _EmptyArguments,
                ReminderPlan,
                plan,
                final_renderer=render,
            ),
        )
    )


class SyntheticOrchestrator:
    """Compose existing safety, tool, memory, RAG and inference components.

    There are intentionally no write or notification-delivery dependencies.
    """

    def __init__(
        self,
        *,
        provider: ProviderInference,
        consent: ConsentState,
        context: AuthorizedContext,
        memory: MemoryRetrieval,
        governed_retrieval: GovernedRetrieval,
        enabled_tools: frozenset[str] | None = None,
        budget: InferenceBudget | None = None,
        prices: tuple[PricingProfile, ...] = (),
        metrics: InferenceMetrics | None = None,
    ) -> None:
        self._provider = provider
        self._consent = consent
        self._context = context
        self._memory = memory
        self._governed_retrieval = governed_retrieval
        self._enabled_tools = enabled_tools
        self._budget = (
            budget
            if budget is not None
            else InferenceBudget(
                max_calls=5,
                max_input_tokens=3072,
                max_output_tokens=1024,
                max_total_tokens=4096,
                max_duration_seconds=2.0,
            )
        )
        self._prices = prices
        self.metrics = metrics

    async def invoke(self, principal: SyntheticPrincipal, content: str) -> AgentResult:
        """Run current-input policy before consent, context, memory, or tools."""
        principal = SyntheticPrincipal.model_validate(principal)
        # Reuse the existing bounded chat input validator before any adapter call.
        from app.chat_schemas import ChatInput
        from app.graph_experiment import (
            EDUCATION_REPLY,
            GREETING_REPLY,
            RESTRICTED_REPLY,
            URGENT_REPLY,
            _input_policy,
        )

        message = ChatInput(content=content)
        route = (await _input_policy({"content": message.content}))["route"]
        if route != "general":
            return {
                "route": route,
                "reply": {
                    "urgent": URGENT_REPLY,
                    "restricted": RESTRICTED_REPLY,
                    "greeting": GREETING_REPLY,
                    "education": EDUCATION_REPLY,
                }[route],
            }

        try:
            lease = await self._consent.acquire(principal)
            if lease is not None:
                lease = SyntheticConsentLease.model_validate(lease)
        except Exception:  # noqa: BLE001 -- Consent adapter details stay private.
            return self._fallback("authorization_unavailable")
        if lease is not None and (
            lease.owner_id != principal.owner_id
            or lease.conversation_id != principal.conversation_id
        ):
            return self._fallback("authorization_denied")

        initial: list[InitialObservation] = []
        registries: list[ToolRegistry] = []
        if lease is not None and "context" in lease.capabilities:
            try:
                context = await self._context.load(principal, lease)
                if context is not None:
                    context = SyntheticAuthorizedContext.model_validate(context)
                    if context.cycles is not None:
                        registries.append(synthetic_analytics_registry(context.cycles))
                    if context.symptoms is not None:
                        registries.append(
                            synthetic_symptom_analytics_registry(context.symptoms)
                        )
                    if context.bleeding is not None:
                        registries.append(
                            synthetic_bleeding_analytics_registry(context.bleeding)
                        )
                    if context.monitoring is not None:
                        registries.append(_monitoring_registry(context.monitoring))
                    if context.reminder is not None:
                        assert context.now_utc is not None
                        registries.append(
                            _reminder_registry(context.reminder, context.now_utc)
                        )
            except Exception:  # noqa: BLE001 -- Context adapter details stay private.
                return self._fallback("context_unavailable")

        if lease is not None and "memory" in lease.capabilities:
            try:
                memory = MemoryRead.model_validate(
                    await self._memory.retrieve(principal, lease, message.content)
                )
                if (
                    memory.context.owner_id != principal.owner_id
                    or memory.context.conversation_id != principal.conversation_id
                ):
                    raise AuthorizationDenied("Memory scope mismatch.")
                rendered = render_untrusted_context(memory.context, memory.records)
                if rendered and len(rendered) + len(message.content) <= 4000:
                    initial.append(
                        InitialObservation(
                            source="conversation_memory", content=rendered
                        )
                    )
            except Exception:  # noqa: BLE001 -- Memory adapter details stay private.
                return self._fallback("memory_unavailable")

        if lease is not None:
            try:
                if not await self._consent.is_current(lease):
                    return self._fallback("authorization_denied")
            except Exception:  # noqa: BLE001 -- Consent adapter details stay private.
                return self._fallback("authorization_unavailable")

        async def authorization_check() -> bool:
            if lease is None:
                return True
            try:
                return await self._consent.is_current(lease)
            except Exception:  # noqa: BLE001 -- Fail closed at every yield point.
                return False

        try:
            registries.append(self._governed_retrieval.registry())
            registry = (
                ToolRegistry.combine(*registries) if registries else ToolRegistry(())
            )
            allowed = registry.names
            if self._enabled_tools is not None:
                allowed = allowed & self._enabled_tools
            workflow = SyntheticToolWorkflow(
                self._provider.prepare,
                registry=registry,
                allowed_tools=allowed,
                budget=self._budget,
                prices=self._prices,
                metrics=self.metrics,
                authorization_check=authorization_check if lease is not None else None,
            )
            result = await workflow.ainvoke(
                message.content, initial_observations=tuple(initial)
            )
        except Exception:  # noqa: BLE001 -- Orchestration failures are scrubbed.
            return self._fallback("orchestration_failed")
        if lease is not None and not await authorization_check():
            return self._fallback("authorization_denied")
        return result

    @staticmethod
    def _fallback(reason: str) -> AgentResult:
        from app.graph_experiment import FALLBACK_REPLY

        return {"route": "general", "reply": FALLBACK_REPLY, "failure": reason}


__all__ = [
    "AuthorizedContext",
    "ConsentState",
    "GovernedRetrieval",
    "MemoryRetrieval",
    "ProviderInference",
    "SyntheticAuthorizedContext",
    "SyntheticConsentLease",
    "SyntheticOrchestrator",
    "SyntheticPrincipal",
]
