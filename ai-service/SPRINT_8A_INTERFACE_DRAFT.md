# Sprint 8A authenticated mock chat interface draft

**Status: AI-side proposal for Person 2 review. Not a shared contract and not runtime-active.**

This draft applies ADR-011 to authenticated synthetic mock chat only. It does not authorize ephemeral chat, real health data, external inference, or runtime activation. ADR-011 says ephemeral chat remains disabled pending separate approval. A persistent conversation therefore requires both `ai_chat` and `conversation_retention` grants.

## Proposed HTTP operation

- Backend sends `POST /internal/v1/chat/messages` over the coordinated private service channel.
- `Content-Type: application/json`; no content encoding or intermediary JSON reserialization after signing.
- Body is the exact UTF-8 JSON byte sequence validated as `ChatInput`; maximum 32,768 bytes.
- `Idempotency-Key` is 16–128 visible ASCII characters and is stable across retries of the same operation.
- The existing strict typed mock reply and sanitized error envelope remain the response shape. Mock is the only runtime provider.
- Backend owns conversation IDs, session/account authorization, current consent checks, operation idempotency receipts, and response-release authorization.

The existing AI request DTO permits an absent conversation ID. The isolated verifier rejects an absent ID and compares the strictly parsed body ID with the JWT claim. Person 2 must confirm that the ratified conversation flow requires this field and that the backend signer binds the same ID before activation.

## Proposed delegation JWT

Protected header, exact fields: `alg: "RS256"`, `typ: "sakhi-chat-delegation+jwt"`, `kid: string` from the configured key ring. Lifetime is at most 60 seconds; `jti` is canonical lowercase UUIDv4. The AI accepts only configured issuer/key IDs, exact audience, actor and scope.

Required claims and types:

| Claim | Proposed type and rule |
|---|---|
| `iss` | string, exact configured backend issuer |
| `aud` | string, exact AI service audience |
| `sub` | canonical lowercase UUID string from verified backend session |
| `act` | object exactly `{"sub":"sakhi-backend"}` |
| `scope` | string exactly `"chat:run"` |
| `purpose` | string exactly `"ai_chat"` |
| `consent` | sorted array described below |
| `jti` | canonical lowercase UUIDv4 string |
| `request_id` | canonical lowercase UUID string |
| `conversation_id` | canonical lowercase UUID string, backend-owned |
| `method` | string exactly `"POST"` |
| `path` | string exactly `"/internal/v1/chat/messages"` |
| `body_sha256` | lowercase 64-character hex SHA-256 of exact transmitted body bytes |
| `idempotency_key` | exact value of the request header |
| `iat`, `exp` | integer Unix seconds; `0 < exp - iat <= 60` |
| `nbf` | optional integer Unix seconds, `iat <= nbf < exp` |

The claim names are a proposal; Person 2 must confirm them against the backend signer and any service-token schema before either side activates them.

## Proposed consent vector

Each entry has exactly `scope: string`, `policy_version: "v1"`, and `revision: positive integer`. The vector is sorted lexicographically by `scope`, contains each scope at most once, and has at most seven entries. Persistent chat requires both `ai_chat` and `conversation_retention`. Add `cycle_history_ai` or `observation_ai` only when that context is actually used. Missing grants, unsupported policy versions, stale revisions, or unavailable current-consent state deny the operation. The AI can validate the signed vector’s shape and purpose; only the backend can verify it is current.

## Replay store and idempotency ownership

The AI-side protocol is the existing synchronous interface:

```python
reserve(issuer: str, token_id: UUID, *, expires_at: int, now: float) -> Reservation
```

Return `RESERVED`, `REPLAYED`, or `EXPIRED`. Production must implement one atomic insert into a PostgreSQL table uniquely keyed by issuer and `jti`, shared with the backend through restricted credentials. Reserve through `exp + 5s`; storage failure denies the request. The existing in-memory implementation is for tests only. Person 2 owns the durable adapter, table/grants, and cleanup behavior.

JWT replay and chat idempotency are separate. Backend owns receipts, scoped to subject + conversation + operation, and atomically persists the outcome with the conversation turn. AI validates that the delegation’s idempotency key matches the HTTP header; it does not store or replay chat results.

## Proposed validation order and errors

1. Require one Bearer header and validate token size, compact encoding, protected header, configured key, signature, exact claims, issuer, audience, actor, scope and timestamps.
2. After signature validation, read no more than 32,768 exact body bytes and validate declared length. Do not parse or normalize bytes first.
3. Compare signed method, path, body hash and idempotency key to the request. Reject mismatches before replay reservation.
4. Parse strict `ChatInput` from the already hash-checked bytes and compare its conversation ID to the signed claim. A malformed body returns `422`; an ID mismatch returns sanitized `401`. Do not reserve `jti` for either failure.
5. Validate consent-vector shape, known policy version and required persistent-chat grants. Backend separately checks current session, conversation and consent revisions before forwarding and again before releasing the result.
6. Atomically reserve `jti`; fail closed on replay, expiry or storage failure.
7. Execute the deterministic mock and return the existing typed reply. No memory, RAG, tools, external inference or record context.

Proposed sanitized statuses: `401 unauthenticated` for invalid signature/claims, expiry, or request-binding mismatch; `403 forbidden` for validly signed but insufficient scope, purpose or grants; `409 token_replayed` for reused `jti`; `422 invalid_input` for a signed and bound body that fails `ChatInput`; and `503 unavailable` for replay-store or provider failure. No raw claim, body, key, storage exception or provider exception is returned or logged. Person 2 must confirm that the backend proxy maps these consistently with its public error contract and idempotency replay behavior.

## Open coordination decisions

- Confirm claim spellings/types, especially `act`, `consent`, `body_sha256`, and the UUID/version rules.
- Confirm `conversation_id` presence and its equality check against the validated body.
- Confirm policy-version lifecycle and whether mock chat uses persistent conversation retention; ephemeral chat requires separate joint approval.
- Confirm the shared replay table schema, uniqueness and transaction behavior, role grants, cleanup, and driver failure mapping.
- Confirm whether body binding hashes raw HTTP entity bytes and prohibit proxy transformations after signing.
- Define current-consent/lease recheck ownership and the precise pre-inference/post-inference response-release handshake.
- Confirm the backend’s atomic idempotency receipt response for retries before any delegation is minted.
- Jointly review the cross-service fake-signer test fixture and error/status mapping before runtime integration.
