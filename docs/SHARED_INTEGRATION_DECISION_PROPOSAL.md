# Shared AI and platform integration contract proposal

**Status: pending separate joint approval.** This document defines a draft interface for contract review only. It does not approve new consent purposes, real-record AI processing, persistence, notification delivery, retention durations or production service wiring. Synthetic fixtures are examples, not grants. PR #23 ratified ADR-010 observation semantics; this contract does not change those decisions.

## Purpose and consent binding

The proposed purpose registry is `ai_chat`, `cycle_history_ai`, `observation_ai`, `semantic_memory`, `reminders`, and `history_retention`, each with proposed policy version `v1`. The new AI scopes and every policy-version lifecycle remain pending approval. The existing `history_retention` scope does not authorize AI processing; memory and reminders grants do not imply chat or health-context access. No scope enables processing until separately approved and implemented by both owners.

A delegation carries a sorted `consent` revision vector of `{scope, revision, policy_version}` entries, with at most one entry per scope. The backend verifies the current session, conversation owner and affirmative current policy revision before issuing it. Both services recheck before protected reads/writes and response release. A withdrawal denies new access; a stale or unavailable check cancels in-flight provider/tool work, discards the output and blocks persistence. The proposed interface is `AuthorizationRecheckRequest` / `AuthorizationRecheckReply` in OpenAPI.

## Delegation and chat DTOs

The proposed signed profile uses the protected header `{alg: RS256, typ: sakhi-chat-delegation+jwt, kid}` and the exact `DelegationClaims` schema: `iss`, `aud`, `sub`, `act`, `scope`, `iat`, `nbf`, `exp`, `jti`, `purpose`, `consent`, `request_id`, `method`, `path`, `body_sha256`, and `idempotency_key`. For this endpoint `scope` is exactly `chat:run` and `purpose` is exactly `ai_chat`; the consent vector additionally binds each separately approved data purpose included in context. `sub`, `jti` and `request_id` use canonical lowercase UUID text, and `jti` is UUIDv4. `sub` is a canonical account UUID from backend auth; model input cannot set identity. `method` and `path` bind `POST /internal/v1/chat/messages`; `body_sha256` is SHA-256 of the exact transmitted request bytes. Proposed maximum token lifetime is 60 seconds and skew is five seconds. `kid` supports configured active/previous key overlap; removal revokes a key. Every `jti` must be atomically reserved across AI workers through expiry plus skew; unavailable replay storage fails closed. Storage choice remains pending; PostgreSQL is the current recommendation to avoid adding a dependency.

The draft internal chat interface uses `DraftInternalChatRequest` with required backend-owned `conversation_id`, `content`, and bounded `PrivateContextEnvelope`, plus `DraftInternalChatReply` with governed citations. Both schemas are explicitly draft-only; the active `aiChat` operation continues to use `ChatInput` and `InternalChatReply` with its existing request, response, error and action-grant semantics until joint approval and coordinated runtime implementation. The proposed backend interfaces are `POST /internal/v1/platform/authorization/recheck`, `POST /internal/v1/platform/conversations/{conversation_id}/turns`, `GET/POST /internal/v1/platform/memories`, `PATCH/DELETE /internal/v1/platform/memories/{memory_id}`, and `POST /internal/v1/platform/purges`. Their OpenAPI operations are proposal-only. Existing AI-owned conversation and memory paths are marked legacy synthetic interfaces and are not shared persistence.

The private context includes no account IDs, observation IDs, period links, notes or cursors. It carries trusted `as_of_utc`, at most 12 periods, 30 symptoms and 30 bleeding observations. Missing remains missing; it is not converted to zero or false. Same-day date-only symptoms have no implied order. The DTOs preserve ADR-010 bleeding completeness and named-product count constraints; the backend validates IANA offset/date consistency and same-owner period links before constructing context.

## Ownership, authorization and idempotency

