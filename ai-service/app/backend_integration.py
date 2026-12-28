"""Authenticated clients for the ratified backend integration boundary.

The backend owns authorization, canonical context, conversations, memory and
purge state. This module sends only the scoped DTOs in ADR-011; it never opens
the backend database. Context and citation routes are not present in the
ratified OpenAPI yet and are explicitly marked as proposed paths below.
"""

from __future__ import annotations

import hashlib
import re
import ssl
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent_tools import ToolRegistry
from app.chat_schemas import ChatCitation, ChatReply
from app.conversational_memory import (
    AUTHORIZATION_SCOPE,
    ConversationContext,
    MemoryKind,
    MemoryRecord,
)
from app.cycle_analytics import Observation as CycleObservation
from app.cycle_analytics import SyntheticHistory
from app.delegation import TrustedChatContext
from app.orchestration import (
    MemoryRead,
    SyntheticAuthorizedContext,
    SyntheticConsentLease,
    SyntheticOrchestrator,
    SyntheticPrincipal,
)
from app.symptom_analytics import (
    BleedingObservation,
    SymptomObservation,
    SyntheticBleedingHistory,
    SyntheticSymptomHistory,
)

AUTHORIZATION_RECHECK_PATH = "/internal/v1/platform/authorization/recheck"
AUTHORIZATION_LEASE_RESOLVE_PATH = "/internal/v1/platform/authorization/leases/resolve"
CONVERSATION_TURN_PATH = "/internal/v1/platform/conversations/{conversation_id}/turns"
CONVERSATION_READ_PATH = "/internal/v1/platform/conversations/{conversation_id}"
MEMORIES_PATH = "/internal/v1/platform/memories"
PURGE_PATH = "/internal/v1/platform/purges"
# These two paths are intentionally not described as ratified contracts.
CONTEXT_READ_PATH = "/internal/v1/platform/context"
CITATION_VALIDATE_PATH = "/internal/v1/platform/citations/validate"


class BackendUnavailable(RuntimeError):
    """A backend call failed or returned an invalid integration DTO."""


class WireModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


ConsentScope = Literal[
    "ai_chat",
    "cycle_history_ai",
    "observation_ai",
    "semantic_memory",
    "reminders",
    "history_retention",
    "conversation_retention",
]


class ConsentRevision(WireModel):
    scope: ConsentScope
    revision: int = Field(ge=1)
    policy_version: str = Field(min_length=1, max_length=40)


class AuthorizationRecheckRequest(WireModel):
    request_id: UUID
    delegation_jti: UUID
    subject: UUID
    lease_id: UUID
    conversation_id: UUID
    purpose: ConsentScope
    consent: tuple[ConsentRevision, ...] = Field(min_length=1, max_length=7)

    @model_validator(mode="after")
    def sorted_unique_consent(self) -> AuthorizationRecheckRequest:
        scopes = tuple(item.scope for item in self.consent)
        if scopes != tuple(sorted(scopes)) or len(set(scopes)) != len(scopes):
            raise ValueError("Consent revision vector must be sorted and unique.")
        return self

    @classmethod
    def from_delegation(
        cls, delegation: TrustedChatContext, lease_id: UUID
    ) -> AuthorizationRecheckRequest:
        return cls(
            request_id=delegation.request_id,
            delegation_jti=delegation.token_id,
            subject=delegation.account_id,
            lease_id=lease_id,
            conversation_id=delegation.conversation_id,
            purpose=delegation.purpose,  # type: ignore[arg-type]
            consent=tuple(
                ConsentRevision(scope=scope, revision=revision, policy_version=version)
                for scope, revision, version in delegation.consent
            ),
        )


class AuthorizationLeaseResolveRequest(WireModel):
    request_id: UUID
    delegation_jti: UUID
    subject: UUID
    conversation_id: UUID


class AuthorizationLeaseResolveReply(WireModel):
    lease_id: UUID
    request_id: UUID
    delegation_jti: UUID
    subject: UUID
    conversation_id: UUID
    expires_at: datetime

    @model_validator(mode="after")
    def aware_expiry(self) -> AuthorizationLeaseResolveReply:
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Authorization lease expiry must be timezone-aware.")
        return self


class AuthorizationLeaseBinding(WireModel):
    lease_id: UUID
    delegation_jti: UUID
    request_id: UUID
    subject: UUID
    conversation_id: UUID
    purpose: ConsentScope
    consent: tuple[ConsentRevision, ...]
    expires_at: datetime

    @model_validator(mode="after")
    def aware_expiry(self) -> AuthorizationLeaseBinding:
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Authorization lease expiry must be timezone-aware.")
        return self


