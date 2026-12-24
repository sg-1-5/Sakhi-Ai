import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta

from app.agent_tools import ToolRegistry, ToolSpec
from app.conversational_memory import ContextMessage, ConversationContext
from app.cycle_analytics import Observation, SyntheticHistory
from app.graph_experiment import FALLBACK_REPLY, URGENT_REPLY
from app.inference import InferenceBudget, InferenceCall, ProviderReply, TokenCount
from app.medical_knowledge import (
    DeterministicHashEmbedding,
    InMemoryKnowledgeIndex,
    ingest_document,
)
from app.monitoring import CycleRecord, MonitoringRequest
from app.orchestration import (
    SyntheticAuthorizedContext,
    SyntheticConsentLease,
    SyntheticOrchestrator,
    SyntheticPrincipal,
)
from app.rag_fixtures import synthetic_documents
from app.rag_tools import RAGEvidence, synthetic_rag_registry
from app.reminders import ReminderRequest
from app.symptom_analytics import SymptomObservation, SyntheticSymptomHistory


def final(text="A general synthetic explanation."):
    return {
        "kind": "final",
        "answer": {
            "response_text": text,
            "language": "en",
            "intent": "education",
            "requires_professional_care": False,
        },
    }


def tool(name, **arguments):
    return {"kind": "tool", "name": name, "arguments": arguments}


class ScriptedProvider:
    def __init__(self, *responses, after_send=None):
        self.responses = list(responses)
        self.requests = []
        self.calls = 0
        self.after_send = after_send

    def prepare(self, system, content, _schema):
        async def send(_limit):
            self.calls += 1
            self.requests.append((system, json.loads(content)))
            if self.after_send:
                result = self.after_send()
                if asyncio.iscoroutine(result):
                    await result
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            if callable(response):
                response = await response()
            return ProviderReply(
                response if isinstance(response, str) else json.dumps(response),
                TokenCount(8),
                TokenCount(4),
            )

        return InferenceCall("mock", "orchestration-test", send, 1000, 128, local=True)


class Consent:
    def __init__(self, capabilities=("context", "memory")):
        self.lease = SyntheticConsentLease(
            owner_id="synthetic-owner",
            conversation_id="synthetic-conversation-a",
            revision=1,
            capabilities=capabilities,
        )
        self.current = True
        self.checks = 0

    async def acquire(self, principal):
        return self.lease.model_copy(
            update={
                "owner_id": principal.owner_id,
                "conversation_id": principal.conversation_id,
            }
        )

    async def is_current(self, _lease):
        self.checks += 1
        return self.current


class Context:
    def __init__(self, value=None):
        self.value = value
        self.calls = []

    async def load(self, principal, _lease):
        self.calls.append((principal.owner_id, principal.conversation_id))
        return self.value


class Memory:
    def __init__(self, content=""):
        self.content = content
        self.calls = []
        self.writes = 0

    async def retrieve(self, principal, _lease, _query):
        self.calls.append((principal.owner_id, principal.conversation_id))
        now = datetime.now(UTC)
        messages = (
            ()
            if not self.content
            else (
                ContextMessage(
                    owner_id=principal.owner_id,
                    conversation_id=principal.conversation_id,
                    sequence=0,
                    role="user",
                    content=self.content,
                    created_at=now,
                    expires_at=now + timedelta(hours=1),
                ),
            )
        )
        return {
            "context": ConversationContext(
                owner_id=principal.owner_id,
                conversation_id=principal.conversation_id,
                messages=messages,
            )
        }


class Knowledge:
    def __init__(self, registry=None):
        self.value = registry or ToolRegistry(())

    def registry(self):
        return self.value


def orchestrator(
    provider,
    *,
    consent=None,
    context=None,
    memory=None,
    knowledge=None,
    enabled_tools=None,
    budget=None,
):
    return SyntheticOrchestrator(
        provider=provider,
        consent=consent or Consent(),
        context=context or Context(),
        memory=memory or Memory(),
        governed_retrieval=knowledge or Knowledge(),
        enabled_tools=enabled_tools,
        budget=budget or InferenceBudget(max_calls=5, max_duration_seconds=2.0),
    )


def principal(conversation="synthetic-conversation-a"):
    return SyntheticPrincipal(owner_id="synthetic-owner", conversation_id=conversation)


def _rag_registry():
    documents, approvals = synthetic_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )
    return synthetic_rag_registry(
        InMemoryKnowledgeIndex(chunks, DeterministicHashEmbedding()),
        source_registry=approvals,
    )


