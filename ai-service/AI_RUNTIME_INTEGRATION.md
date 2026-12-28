# AI runtime integration checkpoint

This branch implements the AI-side adapters for the ratified ADR-011
contracts. It does not activate them by default. Only synthetic integration
with the mock inference provider can be configured; clinical behavior, live
notification delivery, and real health-data processing remain disabled.

## Implemented adapters

- `PostgresReplayStore` connects with psycopg using the configured restricted
  database role. It uses an atomic unique insert and expiry cleanup, has bounded
  connection/statement/lock timeouts, validates the table identifier, and never
  creates or migrates the table. Runtime grants must be `SELECT`, `INSERT`, and
  `DELETE` on the replay table plus `USAGE` on its schema.
- `BackendServiceClient` uses HTTPX, per-operation scoped bearer credentials,
  response-size and DTO validation, redirect and environment-proxy refusal,
  short deadlines, and HTTPS mTLS. Local HTTP is accepted only for an explicitly
  enabled `backend`/loopback synthetic setup.
- Request-scoped authorization and consent adapters resolve a backend lease,
  compare every returned binding against the verified delegation, and fail
  closed on denial, stale consent, malformed responses, or backend unavailability.
- Context and memory adapters accept only bounded typed records, retain opaque
  account/conversation scope, and check authorization around memory reads.
- Conversation turns use the ratified atomic append DTO and verify the returned
  receipt. Memory list/write/correct/delete and purge clients use the ratified
  routes and scope-specific service credentials.
- Citation validation only accepts application-supplied candidates and rejects
  backend results that add or rebind a candidate. Final response release is
  rechecked after persistence.
- `main.py` wires the configured adapters into the existing signed chat route
  only when all integration settings are present and the inference provider is
  `mock`. A signed request without a configured authorized runtime fails closed.

## Configuration

Required environment variables:

| Variable | Purpose |
|---|---|
| `SAKHI_AI_REPLAY_DATABASE_URL` | PostgreSQL DSN for the restricted AI runtime role |
| `SAKHI_DELEGATION_PUBLIC_KEYS_JSON` | JSON object of delegation `kid` to PEM public key |
| `SAKHI_BACKEND_SERVICE_URL` | Private backend service origin |
| `SAKHI_BACKEND_SERVICE_TOKENS_JSON` | JSON object with one bearer token for each of the nine configured scopes |

Optional variables are `SAKHI_AI_REPLAY_TABLE` (default
`integration.ai_replay_reservations`), `SAKHI_BACKEND_SERVICE_TIMEOUT_SECONDS`
(default 2), `SAKHI_BACKEND_CA_BUNDLE`, `SAKHI_BACKEND_CLIENT_CERT`,
`SAKHI_BACKEND_CLIENT_KEY`, and `SAKHI_BACKEND_ALLOW_PRIVATE_HTTP=1` for the
synthetic local HTTP setup. The token JSON keys are `authorization:lease`,
`authorization:recheck`, `chat:read`, `chat:write`, `context:read`,
`memory:read`, `memory:write`, `purge:run`, and `sources:validate`. Each token
must be separately scoped and at least 32 characters. No credentials belong in
the repository.

The integration environment must also provide the replay table and grant above.
This branch deliberately does not add a migration because the shared table's
ownership and migration location require platform coordination.

## Backend endpoints still required

The current `backend/` tree has no implementation for the following ADR-011
internal routes. The HTTP adapter is real and is wired into the flow, but the
authenticated browser-to-AI path cannot complete until the backend implements
these contracts and provisions the scopes/configuration above.

Ratified OpenAPI routes whose handlers are also absent from the current backend
tree:

