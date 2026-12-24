# AI runtime integration checkpoint

## Approval boundary

The requested feature branch remains at orchestration commit `3ee7fdb`. Cached
`origin/develop` at `fb07079` was verified to contain PR #23 and PR #31; no
develop merge was made. The existing orchestration facade and its tests are
preserved.

ADR-010's observation meanings are ratified. They govern synthetic symptom and
bleeding analytics: omission remains unknown; explicit zero, false, and
`flow: unknown` remain distinct; count and overflow comparisons require valid
complete windows; named product counts remain scoped to actual replacement
events; and date-only same-day observations have no inferred order.

ADR-011 is still pending separate joint approval. Its new purpose registry,
consent revision vector, body-bound delegation claims, cross-worker replay
store, platform-owned context/conversation/memory routes, purge behavior and
reminder scheduling are proposals. The active `aiChat` DTO and existing
runtime behavior remain in force. No draft schema or proposed purpose is
activated here.

## Implemented AI-owned behavior

`app/orchestration.py` composes current-input urgent-first routing, strict
structured tool execution, bounded inference, existing governed retrieval and
citation checks, cycle/symptom/bleeding analytics, monitoring, planning-only
reminders, and conversation memory retrieval. Its adapters are injectable
synthetic test doubles. Identity is supplied by the test harness, memory
results are checked against the exact owner and conversation, and authorization
is rechecked before inference and response release. It has no persistence,
message-write, delivery or canonical database adapter.

The normal authenticated HTTP route remains on the current `ChatInput` /
`ChatReply` path. The application does not install a verifier by default, so
requests fail closed unless an isolated test app supplies one. The old verifier
and in-memory replay store retain their existing profile and are not represented
as the unratified ADR-011 profile.

## Verification coverage and gaps

| Requested area | Verified existing coverage | Cross-service status |
| --- | --- | --- |
| Invalid, expired and replayed delegation | Signed-token tests cover malformed claims/signatures, expiry, replay, rotation overlap and unavailable replay storage. | Existing local verifier profile only. |
| Request substitution | Bounded-body and strict DTO tests cover malformed or oversized input. | Exact transmitted-body-to-token binding is absent and blocked by pending ADR-011. |
| Cross-account/conversation isolation | Memory unit and orchestration tests cover owner, conversation, expiry, deletion, withdrawal and cross-conversation result rejection. | Process-local synthetic adapters only. |
| Consent withdrawal races | Memory and orchestration tests withdraw during search/generation and block stale output. | No backend authorization-recheck interface is ratified or available. |
| Context bounds and observation validation | History adapter caps at 12; strict analytics tests cover missing/zero/false/unknown, complete windows, named products and chronology. | Test fixtures only; no backend context endpoint is integrated. |
| Citation forgery and source withdrawal | Retrieval tests reject forged chunk/body/source metadata and recheck withdrawn sources before rendering. | Governed local synthetic source registry only. |
| Provider failure and timeout | Chat, inference and orchestration tests verify cancellation, late-result rejection and safe fallback. | No live provider is used by these tests. |
| Memory expiry and deletion | Memory tests cover expiry, delete, invalidation and authorization rechecks. | Existing process-local memory only; approved retention/purge interface is unavailable. |
| Reminder cancellation | Local planner and mock delivery tests cover consent cancellation, expiry and duplicate execution. | Planning only; no scheduler or external delivery. |
| Unauthorized external calls | Mock provider and offline demonstrations run without network calls; no notification transport exists. | No production external-call integration. |

Exact request-body binding, shared atomic replay storage, backend signing and
rotation, purpose-specific consent, backend-owned bounded context and memory,
authorization rechecks, durable retention/purge, and combined-service race tests
remain blocked until ADR-011 is jointly ratified and Person 2 interfaces are
available. These gaps prevent claiming combined PR readiness or full
cross-service verification. No clinical predictions or real-user processing
are enabled.
