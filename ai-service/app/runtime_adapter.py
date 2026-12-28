"""Request-scoped bridge from verified delegation to the existing AI facade."""

from __future__ import annotations

import hashlib
from typing import Literal, Protocol
from uuid import uuid4

from app.agent_experiment import AgentResult
from app.chat_schemas import ChatInput, ChatReply
from app.delegation import TrustedChatContext
from app.orchestration import SyntheticOrchestrator, SyntheticPrincipal


class AuthorizationRechecker(Protocol):
    async def recheck(
        self,
        delegation: TrustedChatContext,
        stage: Literal["before_context", "before_release"],
    ) -> bool: ...


class ChatRuntimeUnavailable(Exception):
    """Authorization or orchestration did not complete safely."""


class OrchestratedChatRuntime:
    """Adapt the existing synthetic facade while keeping identity out of model input.

    The rechecker and facade adapters are injected. Production remains disabled
    until the platform-owned lease, context, memory and persistence interfaces
    are implemented and supplied by the coordinated integration.
    """

    def __init__(
        self,
        orchestrator: SyntheticOrchestrator,
        rechecker: AuthorizationRechecker,
    ) -> None:
        self._orchestrator = orchestrator
        self._rechecker = rechecker

    async def invoke(
        self, delegation: TrustedChatContext, message: ChatInput
    ) -> ChatReply:
        try:
            if not await self._rechecker.recheck(delegation, "before_context"):
                raise ChatRuntimeUnavailable
            owner = (
                "synthetic-owner-"
                + hashlib.sha256(str(delegation.account_id).encode()).hexdigest()[:32]
            )
            conversation = (
                "synthetic-conversation-"
                + hashlib.sha256(str(delegation.conversation_id).encode()).hexdigest()[
                    :32
                ]
            )
            result: AgentResult = await self._orchestrator.invoke(
                SyntheticPrincipal(owner_id=owner, conversation_id=conversation),
                message.content,
            )
            if not await self._rechecker.recheck(delegation, "before_release"):
                raise ChatRuntimeUnavailable
        except ChatRuntimeUnavailable:
            raise
        except Exception:  # noqa: BLE001 -- backend/runtime errors stay scrubbed.
            raise ChatRuntimeUnavailable from None

        route = result.get("route")
        reply = result.get("reply")
        if route not in {"general", "urgent", "restricted", "greeting", "education"}:
            raise ChatRuntimeUnavailable
        if not isinstance(reply, str) or not reply.strip() or len(reply) > 4000:
            raise ChatRuntimeUnavailable
        status = "safety" if route in {"urgent", "restricted"} else "answered"
        try:
            return ChatReply(
                conversation_id=delegation.conversation_id,
                message_id=uuid4(),
                reply=reply,
                status=status,
                proposal=None,
                citations=(),
            )
        except Exception:  # noqa: BLE001 -- response validation errors stay scrubbed.
            raise ChatRuntimeUnavailable from None
