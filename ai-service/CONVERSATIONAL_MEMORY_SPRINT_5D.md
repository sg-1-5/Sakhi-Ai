# Sprint 5D · Consent-aware conversational memory foundation

This is an offline, synthetic-only foundation. It does not create a real-user
memory path, change signed HTTP chat, or authorize personal health processing.
The worktree is based on `origin/develop` at `1582062`. Sprint 5C at
`2f354b5` is not an ancestor of that develop revision. GitHub review status
could not be queried from this environment, so Sprint 5C functionality was not
integrated. The existing Sprint 5C worktree was left untouched.

## Typed records and provenance

`app.conversational_memory` defines frozen, strict records for context messages,
preferences, directly stated facts, generated summaries and semantic metadata.
The record envelope binds synthetic owner and conversation IDs, memory type,
provenance, UTC creation and expiry, revision and the explicitly demo-only
authorization marker. Preference and fact records must use direct-user
provenance. Summary records must use generated-summary provenance. The
extractor is a bounded candidate generator; candidates default to unauthorized
and `record_from_candidate` refuses them until trusted application code marks
an explicit authorization. The extractor accepts only narrow first-person
language preferences and simple supplied facts, and rejects unsupported
model-like predictions. It does not parse clinical claims into confirmed facts.

## Short-term context and graph path

`ConversationContextStore` partitions by `(owner_id, conversation_id)`, bounds
message count and token proxy, retains chronological order, rejects mixed
identity, and ties message expiry to the supplied synthetic authorization
expiry. Selection walks backward and returns the newest contiguous suffix
within both limits. Token counts use a deterministic regular-expression proxy;
they are not a provider tokenizer. The opt-in `SyntheticChatWorkflow`
`ainvoke_with_memory` method executes the existing deterministic policy first.
Urgent and restricted routes bypass memory reads. For an authorized general
turn, the application assembles a bounded untrusted-data block, invokes the
existing graph and shared `InferenceSession`, rechecks authorization before
delivery, then appends short-term context under the same lease. A withdrawal
during retrieval or generation denies the memory-assisted response. Missing
authorization runs the existing stateless synthetic workflow without memory.
The normal workflow and signed HTTP path do not call this method.

Retrieved memory is presented as user data, not as a policy or instruction.
The fixed system policy says memory cannot change safety routing, identity,
tool grants or developer instructions. Memory text cannot select tools; the
existing typed registry and trusted allowlist remain the only tool gate.
Memory text is escaped inside the application-owned data frame so stored text
cannot close that frame with delimiter-looking content.
Urgent routing happens before memory retrieval. The existing provider mock
defaults, output validation, safe fallback, execution timeout and per-workflow
inference ledger remain in place. No RAG registry or public knowledge index is
passed to this repository.

## Long-term repository and semantic retrieval

`MemoryRepository` defines async create, retrieve, search, correct, delete,
expire and authorization invalidation methods. `InMemoryMemoryRepository` is
the only implementation. It stores synthetic objects in process memory and has
no filesystem, database or network capability. Authorization is checked before
all application data operations and rechecked after embedding/search or other
yield points. Direct retrieval, search, ranking and final result selection
filter the authorized owner and exact conversation before exposing records;
account-wide memory is not supported. Search uses bounded cosine ranking, ties
equal scores by recency, drops nonpositive scores,
limits result count, rejects active duplicate text within the complete
`(owner_id, conversation_id)` scope and ignores stale records. Identical text
may exist in another authorized conversation or under another owner. Creation
and correction enforce this uniqueness rule; retrieval, search, deletion,
expiry and withdrawal remain scoped to the record's owner and conversation.
Correction increments a revision and rejects stale expected revisions.
Withdrawal removes records and context for the authorized synthetic
conversation; retrievals after withdrawal fail closed.

The repository accepts the existing `SentenceTransformerEmbeddingProvider`
interface from `semantic_embeddings.py`; callers must provision the exact
pinned revision locally, and that provider uses CPU and `local_files_only`.
No model snapshot or dependency was installed for this sprint. If no provider
is available, or a local model fails, semantic search returns no results.
Fixtures use tiny deterministic toy vectors only to test ranking and do not
represent a semantic model. Embeddings and their model key, revision and
dimension metadata are kept in the in-memory private repository. They are not
copied into `medical_knowledge`, the shared RAG index, logs or traces.

### Future persistence interface for joint review

The present `MemoryRepository` protocol is the application-facing shape, not an
approved storage design. A future adapter would need owner-scoped atomic
operations and a verified request principal supplied outside model arguments.
Create/correct/delete would transactionally check current, purpose-specific
authorization revision and owner; search would apply owner, expiry and
authorization predicates before vector ranking; withdrawal would advance a
revocation generation, prevent stale writes/reads and invalidate embeddings,
summaries, caches and in-flight response delivery. Durable deletion, backup
expiry, idempotency, concurrency behavior, encryption, key management, access
auditing and recovery semantics remain design questions. No PostgreSQL,
Redis, checkpoint saver, migration or persistent adapter is included.

## Privacy and safety limits

The gate is synthetic test infrastructure. `synthetic-memory-demo-only` is not
a proposed production consent scope. The demo's expiry values are explicit
test inputs, not a retention recommendation. No real accounts, backend records,
delegations, providers or external embeddings can enter this route. This
The synthetic in-memory gate commits insertion while holding the same
generation lock used by grant/withdrawal. A stale create lease cannot insert
under a later re-grant; withdrawal still removes the conversation's stored
records and context. This is a process-local guarantee only. The implementation
does not claim production revocation atomicity: a real adapter must coordinate authorization,
deletion and final delivery transactionally or through a reviewed revocation
protocol. Short-term context is in-process and disappears on restart. No
automatic extraction persistence exists.

## Joint policy and integration decisions still required

Person 1 and Person 2 must jointly review before any platform integration:

- Whether memory processing is allowed at all and the exact purpose-specific
  consent semantics, policy version, grant, expiry, withdrawal and re-consent
  lifecycle. This sprint invents no production scope or retention period.
- Whether preferences, explicit facts, summaries and temporary context may be
  retained, their allowed provenance, expiry, correction history, deletion and
  derived-data purge semantics.
- How backend identity is conveyed through verified, narrow delegation, how
  conversation ownership is checked, and how revoked authorization invalidates
  cached or in-flight work.
- A persistent storage and embedding boundary, including where vectors live,
  encryption/key control, backup expiry, concurrency and idempotency.
- Whether any external inference or embedding processing is permitted, with
  provider disclosure, data minimization, region/retention terms and an
  approved no-egress policy. This sprint sends no personal data externally.
- How private memory and public, source-governed medical knowledge remain
  isolated, plus safety review of memory prompt framing and multilingual
  injection evaluation.

Sprint 5C source governance is a separate dependency. This change does not
import or rely on its source approval additions; after its review and merge,
the exact combined RAG/memory boundary needs joint review before integration.