class AuthorizationRecheckReply(WireModel):
    authorized: bool
    cancel_request: bool
    reason: Literal[
        "current",
        "withdrawn",
        "revision_stale",
        "conversation_unavailable",
        "session_revoked",
        "unavailable",
    ]
    authorization_lease: AuthorizationLeaseBinding | None = None

    @model_validator(mode="after")
    def consistent_outcome(self) -> AuthorizationRecheckReply:
        if self.authorized:
            if (
                self.cancel_request
                or self.reason != "current"
                or self.authorization_lease is None
            ):
                raise ValueError("Authorized recheck requires a current lease.")
        elif not self.cancel_request:
            raise ValueError("Denied recheck must cancel the request.")
        return self


class ConversationTurnCommit(WireModel):
    conversation_id: UUID
    request_id: UUID
    expected_revision: int = Field(ge=1)
    user_message: str = Field(min_length=1, max_length=4000)
    assistant_message: dict[str, object]


class ConversationTurnReceipt(WireModel):
    conversation_id: UUID
    request_id: UUID
    revision: int = Field(ge=1)
    user_message_id: UUID
    assistant_message_id: UUID


class ConversationRecordDTO(WireModel):
    conversation_id: UUID
    created_at: datetime
    expires_at: datetime
    revision: int = Field(ge=1)

    @model_validator(mode="after")
    def valid_lifetime(self) -> ConversationRecordDTO:
        if (
            self.created_at.tzinfo is None
            or self.created_at.utcoffset() is None
            or self.expires_at.tzinfo is None
            or self.expires_at.utcoffset() is None
            or self.expires_at <= self.created_at
        ):
            raise ValueError("Conversation timestamps are invalid.")
        if self.expires_at - self.created_at != timedelta(days=30):
            raise ValueError("Conversation must retain its absolute 30-day lifetime.")
        return self


class MemoryRecordDTO(WireModel):
    memory_id: UUID
    conversation_id: UUID
    content: str = Field(min_length=1, max_length=4000)
    revision: int = Field(ge=1)
    provenance: Literal["direct_user", "generated_summary", "application_metadata"]
    expires_at: datetime
    confirmed_at: datetime | None = None
    retention_extension_confirmed_at: datetime | None = None


class MemoryPageDTO(WireModel):
    items: tuple[MemoryRecordDTO, ...] = Field(max_length=100)
    next_cursor: str | None = Field(default=None, max_length=512)


class MemoryWriteDTO(WireModel):
    conversation_id: UUID
    content: str = Field(min_length=1, max_length=4000)
    provenance: Literal["direct_user", "generated_summary", "application_metadata"]
    user_confirmation_id: UUID


class MemoryCorrectionDTO(WireModel):
    content: str = Field(min_length=1, max_length=4000)
    expected_revision: int = Field(ge=1)


class PurgeRequestDTO(WireModel):
    purge_id: UUID
    subject: UUID
    reason: Literal[
        "consent_withdrawn", "user_deletion", "retention_expired", "correction"
    ]
    conversation_id: UUID | None = None
    scopes: tuple[ConsentScope, ...] = Field(default=(), max_length=7)


class PurgeAcknowledgementDTO(WireModel):
    purge_id: UUID
    service: Literal["backend", "ai"]
    status: Literal["complete", "pending", "already_absent"]
    acknowledged_at: datetime
    retry_after_seconds: int | None = Field(default=None, ge=1, le=86400)


class CitationCandidate(WireModel):
    source_id: str = Field(min_length=1, max_length=128)
    source_version: str = Field(min_length=1, max_length=64)
    locator: str = Field(min_length=1, max_length=256)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CitationValidationRequest(WireModel):
    request_id: UUID
    conversation_id: UUID
    citations: tuple[CitationCandidate, ...] = Field(max_length=5)


class CitationValidationReply(WireModel):
    request_id: UUID
    conversation_id: UUID
    eligible: tuple[CitationCandidate, ...] = Field(max_length=5)

    @model_validator(mode="after")
    def unique_citations(self) -> CitationValidationReply:
        keys = tuple(
            (c.source_id, c.source_version, c.locator, c.content_sha256)
            for c in self.eligible
        )
        if len(set(keys)) != len(keys):
            raise ValueError("Citation validation returned duplicate sources.")
        return self