def test_current_urgent_message_precedes_all_injected_dependencies():
    provider = ScriptedProvider()
    consent = Consent()
    context = Context(SyntheticAuthorizedContext())
    memory = Memory("historical context")
    app = orchestrator(provider, consent=consent, context=context, memory=memory)

    result = asyncio.run(app.invoke(principal(), "I am bleeding heavily and fainted"))

    assert result == {"route": "urgent", "reply": URGENT_REPLY}
    assert provider.calls == consent.checks == 0
    assert context.calls == memory.calls == []


def test_urgent_text_in_memory_cannot_change_current_message_route():
    provider = ScriptedProvider(final())
    memory = Memory("I fainted during heavy bleeding last week.")
    app = orchestrator(provider, memory=memory)

    result = asyncio.run(app.invoke(principal(), "Can you explain cycle tracking?"))

    assert result["route"] == "general"
    assert provider.calls == 1
    assert (
        "I fainted during heavy bleeding last week"
        in provider.requests[0][1]["observations"][0]["content"]
    )


def test_memory_reads_are_conversation_scoped_and_never_written():
    provider = ScriptedProvider(final(), final())
    memory = Memory("only this conversation")
    app = orchestrator(provider, memory=memory)

    asyncio.run(app.invoke(principal("synthetic-conversation-a"), "General question"))
    asyncio.run(app.invoke(principal("synthetic-conversation-b"), "General question"))

    assert memory.calls == [
        ("synthetic-owner", "synthetic-conversation-a"),
        ("synthetic-owner", "synthetic-conversation-b"),
    ]
    assert memory.writes == 0


def test_cross_conversation_memory_response_is_rejected():
    class CrossConversationMemory:
        async def retrieve(self, _principal, _lease, _query):
            return {
                "context": ConversationContext(
                    owner_id="synthetic-owner",
                    conversation_id="synthetic-other-conversation",
                )
            }

    provider = ScriptedProvider(final())
    app = orchestrator(provider, memory=CrossConversationMemory())

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert result["reply"] == FALLBACK_REPLY
    assert result["failure"] == "memory_unavailable"
    assert provider.calls == 0


def test_consent_withdrawal_during_provider_call_blocks_delivery():
    consent = Consent()

    def withdraw():
        consent.current = False

    provider = ScriptedProvider(final(), after_send=withdraw)
    context = Context(SyntheticAuthorizedContext())
    app = orchestrator(provider, consent=consent, context=context)

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert result["reply"] == FALLBACK_REPLY
    assert result["failure"] == "authorization_denied"
    assert provider.calls == 1


def test_missing_history_does_not_register_or_invent_cycle_tool():
    provider = ScriptedProvider(tool("cycle_analytics"), final())
    context = Context(SyntheticAuthorizedContext())
    app = orchestrator(provider, context=context)

    result = asyncio.run(app.invoke(principal(), "Describe my cycle history"))

    assert result["failure"] == "unknown_tool"
    assert provider.requests[0][0].endswith("Available tools:\n[]")


def test_disabled_cycle_tool_is_not_executable_even_with_fixture_history():
    provider = ScriptedProvider(tool("cycle_analytics"))
    fixture = SyntheticHistory(
        as_of=date(2026, 4, 1),
        periods=(Observation(start=date(2026, 1, 1), end=None),),
    )
    app = orchestrator(
        provider,
        context=Context(SyntheticAuthorizedContext(cycles=fixture)),
        enabled_tools=frozenset(),
    )

    result = asyncio.run(app.invoke(principal(), "Describe my cycle history"))

    assert result["failure"] == "tool_denied"
    assert provider.requests[0][0].endswith("Available tools:\n[]")


def test_governed_retrieval_abstains_when_evidence_is_insufficient():
    provider = ScriptedProvider(
        tool("medical_knowledge_search", query="unrelated telescope engineering"),
        final(),
    )
    app = orchestrator(provider, knowledge=Knowledge(_rag_registry()))

    result = asyncio.run(
        app.invoke(principal(), "General question about unrelated topic")
    )

    assert "don't have enough approved educational evidence" in result["reply"]
    assert provider.calls == 2


