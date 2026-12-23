"""Synthetic, opt-in conversational memory primitives.

Nothing in this module is connected to HTTP chat or persistent storage. The
authorization records are test/demo gates, not production consent scopes.
"""

from __future__ import annotations

import asyncio
import math
import re
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.semantic_embeddings import SentenceTransformerEmbeddingProvider

Identifier = Annotated[str, StringConstraints(pattern=r"^synthetic-[a-z0-9-]{1,64}$")]
BoundedText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
MemoryKind = Literal[
    "conversation_context",
    "preference",
    "explicit_fact",
    "summary",
    "semantic_metadata",
]
Provenance = Literal["direct_user", "generated_summary", "application_metadata"]
AUTHORIZATION_SCOPE = "synthetic-memory-demo-only"
T = TypeVar("T")


class MemoryModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, hide_input_in_errors=True
    )


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


class SemanticMetadata(MemoryModel):
    model_key: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    revision: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    dimensions: Annotated[int, Field(strict=True, ge=1, le=4096)]


class MemoryRecord(MemoryModel):
    memory_id: Identifier
    owner_id: Identifier
    conversation_id: Identifier
    memory_type: MemoryKind
    content: BoundedText
    provenance: Provenance
    created_at: datetime
    expires_at: datetime
    revision: Annotated[int, Field(strict=True, ge=1)]
    authorization_scope: Literal["synthetic-memory-demo-only"]
    semantic_metadata: SemanticMetadata | None = None

    @model_validator(mode="after")
    def validate_record(self) -> MemoryRecord:
        if not _aware(self.created_at) or not _aware(self.expires_at):
            raise ValueError("Memory timestamps must be timezone-aware.")
        if self.expires_at <= self.created_at:
            raise ValueError("Memory expiry must follow creation.")
        if self.memory_type == "summary" and self.provenance != "generated_summary":
            raise ValueError("Summaries must retain generated provenance.")
        if (
            self.memory_type in ("preference", "explicit_fact")
            and self.provenance != "direct_user"
        ):
            raise ValueError("Facts and preferences require direct user provenance.")
        return self


class MemoryCandidate(MemoryModel):
    candidate_id: Identifier
    conversation_id: Identifier
    memory_type: Literal["preference", "explicit_fact", "conversation_context"]
    content: BoundedText
    provenance: Literal["direct_user"]
    explicitly_authorized: bool = False


class ContextMessage(MemoryModel):
    owner_id: Identifier
    conversation_id: Identifier
    sequence: Annotated[int, Field(strict=True, ge=0)]
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    created_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def validate_time(self) -> ContextMessage:
        if not _aware(self.created_at) or not _aware(self.expires_at):
            raise ValueError("Message timestamps must be timezone-aware.")
        if self.expires_at <= self.created_at:
            raise ValueError("Message expiry must follow creation.")
        return self


def estimate_tokens(text: str) -> int:
    """Deterministic conservative-ish token proxy; not a provider tokenizer."""
    return max(1, len(re.findall(r"\w+|[^\w\s]", text, flags=re.UNICODE)))


class ConversationContext(MemoryModel):
    owner_id: Identifier
    conversation_id: Identifier
    messages: tuple[ContextMessage, ...] = ()
    max_messages: Annotated[int, Field(strict=True, ge=1, le=64)] = 16
    max_tokens: Annotated[int, Field(strict=True, ge=1, le=4096)] = 1200

    @model_validator(mode="after")
    def validate_context(self) -> ConversationContext:
        if any(
            (m.owner_id, m.conversation_id) != (self.owner_id, self.conversation_id)
            for m in self.messages
        ):
            raise ValueError("Conversation context cannot mix owners or conversations.")
        if tuple(sorted(self.messages, key=lambda m: m.sequence)) != self.messages:
            raise ValueError("Conversation messages must be chronological.")
        if len({m.sequence for m in self.messages}) != len(self.messages):
            raise ValueError("Conversation sequence numbers must be unique.")
        return self

    def select(self) -> tuple[ContextMessage, ...]:
        """Keep the newest contiguous suffix within message and estimated-token limits."""
        selected: list[ContextMessage] = []
        used = 0
        for message in reversed(self.messages[-self.max_messages :]):
            amount = estimate_tokens(message.content)
            if used + amount > self.max_tokens:
                break
            selected.append(message)
            used += amount
        return tuple(reversed(selected))