class ContextPeriodDTO(WireModel):
    start_date: date
    end_date: date | None
    timezone: str = Field(min_length=1, max_length=64)


class ContextSymptomDTO(WireModel):
    date: date
    timezone: str = Field(min_length=1, max_length=64)
    kind: Literal["cramps", "pain", "mood", "fatigue", "other"]
    severity: int | None = Field(default=None, ge=0, le=10)


class ContextBleedingDTO(WireModel):
    date: date
    timezone: str = Field(min_length=1, max_length=64)
    flow: Literal["heavy", "light", "moderate", "spotting", "unknown"] | None = None
    overflow: bool | None = None
    leakage_count: int | None = Field(default=None, ge=0, le=100)
    product_type: Literal["pad", "tampon", "cup", "disc", "other"] | None = None
    product_change_count: int | None = Field(default=None, ge=0, le=100)
    window_start: datetime | None = None
    observation_minutes: int | None = Field(default=None, ge=1, le=1440)
    window_complete: bool | None = None


class BackendContextReply(WireModel):
    """Bounded context proposal for the absent backend context operation.

    The backend must track canonical record IDs and revisions itself. They are
    deliberately absent from this reply.
    """

    context_version: Literal["v1"]
    as_of_utc: datetime
    periods: tuple[ContextPeriodDTO, ...] = Field(max_length=12)
    symptoms: tuple[ContextSymptomDTO, ...] = Field(max_length=30)
    bleeding: tuple[ContextBleedingDTO, ...] = Field(max_length=30)

    @model_validator(mode="after")
    def validate_context(self) -> BackendContextReply:
        if self.as_of_utc.tzinfo is None or self.as_of_utc.utcoffset() is None:
            raise ValueError("as_of_utc must be timezone-aware.")
        for item in (*self.periods, *self.symptoms, *self.bleeding):
            try:
                ZoneInfo(item.timezone)
            except (ValueError, ZoneInfoNotFoundError):
                raise ValueError(
                    "Context timezone must be a known IANA zone."
                ) from None
        if any(
            item.end_date is not None and item.end_date < item.start_date
            for item in self.periods
        ) or any(
            left.start_date > right.start_date
            for left, right in zip(self.periods, self.periods[1:])
        ):
            raise ValueError("Backend periods must be chronological.")
        if self.symptoms is not None and any(
            left.date > right.date
            for left, right in zip(self.symptoms, self.symptoms[1:])
        ):
            raise ValueError("Backend symptoms must be chronological.")
        if self.bleeding is not None and any(
            left.date > right.date
            for left, right in zip(self.bleeding, self.bleeding[1:])
        ):
            raise ValueError("Backend bleeding observations must be chronological.")
        for item in self.bleeding or ():
            if not any(
                value is not None
                for value in (
                    item.flow,
                    item.overflow,
                    item.leakage_count,
                    item.product_change_count,
                )
            ):
                raise ValueError("Bleeding item must contain an observed measure.")
            if (item.window_start is None) != (item.observation_minutes is None):
                raise ValueError("Bleeding window bounds must be complete.")
            if item.window_start is not None and item.window_complete is None:
                raise ValueError("Bleeding window completeness must be explicit.")
            if item.window_start is not None and (
                item.window_start.tzinfo is None
                or item.window_start.utcoffset() is None
            ):
                raise ValueError("Bleeding window start must carry an offset.")
            if (item.overflow is not None or item.leakage_count is not None) and (
                item.window_start is None or item.window_complete is not True
            ):
                raise ValueError("Window measures require a complete anchored window.")
            if item.product_change_count is not None and item.product_type is None:
                raise ValueError("Product change count requires a named product.")
            if item.product_change_count is not None and item.product_type == "other":
                raise ValueError(
                    "Product change count requires a supported named product."
                )
        return self

    def to_orchestration_context(self) -> SyntheticAuthorizedContext:
        """Translate only the most recent supported values into AI-owned DTOs."""
        as_of = self.as_of_utc.astimezone(UTC).date()
        periods = SyntheticHistory(
            as_of=as_of,
            periods=tuple(
                CycleObservation(start=item.start_date, end=item.end_date)
                for item in self.periods
            ),
        )
        symptoms = SyntheticSymptomHistory(
            observations=tuple(
                SymptomObservation(
                    day=item.date, kind=item.kind, severity=item.severity
                )
                for item in self.symptoms[-12:]
            )
        )
        bleeding_items: list[BleedingObservation] = []
        for item in self.bleeding[-12:]:
            window_start_minute = None
            observation_minutes = None
            if item.window_complete is True and item.window_start is not None:
                if (
                    item.window_start.astimezone(ZoneInfo(item.timezone)).date()
                    != item.date
                ):
                    raise ValueError(
                        "Complete bleeding window must match its observation date."
                    )
                window_start_minute = (
                    item.window_start.hour * 60 + item.window_start.minute
                )
                observation_minutes = item.observation_minutes
            bleeding_items.append(
                BleedingObservation(
                    day=item.date,
                    flow=item.flow,
                    overflow=item.overflow,
                    leakage_count=item.leakage_count,
                    product_type=item.product_type,
                    product_change_count=item.product_change_count,
                    window_start_minute=window_start_minute,
                    observation_minutes=observation_minutes,
                )
            )
        bleeding = SyntheticBleedingHistory(observations=tuple(bleeding_items))
        return SyntheticAuthorizedContext(
            cycles=periods,
            symptoms=symptoms,
            bleeding=bleeding,
            now_utc=self.as_of_utc,
        )


