# AI runtime integration checkpoint

This branch implements the AI-side adapters for the ratified ADR-011
contracts. The private Compose overlay activates them only for the mock
provider and a disposable `_test` database. Clinical behavior, live
notification delivery, and real health-data processing remain disabled.

## Implemented adapters

- `PostgresReplayStore` connects with psycopg using the configured restricted
  database role. It uses an atomic unique insert and expiry cleanup, has bounded
  connection/statement/lock timeouts, validates the table identifier, and never
  creates or migrates the table. Runtime grants must be `SELECT`, `INSERT`, and
  `DELETE` on the replay table plus `USAGE` on its schema.
- `BackendServiceClient` uses HTTPX, per-operation unique scoped bearer
  credentials, response-size and DTO validation, redirect and environment-proxy
  refusal, short deadlines, and HTTPS mTLS. For HTTPS, it loads the client key
  pair and configured CA into an explicit `SSLContext`; local HTTP is accepted
  only for an explicitly enabled `backend`/loopback synthetic setup.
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
| `SAKHI_DELEGATION_PUBLIC_KEYS_JSON` or `SAKHI_DELEGATION_PUBLIC_KEYS_DIR` | Either a JSON object of delegation `kid` to PEM public key, or a directory containing 1–4 bounded `<kid>.pem` files |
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

The integrated synthetic Compose overlay and local certificate setup are
documented in [`infrastructure/mtls/README.md`](../infrastructure/mtls/README.md).
It creates an isolated test CA, exposes the private backend only on internal
Compose networks, provisions the restricted replay role through a short-lived
admin bootstrap service, and supplies AI's replay DSN. The backend migration
grants the replay role only `SELECT`, `INSERT`, and `DELETE` on the reservation
table.

## Backend endpoints still required

The private listener exposes the existing lease resolution, authorization
recheck, bounded context, and fail-closed citation-validation handlers over
mTLS. The full browser-to-AI path still cannot complete until the backend
implements the conversation, atomic turn, memory, and purge APIs below and
provides the corresponding user-session delegation issuer.

Ratified OpenAPI routes whose handlers are also absent from the current backend
tree:

| Method and path | Scope | Required contract |
|---|---|---|
| `POST /internal/v1/platform/conversations` | Verified user session at the backend boundary | `ConversationCreateRequest` → `ConversationRecord`; backend derives subject from session and requires current `ai_chat` plus `conversation_retention` consent. |
| `POST /internal/v1/platform/conversations/{conversation_id}/turns` | `chat:write` | `ConversationTurnCommit` → `ConversationTurnReceipt`; atomic revision, authorization, dependency, transcript, and receipt transaction. |
| `GET /internal/v1/platform/memories?conversation_id=<uuid>&limit=12` | `memory:read` | `MemoryInterfacePage`, with every item scoped to the requested conversation. |
| `POST /internal/v1/platform/memories` | `memory:write` | `MemoryWriteRequest` plus `Idempotency-Key` → `MemoryInterfaceRecord`. |
| `PATCH /internal/v1/platform/memories/{memory_id}` | `memory:write` | `MemoryCorrection` plus `Idempotency-Key` → `MemoryInterfaceRecord`. |
| `DELETE /internal/v1/platform/memories/{memory_id}` | `memory:write` | `Idempotency-Key` → `204`. |
| `POST /internal/v1/platform/purges` | `purge:run` | `PurgeRequest` plus an idempotency key → `202` purge acknowledgement. |

The following interfaces are not present in the ratified OpenAPI. Their
synthetic wire shapes were jointly approved. Lease resolution and authorization
recheck are implemented in the private ASGI app. The context handler is also
implemented and records server-side dependencies before a second authorization
check. Citation validation currently returns no eligible sources, so citation
publication remains disabled. Conversation read is still absent:

| Method and path | Scope | Required request and response |
|---|---|---|
| `GET /internal/v1/platform/conversations/{conversation_id}` | `chat:read` | Required `X-Request-ID` and `X-Authorization-Lease-ID` headers; no body or caller-supplied account ID. Backend loads the trusted lease and checks the request, conversation, delegated subject, purpose, current consent revisions and conversation/session state before returning `ConversationRecord` `{conversation_id, created_at, expires_at, revision}`. |

The AI client sends both conversation-read headers; the backend route and its
trusted lease enforcement remain unimplemented.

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

## Private infrastructure integration · 2026-12-29

Added an isolated Compose overlay with an unexposed `backend-private` service,
internal AI/database networks, Uvicorn client-certificate verification, a
local test CA, scoped service credentials, an AI replay DSN, and directory-based
trusted delegation public keys. The private ASGI wrapper derives its trusted
marker only from Uvicorn's server-supplied HTTPS scheme; proxy headers are
disabled, and untrusted caller-supplied transport headers do not set the
marker. The public backend remains on `app.main:app` and returns 404 for the
private transport check.

Live synthetic verification used a new Compose project and a fresh
`sakhi_private_test` PostgreSQL database. Migrations applied through
`20261228_08`; the one-shot admin bootstrap provisioned `sakhi_ai_replay`, and
its runtime grants were verified as `SELECT`/`INSERT`/`DELETE` only. The AI
service raced 16 requests for one JTI: one reservation succeeded and 15 were
replayed. The mTLS probe passed with a valid certificate and scope token,
denied an invalid scope token with 403, rejected a missing certificate and an
untrusted certificate during TLS, and rejected plaintext carrying forged TLS
headers. The private container had no host port binding.

The first real HTTPX probe exposed that the `cert=(cert, key)` constructor
argument did not work with the resolved HTTPX 0.29.0 transport. The adapter now
loads the CA and client key pair into an explicit `ssl.SSLContext`. The final
probe passed after this change.

| Check | Actual outcome |
|---|---|
| Full AI suite with live PostgreSQL replay test | **694 passed**. |
| Focused AI adapter/config tests | **17 passed**. |
| Live HTTPS certificate and token probe | Valid certificate/token accepted; invalid token 403; missing and untrusted client certificates rejected; plaintext with forged TLS headers rejected. |
| Replay role and concurrency check | **1 accepted, 15 replayed**; only SELECT/INSERT/DELETE privileges. |
| Compose startup | Backend, private backend, AI service, frontend and PostgreSQL healthy. |
| Private route from public backend | HTTP **404**. Private container host bindings: **none**. |

The public chat proxy, conversation read, atomic turn persistence, memory and
purge handlers, and browser-to-AI flow remain unimplemented. No real-user data
was enabled and no deployment was attempted.

No backend HTTP integration or browser end-to-end result is claimed: the
required backend handlers are absent. The full Docker Compose stack, full
cross-service migrations, consent withdrawal through the backend, backend
account isolation/context changes, turn idempotency/citation validation against
real backend services, and deployment compatibility remain blocked on the
endpoint implementations and joint contract resolution above. No deployment,
push, merge, or real-data activation was performed.