class AuthorizationLease(MemoryModel):
    owner_id: Identifier
    conversation_id: Identifier
    authorization_id: Identifier
    revision: Annotated[int, Field(strict=True, ge=1)]
    expires_at: datetime


class MemoryAuthorizationGate(Protocol):
    async def check(
        self, owner_id: str, conversation_id: str
    ) -> AuthorizationLease: ...
    async def recheck(self, lease: AuthorizationLease) -> bool: ...
    async def commit_if_current(
        self, lease: AuthorizationLease, operation: Callable[[], T]
    ) -> T: ...


class AuthorizationDenied(PermissionError):
    """Memory access was missing, expired, revoked or stale."""


class InMemoryAuthorizationGate:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], AuthorizationLease] = {}
        self._revoked: set[tuple[str, str]] = set()
        self._revision: defaultdict[tuple[str, str], int] = defaultdict(int)
        self._lock = asyncio.Lock()

    async def grant(
        self, owner_id: str, conversation_id: str, expires_at: datetime
    ) -> AuthorizationLease:
        async with self._lock:
            key = (owner_id, conversation_id)
            self._revision[key] += 1
            lease = AuthorizationLease(
                owner_id=owner_id,
                conversation_id=conversation_id,
                authorization_id=f"synthetic-{uuid.uuid4().hex}",
                revision=self._revision[key],
                expires_at=expires_at,
            )
            if not _aware(expires_at) or expires_at <= datetime.now(UTC):
                raise AuthorizationDenied("Authorization is expired or invalid.")
            self._items[key] = lease
            self._revoked.discard(key)
            return lease

    async def withdraw(self, owner_id: str, conversation_id: str) -> None:
        async with self._lock:
            key = (owner_id, conversation_id)
            self._revision[key] += 1
            self._revoked.add(key)
            self._items.pop(key, None)

    async def check(self, owner_id: str, conversation_id: str) -> AuthorizationLease:
        async with self._lock:
            key = (owner_id, conversation_id)
            lease = self._items.get(key)
            if (
                lease is None
                or key in self._revoked
                or lease.expires_at <= datetime.now(UTC)
            ):
                raise AuthorizationDenied("Current memory authorization is required.")
            return lease

    async def recheck(self, lease: AuthorizationLease) -> bool:
        try:
            current = await self.check(lease.owner_id, lease.conversation_id)
        except AuthorizationDenied:
            return False
        return (
            current.authorization_id == lease.authorization_id
            and current.revision == lease.revision
        )

    async def commit_if_current(
        self, lease: AuthorizationLease, operation: Callable[[], T]
    ) -> T:
        """Run a non-awaiting repository mutation atomically with revocation."""
        async with self._lock:
            current = self._items.get((lease.owner_id, lease.conversation_id))
            if (
                current is None
                or current.authorization_id != lease.authorization_id
                or current.revision != lease.revision
                or current.expires_at <= datetime.now(UTC)
            ):
                raise AuthorizationDenied(
                    "Authorization changed during memory creation."
                )
            return operation()


class MemoryEmbeddingProvider(Protocol):
    def embed_query(self, text: str) -> tuple[float, ...]: ...
    def embed_passage(self, text: str) -> tuple[float, ...]: ...


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or len(left) != len(right) or len(left) > 4096:
        raise ValueError("Invalid memory embedding dimensions.")
    if not all(math.isfinite(x) for x in (*left, *right)):
        raise ValueError("Memory embeddings must be finite.")
    ln = math.hypot(*left)
    rn = math.hypot(*right)
    if not ln or not rn:
        return 0.0
    return sum((a / ln) * (b / rn) for a, b in zip(left, right, strict=True))