class LeaseIdResolver(Protocol):
    async def resolve(self, delegation: TrustedChatContext) -> UUID: ...


class BackendAuthorizationRechecker:
    """Use backend-owned lease state for every protected stage check."""

    def __init__(
        self, client: BackendServiceClient, lease_ids: LeaseIdResolver
    ) -> None:
        self._client = client
        self._lease_ids = lease_ids

    async def recheck(self, delegation: TrustedChatContext, stage: str) -> bool:
        if stage not in {"before_context", "before_release"}:
            return False
        try:
            lease_id = await self._lease_ids.resolve(delegation)
            request = AuthorizationRecheckRequest.from_delegation(delegation, lease_id)
            reply = await self._client.recheck(request)
            binding = reply.authorization_lease
            if not reply.authorized or binding is None:
                return False
            return (
                binding.lease_id == lease_id
                and binding.delegation_jti == delegation.token_id
                and binding.request_id == delegation.request_id
                and binding.subject == delegation.account_id
                and binding.conversation_id == delegation.conversation_id
                and binding.purpose == delegation.purpose
                and binding.consent == request.consent
                and binding.expires_at > datetime.now(UTC)
            )
        except Exception:  # noqa: BLE001 -- any stale/unavailable lease denies.
            return False


class BackendLeaseIdResolver:
    """Resolve the backend-issued lease bound to one verified delegation."""

    def __init__(self, client: BackendServiceClient) -> None:
        self._client = client

    async def resolve(self, delegation: TrustedChatContext) -> UUID:
        request = AuthorizationLeaseResolveRequest(
            request_id=delegation.request_id,
            delegation_jti=delegation.token_id,
            subject=delegation.account_id,
            conversation_id=delegation.conversation_id,
        )
        try:
            reply = await self._client.resolve_authorization_lease(request)
            if (
                reply.request_id != delegation.request_id
                or reply.delegation_jti != delegation.token_id
                or reply.subject != delegation.account_id
                or reply.conversation_id != delegation.conversation_id
                or reply.expires_at <= datetime.now(UTC)
            ):
                raise ValueError
            return reply.lease_id
        except (ValueError, TypeError):
            raise BackendUnavailable from None


def _opaque_principal(delegation: TrustedChatContext) -> SyntheticPrincipal:
    owner = hashlib.sha256(str(delegation.account_id).encode()).hexdigest()[:32]
    conversation = hashlib.sha256(str(delegation.conversation_id).encode()).hexdigest()[
        :32
    ]
    return SyntheticPrincipal(
        owner_id=f"synthetic-owner-{owner}",
        conversation_id=f"synthetic-conversation-{conversation}",
    )


