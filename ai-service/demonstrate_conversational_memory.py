"""Offline synthetic memory walkthrough; no providers, files or network."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.conversational_memory import (
    AUTHORIZATION_SCOPE,
    ConversationContextStore,
    InMemoryAuthorizationGate,
    InMemoryMemoryRepository,
    MemoryRecord,
    MemoryRuntime,
    extract_candidates,
    record_from_candidate,
)


class DemoEmbedding:
    """Tiny deterministic toy vectors used only by this demonstration."""

    vocabulary = ("hindi", "english", "morning", "city", "pune", "mumbai")

    def _embed(self, text: str) -> tuple[float, ...]:
        lowered = text.casefold()
        return tuple(float(word in lowered) for word in self.vocabulary)

    def embed_query(self, text: str) -> tuple[float, ...]:
        return self._embed(text)

    def embed_passage(self, text: str) -> tuple[float, ...]:
        return self._embed(text)


async def demonstrate() -> dict[str, object]:
    gate = InMemoryAuthorizationGate()
    repository = InMemoryMemoryRepository(gate, DemoEmbedding())
    contexts = ConversationContextStore(gate, max_messages=8, max_tokens=120)
    runtime = MemoryRuntime(gate, repository, contexts)
    expiry = datetime.now(UTC) + timedelta(days=2)  # demo input, not a retention policy
    await gate.grant("synthetic-account-a", "synthetic-conversation-a", expiry)
    await contexts.append(
        "synthetic-account-a",
        "synthetic-conversation-a",
        "user",
        "Please keep this chat brief.",
        expires_at=expiry,
    )
    context_seen = (
        await contexts.get("synthetic-account-a", "synthetic-conversation-a")
    ).select()

    extracted = extract_candidates(
        "I prefer Hindi, and I live in Pune.", "synthetic-conversation-a"
    )
    preference = next(item for item in extracted if item.memory_type == "preference")
    preference = preference.model_copy(update={"explicitly_authorized": True})
    saved_preference = record_from_candidate(
        preference, "synthetic-account-a", expires_at=expiry
    )
    await repository.create(saved_preference)

    fact = MemoryRecord(
        memory_id="synthetic-outdated-fact",
        owner_id="synthetic-account-a",
        conversation_id="synthetic-conversation-a",
        memory_type="explicit_fact",
        content="Pune",
        provenance="direct_user",
        created_at=datetime.now(UTC),
        expires_at=expiry,
        revision=1,
        authorization_scope=AUTHORIZATION_SCOPE,
    )
    await repository.create(fact)
    retrieved = await repository.search(
        "synthetic-account-a",
        "synthetic-conversation-a",
        "preferred language Hindi",
        limit=3,
    )
    corrected = await repository.correct(
        "synthetic-account-a", "synthetic-conversation-a", fact.memory_id, 1, "Mumbai"
    )

    await gate.grant("synthetic-account-b", "synthetic-conversation-b", expiry)
    isolated = await repository.search(
        "synthetic-account-b", "synthetic-conversation-b", "Hindi", limit=3
    )
    deleted = await repository.delete(
        "synthetic-account-a", "synthetic-conversation-a", saved_preference.memory_id
    )
    withdrawn = await runtime.withdraw(
        "synthetic-account-a", "synthetic-conversation-a"
    )

    try:
        await repository.search(
            "synthetic-account-a", "synthetic-conversation-a", "Hindi", limit=3
        )
    except PermissionError:
        withdrawal_denied = True
    else:
        withdrawal_denied = False

    temporary = extract_candidates(
        "Today is busy; I may reply later.", "synthetic-conversation-a"
    )
    return {
        "short_term_context": [item.content for item in context_seen],
        "explicit_preference_saved_after_app_authorization": saved_preference.content,
        "relevant_memory_retrieval": [item.content for item in retrieved],
        "corrected_fact": {"value": corrected.content, "revision": corrected.revision},
        "cross_account_search_results": len(isolated),
        "memory_deleted": deleted,
        "withdrawn_records_invalidated": withdrawn,
        "access_after_withdrawal_denied": withdrawal_denied,
        "temporary_context_long_term_candidates": len(temporary),
        "personal_data_sent_to_provider": False,
    }


if __name__ == "__main__":
    for key, value in asyncio.run(demonstrate()).items():
        print(f"{key}: {value}")