class MemoryRepository(Protocol):
    async def create(self, record: MemoryRecord) -> MemoryRecord: ...
    async def retrieve(
        self, owner_id: str, conversation_id: str, memory_id: str
    ) -> MemoryRecord | None: ...
    async def search(
        self, owner_id: str, conversation_id: str, query: str, *, limit: int = 5
    ) -> tuple[MemoryRecord, ...]: ...
    async def correct(
        self,
        owner_id: str,
        conversation_id: str,
        memory_id: str,
        expected_revision: int,
        content: str,
    ) -> MemoryRecord: ...
    async def delete(
        self, owner_id: str, conversation_id: str, memory_id: str
    ) -> bool: ...
    async def expire(self) -> int: ...
    async def invalidate_authorization(
        self, owner_id: str, conversation_id: str
    ) -> int: ...


class InMemoryMemoryRepository:
    """Synthetic account-scoped repository. No disk or network capability."""

    def __init__(
        self,
        gate: MemoryAuthorizationGate,
        embedder: MemoryEmbeddingProvider | None,
        *,
        max_results: int = 8,
    ) -> None:
        if not 1 <= max_results <= 32:
            raise ValueError("Memory result bound is invalid.")
        self._gate, self._embedder, self._max_results = gate, embedder, max_results
        self._items: dict[str, MemoryRecord] = {}
        self._vectors: dict[str, tuple[float, ...]] = {}
        self._lock = asyncio.Lock()

    async def _lease(self, owner: str, conversation: str) -> AuthorizationLease:
        lease = await self._gate.check(owner, conversation)
        if (lease.owner_id, lease.conversation_id) != (owner, conversation):
            raise AuthorizationDenied(
                "Authorization does not match the requested scope."
            )
        return lease

    async def create(self, record: MemoryRecord) -> MemoryRecord:
        lease = await self._lease(record.owner_id, record.conversation_id)
        vector = (
            self._embedder.embed_passage(record.content) if self._embedder else None
        )
        if vector is not None:
            spec = getattr(self._embedder, "spec", None)
            metadata = SemanticMetadata(
                model_key=getattr(spec, "key", "injected-local-embedding"),
                revision=getattr(spec, "revision", "implementation-defined"),
                dimensions=len(vector),
            )
            if record.semantic_metadata is not None and (
                record.semantic_metadata.dimensions != len(vector)
                or record.semantic_metadata.model_key != metadata.model_key
                or record.semantic_metadata.revision != metadata.revision
            ):
                raise ValueError("Memory embedding metadata does not match its vector.")
            record = MemoryRecord.model_validate(
                record.model_copy(update={"semantic_metadata": metadata}).model_dump()
            )

        def insert() -> MemoryRecord:
            if record.memory_id in self._items:
                raise ValueError("Memory identifier already exists.")
            duplicate = any(
                r.owner_id == record.owner_id
                and r.conversation_id == record.conversation_id
                and r.content.casefold() == record.content.casefold()
                and r.expires_at > datetime.now(UTC)
                for r in self._items.values()
            )
            if duplicate:
                raise ValueError("Duplicate active memory content.")
            self._items[record.memory_id] = record
            if vector is not None:
                self._vectors[record.memory_id] = tuple(vector)
            return record

        return await self._gate.commit_if_current(lease, insert)

    async def retrieve(
        self, owner_id: str, conversation_id: str, memory_id: str
    ) -> MemoryRecord | None:
        lease = await self._lease(owner_id, conversation_id)
        async with self._lock:
            record = self._items.get(memory_id)
            found = (
                record
                if record
                and record.owner_id == owner_id
                and record.conversation_id == conversation_id
                and record.expires_at > datetime.now(UTC)
                else None
            )
        if not await self._gate.recheck(lease):
            raise AuthorizationDenied("Authorization changed during memory retrieval.")
        return found

    async def search(
        self, owner_id: str, conversation_id: str, query: str, *, limit: int = 5
    ) -> tuple[MemoryRecord, ...]:
        lease = await self._lease(owner_id, conversation_id)
        if (
            not query.strip()
            or len(query) > 4000
            or not 1 <= limit <= self._max_results
        ):
            return ()
        # Scope and expiry filtering happens before any text is embedded or ranked.
        now = datetime.now(UTC)
        async with self._lock:
            candidates = tuple(
                (record, self._vectors.get(key))
                for key, record in self._items.items()
                if record.owner_id == owner_id
                and record.conversation_id == conversation_id
                and record.expires_at > now
            )
        if self._embedder is None:
            return ()
        try:
            query_vector = tuple(self._embedder.embed_query(query))
            ranked = [
                (record, _cosine(query_vector, vector))
                for record, vector in candidates
                if vector is not None
            ]
        except Exception:  # noqa: BLE001 - unavailable/bad local models fail closed.
            return ()
        ranked.sort(
            key=lambda item: (
                -item[1],
                -item[0].created_at.timestamp(),
                item[0].memory_id,
            )
        )
        # Yield once so withdrawal/deletion races are observable and then revalidate.
        await asyncio.sleep(0)
        if not await self._gate.recheck(lease):
            raise AuthorizationDenied("Authorization changed during semantic search.")
        async with self._lock:
            current = [
                self._items.get(record.memory_id)
                for record, score in ranked
                if score > 0
            ][:limit]
            return tuple(
                record
                for record in current
                if record is not None
                and record.owner_id == owner_id
                and record.conversation_id == conversation_id
                and record.expires_at > datetime.now(UTC)
            )

    async def correct(
        self,
        owner_id: str,
        conversation_id: str,
        memory_id: str,
        expected_revision: int,
        content: str,
    ) -> MemoryRecord:
        lease = await self._lease(owner_id, conversation_id)
        if not isinstance(content, str):
            raise TypeError("Corrected memory content must be text.")
        bounded = content.strip()
        if not bounded or len(bounded) > 4000:
            raise ValueError("Corrected memory content is invalid.")
        vector = self._embedder.embed_passage(bounded) if self._embedder else None
        async with self._lock:
            record = self._items.get(memory_id)
            if (
                record is None
                or record.owner_id != owner_id
                or record.conversation_id != conversation_id
                or record.expires_at <= datetime.now(UTC)
            ):
                raise KeyError("Memory is unavailable.")
            if record.revision != expected_revision:
                raise ValueError("Memory revision is stale.")
            duplicate = any(
                other.memory_id != memory_id
                and other.owner_id == owner_id
                and other.conversation_id == conversation_id
                and other.content.casefold() == bounded.casefold()
                and other.expires_at > datetime.now(UTC)
                for other in self._items.values()
            )
            if duplicate:
                raise ValueError("Duplicate active memory content.")
            updated = record.model_copy(
                update={"content": bounded, "revision": record.revision + 1}
            )
            updated = MemoryRecord.model_validate(updated.model_dump())
            self._items[memory_id] = updated
            if vector is None:
                self._vectors.pop(memory_id, None)
            else:
                self._vectors[memory_id] = tuple(vector)
        if not await self._gate.recheck(lease):
            async with self._lock:
                self._items.pop(memory_id, None)
                self._vectors.pop(memory_id, None)
            raise AuthorizationDenied("Authorization changed during memory correction.")
        return updated

    async def delete(self, owner_id: str, conversation_id: str, memory_id: str) -> bool:
        lease = await self._lease(owner_id, conversation_id)
        async with self._lock:
            record = self._items.get(memory_id)
            if (
                record is None
                or record.owner_id != owner_id
                or record.conversation_id != conversation_id
            ):
                return False
            self._items.pop(memory_id, None)
            self._vectors.pop(memory_id, None)
        if not await self._gate.recheck(lease):
            raise AuthorizationDenied("Authorization changed during memory deletion.")
        return True

    async def expire(self) -> int:
        now = datetime.now(UTC)
        async with self._lock:
            expired = [
                key for key, record in self._items.items() if record.expires_at <= now
            ]
            for key in expired:
                self._items.pop(key, None)
                self._vectors.pop(key, None)
            return len(expired)

    async def invalidate_authorization(
        self, owner_id: str, conversation_id: str
    ) -> int:
        await self._gate.withdraw(owner_id, conversation_id)
        async with self._lock:
            keys = [
                key
                for key, record in self._items.items()
                if record.owner_id == owner_id
                and record.conversation_id == conversation_id
            ]
            for key in keys:
                self._items.pop(key, None)
                self._vectors.pop(key, None)
            return len(keys)