class BackendConsentState:
    """Request-scoped orchestration consent adapter backed by fresh backend checks."""

    def __init__(
        self,
        client: BackendServiceClient,
        delegation: TrustedChatContext,
        lease_id: UUID,
    ) -> None:
        self._client = client
        self._delegation = delegation
        self._lease_id = lease_id
        self._principal = _opaque_principal(delegation)
        self._current: SyntheticConsentLease | None = None

    @property
    def current_lease(self) -> SyntheticConsentLease | None:
        return self._current

    async def _authorized(self) -> bool:
        request = AuthorizationRecheckRequest.from_delegation(
            self._delegation, self._lease_id
        )
        reply = await self._client.recheck(request)
        binding = reply.authorization_lease
        return bool(
            reply.authorized
            and binding is not None
            and binding.lease_id == self._lease_id
            and binding.delegation_jti == self._delegation.token_id
            and binding.request_id == self._delegation.request_id
            and binding.subject == self._delegation.account_id
            and binding.conversation_id == self._delegation.conversation_id
            and binding.purpose == self._delegation.purpose
            and binding.consent == request.consent
            and binding.expires_at > datetime.now(UTC)
        )

    async def acquire(self, principal: SyntheticPrincipal) -> SyntheticConsentLease:
        if principal != self._principal or not await self._authorized():
            raise BackendUnavailable
        scopes = {scope for scope, _revision, _version in self._delegation.consent}
        capabilities: list[Literal["context", "memory"]] = []
        if scopes & {"cycle_history_ai", "observation_ai"}:
            capabilities.append("context")
        if "semantic_memory" in scopes:
            capabilities.append("memory")
        revision = max(revision for _, revision, _ in self._delegation.consent)
        self._current = SyntheticConsentLease(
            owner_id=principal.owner_id,
            conversation_id=principal.conversation_id,
            revision=revision,
            capabilities=tuple(capabilities),
        )
        return self._current

    async def is_current(self, lease: SyntheticConsentLease) -> bool:
        if (
            self._current is None
            or lease != self._current
            or (lease.owner_id, lease.conversation_id)
            != (self._principal.owner_id, self._principal.conversation_id)
        ):
            return False
        try:
            return await self._authorized()
        except BackendUnavailable:
            return False


class BackendContextAdapter:
    def __init__(
        self,
        client: BackendServiceClient,
        delegation: TrustedChatContext,
        lease_id: UUID,
    ) -> None:
        self._client = client
        self._delegation = delegation
        self._lease_id = lease_id

    async def load(
        self,
        principal: SyntheticPrincipal,
        lease: SyntheticConsentLease,
    ) -> SyntheticAuthorizedContext:
        if principal != _opaque_principal(self._delegation) or (
            principal.owner_id,
            principal.conversation_id,
        ) != (lease.owner_id, lease.conversation_id):
            raise BackendUnavailable
        raw = await self._client.read_context(
            self._delegation.request_id,
            self._delegation.conversation_id,
            self._lease_id,
        )
        try:
            context = BackendContextReply.model_validate_json(raw)
            return context.to_orchestration_context()
        except (ValueError, TypeError):
            raise BackendUnavailable from None


class BackendMemoryAdapter:
    """Bounded owner/conversation-scoped adapter for backend-owned memory."""

    def __init__(
        self,
        client: BackendServiceClient,
        *,
        conversation_id: UUID,
        authorize: Callable[[], Awaitable[bool]],
    ) -> None:
        self._client = client
        self._conversation_id = conversation_id
        self._authorize = authorize

    async def retrieve(
        self,
        principal: SyntheticPrincipal,
        lease: SyntheticConsentLease,
        query: str,
    ) -> MemoryRead:
        del query  # The ratified list API has no semantic query parameter.
        if not await self._authorize():
            raise BackendUnavailable
        page = await self._client.list_memories(self._conversation_id, limit=12)
        records: list[MemoryRecord] = []
        now = datetime.now(UTC)
        kinds: dict[str, MemoryKind] = {
            "direct_user": "explicit_fact",
            "generated_summary": "summary",
            "application_metadata": "semantic_metadata",
        }
        for record in page.items:
            if record.expires_at <= now:
                continue
            if record.confirmed_at is None:
                raise BackendUnavailable
            records.append(
                MemoryRecord(
                    memory_id=f"synthetic-{record.memory_id.hex}",
                    owner_id=principal.owner_id,
                    conversation_id=principal.conversation_id,
                    memory_type=kinds[record.provenance],
                    content=record.content,
                    provenance=record.provenance,
                    created_at=record.confirmed_at,
                    expires_at=record.expires_at,
                    revision=record.revision,
                    authorization_scope=AUTHORIZATION_SCOPE,
                )
            )
        if not await self._authorize():
            raise BackendUnavailable
        context = ConversationContext(
            owner_id=principal.owner_id,
            conversation_id=principal.conversation_id,
        )
        return MemoryRead(context=context, records=tuple(records))