| Method and path | Scope | Required contract |
|---|---|---|
| `POST /internal/v1/platform/conversations` | Verified user session at the backend boundary | `ConversationCreateRequest` → `ConversationRecord`; backend derives subject from session and requires current `ai_chat` plus `conversation_retention` consent. |
| `POST /internal/v1/platform/authorization/recheck` | `authorization:recheck` | `AuthorizationRecheckRequest` → `AuthorizationRecheckReply` from `contracts/v1/openapi.json`; must return the complete exact lease binding on allow and deny/cancel otherwise. |
| `POST /internal/v1/platform/conversations/{conversation_id}/turns` | `chat:write` | `ConversationTurnCommit` → `ConversationTurnReceipt`; atomic revision, authorization, dependency, transcript, and receipt transaction. |
| `GET /internal/v1/platform/memories?conversation_id=<uuid>&limit=12` | `memory:read` | `MemoryInterfacePage`, with every item scoped to the requested conversation. |
| `POST /internal/v1/platform/memories` | `memory:write` | `MemoryWriteRequest` plus `Idempotency-Key` → `MemoryInterfaceRecord`. |
| `PATCH /internal/v1/platform/memories/{memory_id}` | `memory:write` | `MemoryCorrection` plus `Idempotency-Key` → `MemoryInterfaceRecord`. |
| `DELETE /internal/v1/platform/memories/{memory_id}` | `memory:write` | `Idempotency-Key` → `204`. |
| `POST /internal/v1/platform/purges` | `purge:run` | `PurgeRequest` plus an idempotency key → `202` purge acknowledgement. |

The following necessary endpoints are not present in the ratified OpenAPI.
The conversation-read interface is jointly approved for synthetic runtime
integration. The other proposed wire requirements need joint contract approval
before backend implementation; the code treats those endpoints as unavailable
until supplied:

| Method and path | Scope | Required request and response |
|---|---|---|
| `POST /internal/v1/platform/authorization/leases/resolve` | `authorization:lease` | Request `{request_id, delegation_jti, subject, conversation_id}` from the verified delegation. Response `{lease_id, request_id, delegation_jti, subject, conversation_id, expires_at}` with exact matching bindings and expiry no later than the delegation. |
| `GET /internal/v1/platform/conversations/{conversation_id}` | `chat:read` | Required `X-Request-ID` and `X-Authorization-Lease-ID` headers; no body or caller-supplied account ID. Backend loads the trusted lease and checks the request, conversation, delegated subject, purpose, current consent revisions and conversation/session state before returning `ConversationRecord` `{conversation_id, created_at, expires_at, revision}`. |
| `POST /internal/v1/platform/context` | `context:read` | Request `{request_id, conversation_id, lease_id}`. Response must match `PrivateContextEnvelope` v1: trusted `as_of_utc`, at most 12 periods, 30 symptoms, and 30 bleeding observations, no canonical IDs/notes/dependencies. Backend must bind dependencies to `request_id` and recheck them before protected operations. |
| `POST /internal/v1/platform/citations/validate` | `sources:validate` | Request `{request_id, conversation_id, citations:[{source_id, source_version, locator, content_sha256}]}`. Response `{request_id, conversation_id, eligible:[same candidate shape]}` containing only candidates whose approval, exact version, retrieved-content eligibility, integrity, hash, and current eligibility pass. |

The AI client sends both conversation-read headers; the backend route and its
trusted lease enforcement remain unimplemented here.

The lease bootstrap is currently underspecified: ratified recheck requires a
`lease_id`, but the ratified conversation-create response does not return one
and no lease-issue operation exists. The lease-resolve operation above needs
joint resolution. The current `BackendLeaseIdResolver` implements that proposed
operation and cannot bypass its absence.

## Verification completed

- AI image build: `docker build -t sakhi-ai-runtime-integration:local .` — passed.
- AI lint: `ruff check --no-cache app tests` — passed.
- AI regression suite: `python -m pytest -q -p no:cacheprovider` — **683 passed,
  1 skipped**. The skipped test requires a configured live PostgreSQL DSN.
- Actual PostgreSQL replay regression: 3 passed using a disposable PostgreSQL
  16 service and the restricted `sakhi_ai_runtime` role. Verified only
  `SELECT`/`INSERT`/`DELETE` grants, one reservation across 16 concurrent
  operations on 8 workers, and reuse only after expiry.

No backend HTTP integration or browser end-to-end result is claimed: the
required backend handlers are absent. The full Docker Compose stack, full
cross-service migrations, consent withdrawal through the backend, backend
account isolation/context changes, turn idempotency/citation validation against
real backend services, and deployment compatibility remain blocked on the
endpoint implementations and joint contract resolution above. No deployment,
push, merge, or real-data activation was performed.