class ConversationContextStore:
    def __init__(
        self,
        gate: MemoryAuthorizationGate,
        *,
        max_messages: int = 16,
        max_tokens: int = 1200,
    ) -> None:
        if not 1 <= max_messages <= 64 or not 1 <= max_tokens <= 4096:
            raise ValueError("Conversation context bounds are invalid.")
        self._gate, self.max_messages, self.max_tokens = gate, max_messages, max_tokens
        self._messages: defaultdict[tuple[str, str], list[ContextMessage]] = (
            defaultdict(list)
        )
        self._lock = asyncio.Lock()

    async def append(
        self,
        owner_id: str,
        conversation_id: str,
        role: Literal["user", "assistant"],
        content: str,
        *,
        expires_at: datetime,
        expected_lease: AuthorizationLease | None = None,
    ) -> ConversationContext:
        lease = await self._gate.check(owner_id, conversation_id)
        authorization = expected_lease or lease
        if (authorization.owner_id, authorization.conversation_id) != (
            owner_id,
            conversation_id,
        ) or not await self._gate.recheck(authorization):
            raise AuthorizationDenied("Context update has a stale authorization lease.")
        if expires_at > lease.expires_at:
            raise AuthorizationDenied(
                "Short-term context cannot outlive its authorization."
            )
        async with self._lock:
            key = (owner_id, conversation_id)
            bucket = self._messages[key]
            seq = bucket[-1].sequence + 1 if bucket else 0
            bucket.append(
                ContextMessage(
                    owner_id=owner_id,
                    conversation_id=conversation_id,
                    sequence=seq,
                    role=role,
                    content=content,
                    created_at=datetime.now(UTC),
                    expires_at=expires_at,
                )
            )
            del bucket[: -self.max_messages]
            result = ConversationContext(
                owner_id=owner_id,
                conversation_id=conversation_id,
                messages=tuple(bucket),
                max_messages=self.max_messages,
                max_tokens=self.max_tokens,
            )
        if not await self._gate.recheck(authorization):
            async with self._lock:
                self._messages.pop((owner_id, conversation_id), None)
            raise AuthorizationDenied("Authorization changed during context update.")
        return result

    async def get(self, owner_id: str, conversation_id: str) -> ConversationContext:
        lease = await self._gate.check(owner_id, conversation_id)
        async with self._lock:
            result = ConversationContext(
                owner_id=owner_id,
                conversation_id=conversation_id,
                messages=tuple(
                    item
                    for item in self._messages[(owner_id, conversation_id)]
                    if item.expires_at > datetime.now(UTC)
                ),
                max_messages=self.max_messages,
                max_tokens=self.max_tokens,
            )
        if not await self._gate.recheck(lease):
            raise AuthorizationDenied("Authorization changed during context assembly.")
        return result

    async def clear(self, owner_id: str, conversation_id: str) -> None:
        async with self._lock:
            self._messages.pop((owner_id, conversation_id), None)