class BackendCitationEligibilityChecker:
    def __init__(self, client: BackendServiceClient) -> None:
        self._client = client

    async def validate(
        self,
        delegation: TrustedChatContext,
        citations: tuple[ChatCitation, ...],
    ) -> tuple[ChatCitation, ...]:
        request = CitationValidationRequest(
            request_id=delegation.request_id,
            conversation_id=delegation.conversation_id,
            citations=tuple(
                CitationCandidate.model_validate(item.model_dump())
                for item in citations
            ),
        )
        reply = await self._client.validate_citations(request)
        return tuple(
            ChatCitation.model_validate(item.model_dump()) for item in reply.eligible
        )


class BackendConversationAdapter:
    """Persist one already-validated turn through the backend's atomic endpoint."""

    def __init__(
        self,
        client: BackendServiceClient,
        *,
        expected_revision: Callable[[], int | None],
    ) -> None:
        self._client = client
        self._expected_revision = expected_revision

    async def persist(
        self, delegation: TrustedChatContext, user_message: str, reply: ChatReply
    ) -> ChatReply:
        revision = self._expected_revision()
        if revision is None:
            raise BackendUnavailable
        receipt = await self._client.append_turn(
            ConversationTurnCommit(
                conversation_id=delegation.conversation_id,
                request_id=delegation.request_id,
                expected_revision=revision,
                user_message=user_message,
                assistant_message=reply.model_dump(mode="json"),
            )
        )
        if (
            receipt.assistant_message_id != reply.message_id
            or receipt.revision != revision + 1
        ):
            raise BackendUnavailable
        return reply


class _EmptyGovernedRetrieval:
    def registry(self) -> ToolRegistry:
        return ToolRegistry(())


class BackendOrchestratorFactory:
    """Build request-bound orchestration around backend-owned adapters."""

    def __init__(
        self,
        client: BackendServiceClient,
        lease_ids: LeaseIdResolver,
        provider,
        *,
        governed_retrieval=None,
    ) -> None:
        self._client = client
        self._lease_ids = lease_ids
        self._provider = provider
        self._governed_retrieval = governed_retrieval or _EmptyGovernedRetrieval()

    async def __call__(
        self, delegation: TrustedChatContext
    ) -> tuple[SyntheticOrchestrator, BackendConversationAdapter]:
        lease_id = await self._lease_ids.resolve(delegation)
        consent = BackendConsentState(self._client, delegation, lease_id)
        context = BackendContextAdapter(self._client, delegation, lease_id)

        async def authorize_memory() -> bool:
            lease = consent.current_lease
            return lease is not None and await consent.is_current(lease)

        memory = BackendMemoryAdapter(
            self._client,
            conversation_id=delegation.conversation_id,
            authorize=authorize_memory,
        )
        conversation = await self._client.get_conversation(
            delegation.conversation_id,
            request_id=delegation.request_id,
            lease_id=lease_id,
        )
        orchestrator = SyntheticOrchestrator(
            provider=self._provider,
            consent=consent,
            context=context,
            memory=memory,
            governed_retrieval=self._governed_retrieval,
        )
        persister = BackendConversationAdapter(
            self._client,
            expected_revision=lambda: conversation.revision,
        )
        return orchestrator, persister


class BackendServiceConfig(WireModel):
    base_url: str
    service_tokens: dict[str, str] = Field(repr=False)
    timeout_seconds: float = Field(default=2.0, gt=0, le=10)
    ca_bundle: str | None = None
    client_certificate: str | None = None
    client_key: str | None = None
    allow_private_http: bool = False

    @model_validator(mode="after")
    def validate_transport(self) -> BackendServiceConfig:
        parsed = httpx.URL(self.base_url)
        if parsed.scheme not in {"https", "http"} or not parsed.host or parsed.userinfo:
            raise ValueError("Backend URL must be an HTTP(S) origin without userinfo.")
        if parsed.query or parsed.fragment:
            raise ValueError("Backend URL cannot contain a query or fragment.")
        if parsed.scheme == "http":
            private_host = parsed.host in {"backend", "localhost", "127.0.0.1", "::1"}
            if not self.allow_private_http or not private_host:
                raise ValueError(
                    "Plain HTTP is limited to explicitly enabled local service hosts."
                )
        if (self.client_certificate is None) != (self.client_key is None):
            raise ValueError(
                "mTLS client certificate and key must be configured together."
            )
        if parsed.scheme == "https" and self.client_certificate is None:
            raise ValueError(
                "HTTPS backend transport requires an mTLS client certificate."
            )
        required_scopes = {
            "authorization:lease",
            "authorization:recheck",
            "chat:read",
            "chat:write",
            "context:read",
            "memory:read",
            "memory:write",
            "purge:run",
            "sources:validate",
        }
        if (
            set(self.service_tokens) != required_scopes
            or any(
                not isinstance(token, str) or len(token) < 32
                for token in self.service_tokens.values()
            )
            or len(set(self.service_tokens.values())) != len(self.service_tokens)
        ):
            raise ValueError("Backend service tokens must be separately scoped.")
        return self


