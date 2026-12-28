"""Request-scoped bridge from verified delegation to the existing AI facade."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from uuid import uuid4

from app.agent_experiment import AgentResult
from app.chat_schemas import ChatCitation, ChatInput, ChatReply
from app.delegation import TrustedChatContext
from app.orchestration import SyntheticOrchestrator, SyntheticPrincipal


class AuthorizationRechecker(Protocol):
    async def recheck(
        self,
        delegation: TrustedChatContext,
        stage: Literal["before_context", "before_release"],
    ) -> bool: ...


class CitationEligibilityChecker(Protocol):
    async def validate(
        self,
        delegation: TrustedChatContext,
        citations: tuple[ChatCitation, ...],
    ) -> tuple[ChatCitation, ...]: ...


class ConversationPersister(Protocol):
    async def persist(
        self, delegation: TrustedChatContext, user_message: str, reply: ChatReply
    ) -> ChatReply: ...


class ChatRuntimeUnavailable(Exception):
    """Authorization or orchestration did not complete safely."""


class OrchestratedChatRuntime:
    """Adapt the existing synthetic facade while keeping identity out of model input.

    The rechecker and facade adapters are injected. Production remains disabled
    until the platform-owned lease, context, memory and persistence interfaces
    are available from a coordinated backend deployment.
    """

    def __init__(
        self,
        orchestrator: SyntheticOrchestrator | Callable,
        rechecker: AuthorizationRechecker,
        *,
        citation_supplier: Callable[
            [TrustedChatContext, AgentResult], Awaitable[tuple[ChatCitation, ...]]
        ]
        | None = None,
        citation_validator: CitationEligibilityChecker | None = None,
        conversation_persister: ConversationPersister | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._rechecker = rechecker
        self._citation_supplier = citation_supplier
        self._citation_validator = citation_validator
        self._conversation_persister = conversation_persister

    async def invoke(
        self, delegation: TrustedChatContext, message: ChatInput
    ) -> ChatReply:
        try:
            if not await self._rechecker.recheck(delegation, "before_context"):
                raise ChatRuntimeUnavailable
            orchestrator = self._orchestrator
            persister = self._conversation_persister
            if callable(orchestrator):
                built = orchestrator(delegation)
                if hasattr(built, "__await__"):
                    built = await built
                if isinstance(built, tuple) and len(built) == 2:
                    orchestrator, built_persister = built
                    if built_persister is not None:
                        persister = built_persister
                else:
                    orchestrator = built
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
            result: AgentResult = await orchestrator.invoke(
                SyntheticPrincipal(owner_id=owner, conversation_id=conversation),
                message.content,
            )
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
            citations: tuple[ChatCitation, ...] = ()
            if self._citation_supplier is not None:
                candidates = await self._citation_supplier(delegation, result)
                if candidates:
                    if self._citation_validator is None:
                        raise ChatRuntimeUnavailable
                    citations = await self._citation_validator.validate(
                        delegation, candidates
                    )
                    if any(item not in candidates for item in citations):
                        raise ChatRuntimeUnavailable
            if not await self._rechecker.recheck(delegation, "before_release"):
                raise ChatRuntimeUnavailable
            response = ChatReply(
                conversation_id=delegation.conversation_id,
                message_id=uuid4(),
                reply=reply,
                status=status,
                proposal=None,
                citations=citations,
            )
            if persister is not None:
                response = await persister.persist(
                    delegation, message.content, response
                )
                if not await self._rechecker.recheck(delegation, "before_release"):
                    raise ChatRuntimeUnavailable
            return response
        except Exception:  # noqa: BLE001 -- response validation errors stay scrubbed.
            raise ChatRuntimeUnavailable from None