The backend owns canonical conversation IDs, messages, turn receipts, memory records, authorization state and purge status. `ConversationTurnCommit` represents an atomic backend append of user and assistant messages with an expected conversation revision. The backend controls IDs and prevents duplicate turns. AI-side embeddings or indexes, if separately approved, are derivatives only and must support scoped purge. Every read, write, correction, deletion and replay rechecks session, owner and current consent.

For chat idempotency, the proposed scope is authenticated account + conversation + operation. Fingerprint the validated request, including conversation ID and context. Recheck current authorization and consent before considering a replay. An identical request against unchanged current data returns its original success result; changed fingerprint or conversation revision returns sanitized 409. Deleted or expired conversation data returns sanitized 410 `result_unavailable`, with no old content. Receipt lifetime and post-expiry reuse policy remain pending. ADR-010's seven-day receipt lifetime applies only to ratified observation mutations and is not inherited here. Clients use a fresh key for a new attempt.

## Citations, errors, retention and purge

A `GovernedCitation` contains only `source_id`, `source_version`, `locator`, and `content_sha256`. The application supplies valid references from governed retrieval; the model cannot author URLs, source metadata or quotations. The bounded `IntegrationError` codes cover authentication, authorization, stale consent, replay, idempotency conflict, unavailable conversation/result, invalid input and temporary unavailability. Responses must be no-store and must not disclose health values, identifiers, provider output or storage details.

`MemoryInterfaceRecord` carries provenance, revision and `expires_at`. This defines record metadata, not a retention duration. Exact message, memory, receipt, report and backup lifetimes remain pending joint approval. `PurgeRequest` and `PurgeAcknowledgement` define scoped purge and service acknowledgement without sensitive counts. Erasure must revoke access, prevent new work, cancel pending jobs, purge derivatives, retry partial failures and reapply tombstones on restore. Completion deadlines and backup expiry remain pending; no retention number is approved by this proposal.

## Reminder interfaces

`ReminderPlanRequest` uses an occurrence ID, kind, naive local due time, IANA zone, opt-in, current consent revision, quiet hours and backend-supplied trusted `now_utc`. `ReminderPlanReply` is advisory only through `POST /internal/v1/reminders/plan`. The backend owns durable scheduling, idempotency, cancellation and delivery through `POST /internal/v1/platform/reminder-schedules` using `ReminderScheduleRequest` / `ReminderScheduleReceipt`, with current opt-in and consent rechecked immediately before enqueue and delivery. DST gap/fold choice, channel, copy, job retention and live delivery remain pending. The AI planner never sends notifications.

## Owner split and acceptance gates

- **Person 1 / AI:** verifier, exact claim and body-binding checks, atomic replay-store adapter, strict DTO parsing, cancellation on failed recheck, governed citation validation and purge of approved AI derivatives.
- **Person 2 / platform:** consent registry and revisions, signing/key lifecycle, backend conversation and memory ownership, bounded context selection, atomic turn/idempotency receipts, authorization rechecks, erasure orchestration and reminder scheduler.
- **Both:** approve scope/policy names, retention, error mapping, every shared schema and changes to the pending interfaces before runtime work.

Synthetic contract tests must cover strict DTO/schema fixtures, ADR-010 missing/zero/false/window/product rules, bounded context, cross-account denial, stale consent and withdrawal during inference, concurrent cross-worker replay, key rotation, body/path substitution, identical and changed retries, deleted/expired conversation replay, purge retry/restore, citation forgery, reminder DST/quiet-hour cases and no-store sanitized errors. End-to-end fixtures use synthetic IDs and fake providers only. Passing these contract tests does not authorize real-user processing.

## Pending alternatives

- Replay storage: PostgreSQL is recommended; Redis remains an alternative only if measured load justifies another dependency.
- Consent binding: recommend one sorted revision vector over separate claims.
- Conversation and memory TTLs, replay receipt lifetime, backup expiry and purge completion deadline: unresolved; no numeric duration is normative here.
- Ambiguous/nonexistent local reminder time: reject and return a typed reason until a joint DST policy is approved.
- Public errors, live action grants, external providers, and notification channels: remain separately pending.
