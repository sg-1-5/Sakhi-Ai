import asyncio
from uuid import UUID

import pytest

from app.chat_schemas import ChatInput
from app.delegation import TrustedChatContext
from app.runtime_adapter import ChatRuntimeUnavailable, OrchestratedChatRuntime

ACCOUNT = UUID("ab000000-0000-4000-8000-000000000001")
CONVERSATION = UUID("ab000000-0000-4000-8000-000000000002")


def delegation(account=ACCOUNT, conversation=CONVERSATION):
    return TrustedChatContext(
        account_id=account,
        actor="sakhi-backend",
        scope="chat:run",
        token_id=UUID("ab000000-0000-4000-8000-000000000003"),
        request_id=UUID("ab000000-0000-4000-8000-000000000004"),
        conversation_id=conversation,
        purpose="ai_chat",
        consent=(("ai_chat", 2, "v1"), ("conversation_retention", 1, "v1")),
        idempotency_key="synthetic-operation-001",
    )


class OrchestratorDouble:
    def __init__(self, result=None):
        self.result = result or {
            "route": "urgent",
            "reply": "Please seek emergency care now.",
        }
        self.seen = []

    async def invoke(self, principal, content):
        self.seen.append((principal, content))
        return self.result


class RecheckerDouble:
    def __init__(self, outcomes=(True, True)):
        self.outcomes = list(outcomes)
        self.calls = []

    async def recheck(self, context, stage):
        self.calls.append((context, stage))
        return self.outcomes.pop(0)


def test_runtime_uses_verified_identity_only_for_scoping_and_rechecks_release():
    async def run():
        orchestrator = OrchestratorDouble()
        rechecker = RecheckerDouble()
        runtime = OrchestratedChatRuntime(orchestrator, rechecker)
        result = await runtime.invoke(
            delegation(),
            ChatInput(content="Synthetic urgent concern", conversation_id=CONVERSATION),
        )
        assert result.status == "safety"
        assert result.conversation_id == CONVERSATION
        assert result.reply == "Please seek emergency care now."
        assert len(rechecker.calls) == 2
        principal, prompt = orchestrator.seen[0]
        assert principal.owner_id.startswith("synthetic-owner-")
        assert principal.conversation_id.startswith("synthetic-conversation-")
        assert str(ACCOUNT) not in principal.owner_id + principal.conversation_id
        assert str(ACCOUNT) not in prompt

    asyncio.run(run())


def test_runtime_discards_output_if_authorization_is_withdrawn_before_release():
    async def run():
        orchestrator = OrchestratorDouble()
        rechecker = RecheckerDouble((True, False))
        runtime = OrchestratedChatRuntime(orchestrator, rechecker)
        with pytest.raises(ChatRuntimeUnavailable):
            await runtime.invoke(
                delegation(),
                ChatInput(content="Synthetic question", conversation_id=CONVERSATION),
            )
        assert len(orchestrator.seen) == 1

    asyncio.run(run())


def test_runtime_isolates_accounts_and_conversations():
    async def run():
        orchestrator = OrchestratorDouble({"route": "general", "reply": "Synthetic."})
        runtime = OrchestratedChatRuntime(
            orchestrator, RecheckerDouble((True, True, True, True))
        )
        other = delegation(
            UUID("ab000000-0000-4000-8000-000000000011"),
            UUID("ab000000-0000-4000-8000-000000000012"),
        )
        await runtime.invoke(
            delegation(),
            ChatInput(content="Synthetic first", conversation_id=CONVERSATION),
        )
        await runtime.invoke(
            other,
            ChatInput(
                content="Synthetic second", conversation_id=other.conversation_id
            ),
        )
        first, second = [item[0] for item in orchestrator.seen]
        assert first.owner_id != second.owner_id
        assert first.conversation_id != second.conversation_id

    asyncio.run(run())