class BackendServiceClient:
    """Small service-authenticated HTTPX client with strict response validation."""

    def __init__(
        self, config: BackendServiceConfig, client: httpx.AsyncClient | None = None
    ) -> None:
        self._config = config
        if client is None:
            if config.client_certificate is not None and config.client_key is not None:
                verify: bool | str | ssl.SSLContext = ssl.create_default_context(
                    cafile=config.ca_bundle
                )
                verify.load_cert_chain(
                    certfile=config.client_certificate,
                    keyfile=config.client_key,
                )
            else:
                verify = config.ca_bundle or True
            client = httpx.AsyncClient(
                base_url=config.base_url.rstrip("/"),
                headers={"Accept": "application/json"},
                timeout=httpx.Timeout(config.timeout_seconds),
                verify=verify,
                follow_redirects=False,
                trust_env=False,
            )
        client.headers.setdefault("Accept", "application/json")
        self._client = client

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _json(
        self,
        method: str,
        path: str,
        *,
        expected: set[int],
        service_scope: str,
        **kwargs: object,
    ) -> bytes | None:
        try:
            token = self._config.service_tokens[service_scope]
            supplied_headers = kwargs.pop("headers", {})
            headers = {**supplied_headers, "Authorization": f"Bearer {token}"}
            response = await self._client.request(
                method, path, headers=headers, **kwargs
            )
            if response.status_code not in expected:
                raise BackendUnavailable
            if response.status_code == 204:
                return None
            if len(response.content) > 1_048_576:
                raise BackendUnavailable
            return response.content
        except BackendUnavailable:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise BackendUnavailable from None

    async def recheck(
        self, request: AuthorizationRecheckRequest
    ) -> AuthorizationRecheckReply:
        raw = await self._json(
            "POST",
            AUTHORIZATION_RECHECK_PATH,
            expected={200},
            service_scope="authorization:recheck",
            json=request.model_dump(mode="json"),
        )
        try:
            if raw is None:
                raise ValueError
            return AuthorizationRecheckReply.model_validate_json(raw)
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def resolve_authorization_lease(
        self, request: AuthorizationLeaseResolveRequest
    ) -> AuthorizationLeaseResolveReply:
        raw = await self._json(
            "POST",
            AUTHORIZATION_LEASE_RESOLVE_PATH,
            expected={200},
            service_scope="authorization:lease",
            json=request.model_dump(mode="json"),
        )
        try:
            if raw is None:
                raise ValueError
            return AuthorizationLeaseResolveReply.model_validate_json(raw)
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def append_turn(
        self, request: ConversationTurnCommit
    ) -> ConversationTurnReceipt:
        path = CONVERSATION_TURN_PATH.format(conversation_id=request.conversation_id)
        raw = await self._json(
            "POST",
            path,
            expected={201},
            service_scope="chat:write",
            json=request.model_dump(mode="json"),
        )
        try:
            if raw is None:
                raise ValueError
            receipt = ConversationTurnReceipt.model_validate_json(raw)
            if (
                receipt.conversation_id != request.conversation_id
                or receipt.request_id != request.request_id
            ):
                raise ValueError
            return receipt
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def get_conversation(
        self, conversation_id: UUID, *, request_id: UUID, lease_id: UUID
    ) -> ConversationRecordDTO:
        path = CONVERSATION_READ_PATH.format(conversation_id=conversation_id)
        raw = await self._json(
            "GET",
            path,
            expected={200},
            service_scope="chat:read",
            headers={
                "X-Request-ID": str(request_id),
                "X-Authorization-Lease-ID": str(lease_id),
            },
        )
        try:
            if raw is None:
                raise ValueError
            record = ConversationRecordDTO.model_validate_json(raw)
            if record.conversation_id != conversation_id:
                raise ValueError
            return record
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def list_memories(
        self, conversation_id: UUID, *, limit: int = 12, cursor: str | None = None
    ) -> MemoryPageDTO:
        if not 1 <= limit <= 100 or (cursor is not None and len(cursor) > 512):
            raise ValueError("Invalid bounded memory page request.")
        params: dict[str, str | int] = {
            "conversation_id": str(conversation_id),
            "limit": limit,
        }
        if cursor is not None:
            params["cursor"] = cursor
        raw = await self._json(
            "GET",
            MEMORIES_PATH,
            expected={200},
            service_scope="memory:read",
            params=params,
        )
        try:
            if raw is None:
                raise ValueError
            page = MemoryPageDTO.model_validate_json(raw)
            if any(item.conversation_id != conversation_id for item in page.items):
                raise ValueError
            return page
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def write_memory(
        self, request: MemoryWriteDTO, idempotency_key: str
    ) -> MemoryRecordDTO:
        raw = await self._json(
            "POST",
            MEMORIES_PATH,
            expected={201},
            service_scope="memory:write",
            json=request.model_dump(mode="json"),
            headers={"Idempotency-Key": _idempotency_key(idempotency_key)},
        )
        return _memory_record(raw, request.conversation_id)

    async def correct_memory(
        self, memory_id: UUID, request: MemoryCorrectionDTO, idempotency_key: str
    ) -> MemoryRecordDTO:
        raw = await self._json(
            "PATCH",
            f"{MEMORIES_PATH}/{memory_id}",
            expected={200},
            service_scope="memory:write",
            json=request.model_dump(mode="json"),
            headers={"Idempotency-Key": _idempotency_key(idempotency_key)},
        )
        return _memory_record(raw, None)

    async def delete_memory(self, memory_id: UUID, idempotency_key: str) -> None:
        await self._json(
            "DELETE",
            f"{MEMORIES_PATH}/{memory_id}",
            expected={204},
            service_scope="memory:write",
            headers={"Idempotency-Key": _idempotency_key(idempotency_key)},
        )

    async def submit_purge(self, request: PurgeRequestDTO) -> PurgeAcknowledgementDTO:
        raw = await self._json(
            "POST",
            PURGE_PATH,
            expected={202},
            service_scope="purge:run",
            json=request.model_dump(mode="json", exclude_none=True),
        )
        try:
            if raw is None:
                raise ValueError
            result = PurgeAcknowledgementDTO.model_validate_json(raw)
            if result.purge_id != request.purge_id:
                raise ValueError
            return result
        except (ValueError, TypeError):
            raise BackendUnavailable from None

    async def read_context(
        self, request_id: UUID, conversation_id: UUID, lease_id: UUID
    ) -> bytes:
        """Call the proposed context route; backend implementation is pending."""
        return await self._json(
            "POST",
            CONTEXT_READ_PATH,
            expected={200},
            service_scope="context:read",
            json={
                "request_id": str(request_id),
                "conversation_id": str(conversation_id),
                "lease_id": str(lease_id),
            },
        )

    async def validate_citations(
        self, request: CitationValidationRequest
    ) -> CitationValidationReply:
        """Call the proposed citation route; backend implementation is pending."""
        raw = await self._json(
            "POST",
            CITATION_VALIDATE_PATH,
            expected={200},
            service_scope="sources:validate",
            json=request.model_dump(mode="json"),
        )
        try:
            if raw is None:
                raise ValueError
            reply = CitationValidationReply.model_validate_json(raw)
            if (
                reply.request_id != request.request_id
                or reply.conversation_id != request.conversation_id
            ):
                raise ValueError
            requested = {
                (item.source_id, item.source_version, item.locator, item.content_sha256)
                for item in request.citations
            }
            if any(
                (item.source_id, item.source_version, item.locator, item.content_sha256)
                not in requested
                for item in reply.eligible
            ):
                raise ValueError
            return reply
        except (ValueError, TypeError):
            raise BackendUnavailable from None


def _idempotency_key(value: str) -> str:
    if not 16 <= len(value) <= 128 or re.fullmatch(r"[\x21-\x7e]+", value) is None:
        raise ValueError("Invalid idempotency key.")
    return value


def _memory_record(raw: bytes | None, conversation_id: UUID | None) -> MemoryRecordDTO:
    try:
        if raw is None:
            raise ValueError
        record = MemoryRecordDTO.model_validate_json(raw)
        if conversation_id is not None and record.conversation_id != conversation_id:
            raise ValueError
        return record
    except (ValueError, TypeError):
        raise BackendUnavailable from None