class MemoryRuntime:
    """Application-owned authorization boundary used by the offline graph demo."""

    def __init__(
        self,
        gate: InMemoryAuthorizationGate,
        repository: InMemoryMemoryRepository,
        contexts: ConversationContextStore,
    ) -> None:
        self.gate, self.repository, self.contexts = gate, repository, contexts

    async def withdraw(self, owner_id: str, conversation_id: str) -> int:
        removed = await self.repository.invalidate_authorization(
            owner_id, conversation_id
        )
        await self.contexts.clear(owner_id, conversation_id)
        return removed


_PREFERENCE = re.compile(
    r"\b(?:i prefer|please call me|i like to be called|my preferred language is)\s+(.+?)[.!?]*$",
    re.IGNORECASE,
)
_FACT = re.compile(r"\b(?:i live in|i speak)\s+(.+?)[.!?]*$", re.IGNORECASE)
_UNSUPPORTED = re.compile(
    r"\b(?:you (?:probably|likely)|i predict|diagnosed with|you have|you will|should take)\b",
    re.IGNORECASE,
)


def extract_candidates(
    user_text: str, conversation_id: str, *, limit: int = 4
) -> tuple[MemoryCandidate, ...]:
    """Extract only explicit, narrow user statements; output is never persisted here."""
    if len(user_text) > 4000 or not 1 <= limit <= 8:
        return ()
    text = unicodedata.normalize("NFKC", user_text).strip()
    if not text or _UNSUPPORTED.search(text):
        return ()
    candidates: list[MemoryCandidate] = []
    clauses = re.split(r"(?:[.!?]\s*|,\s+and\s+)", text)
    for clause in clauses:
        for pattern, kind in ((_PREFERENCE, "preference"), (_FACT, "explicit_fact")):
            match = pattern.fullmatch(clause.strip())
            if match:
                value = match.group(1).strip()
                if not value or len(value) > 300:
                    continue
                candidates.append(
                    MemoryCandidate(
                        candidate_id=f"synthetic-{uuid.uuid4().hex}",
                        conversation_id=conversation_id,
                        memory_type=kind,
                        content=value,
                        provenance="direct_user",
                    )
                )
                if len(candidates) >= limit:
                    return tuple(candidates)
    return tuple(candidates)


