# Memory and conversation design

This design follows ADR-011. The backend owns conversation IDs, transcript messages, context dependency records, memory records, revisions, receipts, authorization state, tombstones, and purge status. The AI service owns retrieval intelligence only. Any AI-side index or embedding is a purgeable derivative, never canonical memory.

```mermaid
flowchart LR
  U[Authorized request] --> C[Backend checks conversation and purpose consent]
  C --> D[Backend records canonical context dependencies]
  D --> B[Bounded typed context]
  B --> I[AI retrieval and response generation]
  I --> R[Backend rechecks consent, conversation and dependencies]
  R -->|authorized| P[Atomic transcript and receipt commit]
  R -->|denied or stale| X[Discard output and deny]
  C --> M{semantic_memory consent}
  M -->|Yes| V[AI-owned retrieval intelligence over backend-owned records]
  M -->|No| S[Skip semantic lookup]
```

## Consent and access

`ai_chat`, `cycle_history_ai`, and `observation_ai` grant separate processing purposes. Persistent transcripts require separate `conversation_retention` consent. `semantic_memory`, `reminders`, and `history_retention` remain distinct and non-inheriting purposes. Missing grants deny by default. Ephemeral chat remains disabled pending separate approval.

The backend issues a request-bound RS256 delegation with a maximum 60-second lifetime. Authorization leases bind its `jti`, request ID, verified subject, conversation, purpose, and exact consent revisions. The backend rechecks current session, ownership, consent, conversation state, and context dependencies before context reads, inference, tools, memory operations, persistence, release, and replay. Model input cannot assert identity or context dependency revisions.

Withdrawal immediately denies subsequent protected operations. Turn persistence and consent changes serialize under a shared backend authorization lock. The first committed transaction is the linearization point: a withdrawal committed first blocks a turn; an already committed turn remains valid. Before response release, the backend performs another locked check; withdrawal committed before that release check causes the generated response to be discarded. Already released bytes cannot be recalled.

## Context and dependencies

Backend-selected context is limited to 12 periods, 30 symptoms, and 30 bleeding observations. The backend stores a private dependency record for each canonical record and its revision, keyed to the request, subject, and conversation. These IDs and revisions are not sent to the AI. If a source record changes, disappears, or is no longer authorized, the context is stale and the operation fails closed. The HTTP request cap is 32,768 bytes, separate from token counts. The synthetic-MVP token ceilings are 3,072 input, 1,024 generated output and 4,096 combined tokens, further reduced to fit configured model limits. Accounting includes rendered system instructions, current user input, memory, observations, retrieved evidence and provider-specific prompt overhead. Use a reliable model/revision-specific tokenizer or a documented conservative upper bound; without one, do not dispatch inference. Preserve mandatory safety instructions and current user input; reduce optional context first. If mandatory content cannot fit, return sanitized `context_budget_exceeded` without inference.

Preserve ADR-010 observation semantics: missing remains unknown; explicit zero, false, and `flow: "unknown"` remain explicit; bleeding counts and overflow require complete anchored windows; product counts identify one named product; and date-only same-day symptoms have no implied order. Notes, account IDs, canonical record IDs, period links, and cursors are excluded from AI context.

## Lifetime and deletion

Persistent conversations and transcripts require `conversation_retention` plus the applicable processing purpose. A conversation expires 30 days after creation, regardless of use. Semantic memory requires `semantic_memory`, expires by default 30 days after confirmation, and may be extended only after user confirmation to no more than 90 days after confirmation.

Chat receipts store only a keyed request fingerprint, operation scope, request/conversation identity, committed revision, outcome and expiry. They contain no health payload or response snapshot. Receipt expiry is no later than the conversation's absolute expiry (maximum 30 days), and turn plus receipt commits atomically. Replays recheck current authorization, owner, consent, conversation state and dependencies. Identical unchanged requests return the current owned result; changed requests or revisions return sanitized 409. Deleted or expired results return sanitized 410. Authorized original deletion replay returns bodyless 204. After receipt expiry, a key is no longer a replay; clients use a fresh key for a new attempt.

Deletion immediately denies access and invalidates content replay. A content-free tombstone blocks conversation-ID resurrection and supports unavailable-result responses until the original absolute expiry. Then receipts, tombstone, transcript and metadata may be physically purged. Conversation UUIDs are never reused. Withdrawal queues retryable live derivative purge with a 24-hour target; partial failures stay pending and restore must reapply tombstones before access. Proposed synthetic MVP backup expiry is 35 days. These values do not authorize production or real-data retention.

## Retrieval and citations

AI retrieval uses only backend-authorized memory records for the current subject and conversation. `semantic_memory` is required for every read and write. Memory proposals require the product's confirmation flow; model output alone cannot claim direct user provenance. Corrections invalidate dependent summaries and indexes. Citation candidates come from governed retrieval and carry source ID, version, locator and content hash only. The application checks current approval, exact source/version, source integrity and eligible retrieved content before use and again before release. Withdrawn, expired, superseded, unapproved or hash-mismatched sources are rejected.

## Service and reminders

Service calls use private networking and mutually authenticated TLS plus narrowly scoped service credentials. Delegation separately carries request authority. The backend owns reminder scheduling, idempotency, cancellation, and current consent/opt-in checks. Planning is advisory and delivery is mock-only; no live channel or notification copy is authorized.

## Remaining approval boundary

The active runtime interfaces remain unchanged until a coordinated synthetic integration transition. ADR-011 does not authorize real health-data processing, clinical use, or public deployment. Any future clinical behavior remains disabled pending qualified review. For full shared interface semantics see [ADR-011](SHARED_INTEGRATION_DECISION_PROPOSAL.md).