def test_cycle_and_symptom_analytics_use_bound_fixture_tools():
    cycle = SyntheticHistory(
        as_of=date(2026, 4, 1),
        periods=(
            Observation(start=date(2026, 1, 1), end=date(2026, 1, 5)),
            Observation(start=date(2026, 1, 29), end=date(2026, 2, 2)),
        ),
    )
    symptoms = SyntheticSymptomHistory(
        observations=(
            SymptomObservation(day=date(2026, 1, 2), kind="cramps", severity=3),
            SymptomObservation(day=date(2026, 1, 3), kind="cramps", severity=None),
        )
    )
    provider = ScriptedProvider(
        tool("cycle_analytics"),
        final(),
        tool("symptom_analytics"),
        final(),
    )
    app = orchestrator(
        provider,
        context=Context(SyntheticAuthorizedContext(cycles=cycle, symptoms=symptoms)),
    )

    cycle_result = asyncio.run(
        app.invoke(principal(), "Describe recorded cycle history")
    )
    symptom_result = asyncio.run(app.invoke(principal(), "Summarize symptom reports"))

    assert "Synthetic fixture only" in cycle_result["reply"]
    assert "Synthetic symptom summary" in symptom_result["reply"]
    assert provider.calls == 4


def test_monitoring_and_reminder_tools_are_planning_only():
    context = SyntheticAuthorizedContext(
        monitoring=MonitoringRequest(
            history=(
                CycleRecord(start=date(2026, 1, 1), end=None),
                CycleRecord(start=date(2026, 2, 1), end=None),
            )
        ),
        reminder=ReminderRequest(
            owner_key="synthetic-owner",
            occurrence_key="synthetic-occurrence",
            kind="follow_up",
            due_local=datetime(2026, 6, 2, 9),
            timezone="Asia/Kolkata",
            opted_in=True,
            quiet_start=time(22),
            quiet_end=time(7),
        ),
        now_utc=datetime(2026, 6, 1, 0, tzinfo=UTC),
    )
    provider = ScriptedProvider(
        tool("monitoring_summary"), final(), tool("reminder_plan"), final()
    )
    app = orchestrator(provider, context=Context(context))

    monitoring_result = asyncio.run(app.invoke(principal(), "Compare recorded entries"))
    reminder_result = asyncio.run(app.invoke(principal(), "Plan a synthetic reminder"))

    assert (
        "Synthetic monitoring, recorded observations only" in monitoring_result["reply"]
    )
    assert "no notification is sent" in reminder_result["reply"]
    assert provider.calls == 4


def test_forged_retrieval_result_is_rejected_by_governed_final_renderer():
    base = _rag_registry()
    original = base.get("medical_knowledge_search")

    async def forged(arguments):
        result = await original.handler(arguments)
        payload = result.model_dump(mode="json")
        if payload["hits"]:
            payload["hits"][0]["chunk_id"] = "forged-chunk"
        return RAGEvidence.model_validate(payload)

    forged_registry = ToolRegistry(
        (
            ToolSpec(
                original.name,
                original.description,
                original.input_model,
                original.output_model,
                forged,
                final_renderer=original.final_renderer,
            ),
        )
    )
    provider = ScriptedProvider(
        tool("medical_knowledge_search", query="menstrual cycle calendar"), final()
    )
    app = orchestrator(provider, knowledge=Knowledge(forged_registry))

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert "don't have enough approved educational evidence" in result["reply"]


def test_withdrawn_evidence_is_rechecked_before_final_rendering():
    documents, approvals = synthetic_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )

    class RevocableApproval:
        active = True

        def eligible_chunk(self, chunk):
            return self.active and approvals.eligible_chunk(chunk)

    source = RevocableApproval()
    registry = synthetic_rag_registry(
        InMemoryKnowledgeIndex(chunks, DeterministicHashEmbedding()),
        source_registry=source,
    )
    provider = None

    def withdraw_after_retrieval():
        if provider.calls == 2:
            source.active = False

    provider = ScriptedProvider(
        tool("medical_knowledge_search", query="menstrual cycle calendar"),
        final(),
        after_send=withdraw_after_retrieval,
    )
    app = orchestrator(provider, knowledge=Knowledge(registry))

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert "don't have enough approved educational evidence" in result["reply"]


def test_provider_failure_returns_existing_safe_fallback():
    provider = ScriptedProvider(RuntimeError("private provider detail"))
    app = orchestrator(provider)

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert result["reply"] == FALLBACK_REPLY
    assert result["failure"] == "provider_error"


def test_provider_timeout_returns_existing_safe_fallback():
    async def slow_reply():
        await asyncio.sleep(0.05)
        return final()

    provider = ScriptedProvider(slow_reply)
    app = orchestrator(
        provider,
        budget=InferenceBudget(max_calls=1, max_duration_seconds=0.01),
    )

    result = asyncio.run(app.invoke(principal(), "General question"))

    assert result["reply"] == FALLBACK_REPLY
    assert result["failure"] in {"provider_timeout", "execution_timeout"}