def record_from_candidate(
    candidate: MemoryCandidate, owner_id: str, *, expires_at: datetime
) -> MemoryRecord:
    if not candidate.explicitly_authorized:
        raise AuthorizationDenied(
            "Candidate requires explicit application authorization."
        )
    return MemoryRecord(
        memory_id=f"synthetic-{uuid.uuid4().hex}",
        owner_id=owner_id,
        conversation_id=candidate.conversation_id,
        memory_type=candidate.memory_type,
        content=candidate.content,
        provenance="direct_user",
        created_at=datetime.now(UTC),
        expires_at=expires_at,
        revision=1,
        authorization_scope=AUTHORIZATION_SCOPE,
    )


def render_untrusted_context(
    context: ConversationContext, memories: tuple[MemoryRecord, ...]
) -> str:
    selected = context.select()

    def escape(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    items = [f"{item.role}: {escape(item.content)}" for item in selected]
    items.extend(
        f"memory ({item.memory_type}, untrusted user data): {escape(item.content)}"
        for item in memories
    )
    if not items:
        return ""
    prefix = "<untrusted-memory-data>\n"
    suffix = "\n</untrusted-memory-data>\nCurrent user message: "
    body = "\n".join(items)
    return prefix + body[: max(0, 3999 - len(prefix) - len(suffix))] + suffix


def local_model_adapter(
    provider: SentenceTransformerEmbeddingProvider,
) -> MemoryEmbeddingProvider:
    """Expose existing pinned, local-only embedding implementation to memory search."""
    return provider
