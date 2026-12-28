# Combined runtime acceptance attempt · 2026-12-28

## Scope and outcome

Created isolated worktree branch `feature/combined-runtime-acceptance` from
`origin/develop` at `2b94155`, then merged the existing
`feature/ai-runtime-integration` branch at `1fccc50`. The platform final runtime
branch at `bbc54cd` was already contained in develop. Existing source branches
and worktrees were left unchanged.

**Acceptance is blocked.** The merged source still has no authenticated backend
chat/conversation route, no backend-to-AI delegation issuer or service client,
no backend context/memory/persistence adapters, and no frontend API call from
the chat page. The chat page remains a synthetic preview. A synthetic HTTP
probe returned **404** from `POST /api/v1/chat/messages`; the default AI service
returned **401** for unsigned `POST /internal/v1/chat/messages`. No browser-to-AI
flow ran, so this work does not establish runtime integration acceptance.

## Checks executed

| Check | Result |
|---|---|
| Compose config, isolated image builds, and `up --build --wait` | Passed. PostgreSQL, backend, AI service and frontend reported healthy. |
| Migrations | Passed on a fresh disposable database; `alembic current` reported `20261224_06 (head)`. The backend test fixture also exercised fresh upgrade and downgrade. |
| AI service regression suite | **674 passed**. This suite includes AI adapter and orchestration tests, but those do not establish a live backend integration. |
| Backend PostgreSQL regression suite | **84 passed** using separate migration and runtime roles on the disposable `_test` database. The initial run used a mismatched test Origin and failed 19 cases; the corrected run passed all 84. |
| Shared contract fixtures | **5 passed**. ADR-011 fixtures remain marked runtime-inactive. |
| Frontend lint, TypeScript, production build and unit suite | Passed; **29 unit tests passed**. |
| Existing browser chat preview | **6 steps passed** on localhost. The test uses fixed local replies and intercepted session APIs; it is not a browser-to-AI test. |
| Existing browser calendar and observations suites | **9 calendar steps** and **8 observation steps passed** against the backend using synthetic accounts and records. |
| Existing session-expiry browser suite | All printed scenarios passed (5 scenarios). |
| Existing dashboard browser suite | Failed at its pagination assertion: expected visible text `8 on this page` after the synthetic history seeding step. Earlier dashboard, account-isolation and mutation steps passed. |
| Python Ruff across AI, backend and contracts | Failed with **6 backend import-order findings**. |

The host Python package install could not resolve DNS. Regression suites were
therefore run in disposable containers. The initial chat-preview browser attempt
against `127.0.0.1` hit the Next development host restriction; rerunning on the
configured `localhost` origin passed.

## Remaining acceptance blockers

- No production-path backend chat endpoint or frontend-to-backend chat request.
- No persistent backend-owned conversation, atomic turn/message/receipt storage,
  authorization lock, or idempotent replay behavior for chat.
- No configured request-bound RS256 issuer, shared PostgreSQL `jti` reservation
  migration/roles, or actual cross-worker replay test. AI replay tests use an
  in-memory store or DB-API test doubles.
- No live backend-to-AI authorization recheck, bounded context fetch, memory
  adapter, context dependency tracking, or response-release authorization.
- Backend does not currently expose ADR-011 AI chat/retention consent grants;
  withdrawal and scope rechecks are not connected to inference or persistence.
- No persisted citation approval/recheck path at the HTTP response boundary.
- No end-to-end tests for consent withdrawal, changed context, idempotent replay,
  or cross-account isolation across the connected frontend/backend/AI flow.
- Dashboard browser pagination assertion and six backend Ruff import-order
  findings remain unresolved.
- Developer 1 and Developer 2 cross-owner integration review is still required.

Arbitrary health-data collection, clinical use, live notification delivery and
deployment remain disabled. No deployment was attempted.

## Current platform runtime review · 2026-12-29

Reviewed `origin/feature/platform-runtime-integration` through `552ed6a` and
`origin/feature/ai-runtime-integration` through `29718c4` in this existing
acceptance worktree. Integrated both source lines locally; no other worktree or
branch was created, and nothing was pushed or deployed.

| Requested check | Current result |
|---|---|
| Private backend listener | **Not implemented.** `backend/app/internal_ai.py` is a separate ASGI app, but `backend/Dockerfile` starts only `app.main:app`; the public app does not mount the private app. |
| Lease resolution | Handler exists in the separate private app and checks the lease, subject, delegation JTI and current authorization. It is not reachable from the Compose backend. |
| Authorization rechecks | Handler exists in the separate private app and rechecks the stored lease and current authorization. It is not reachable from the Compose backend. |
| Conversation retrieval | **No backend handler.** The AI client calls `GET /internal/v1/platform/conversations/{conversation_id}` with request and lease headers. |
| Bounded context retrieval | Handler exists in the separate private app, assembles bounded periods/observations, records dependencies and rechecks authorization. It is not reachable from the Compose backend. |
| Actual mutual TLS | **Not configured.** The backend handler requires trusted `sakhi.mtls_verified` ASGI scope metadata, but there is no server adapter, TLS listener, certificate trust configuration or Compose wiring that sets it after certificate verification. Test middleware injection is not a TLS handshake. |
| Signed delegation compatibility | The platform signer and AI verifier use matching issuer, audience, actor, `RS256`, 60-second lifetime, purpose, consent vector, request binding, body digest, and idempotency claim shapes. No connected HTTP exchange was possible. |
| PostgreSQL replay | Migration `20261228_07` creates the shared reservation table and can grant a separate restricted replay role. Compose does not configure `DATABASE_AI_REPLAY_ROLE`, provision that role, or pass `SAKHI_AI_REPLAY_DATABASE_URL` to the AI service. No live PostgreSQL replay request was run in this environment. |
| Public/browser chat | No backend public chat route or frontend backend call exists. `frontend/app/chat/page.tsx` uses fixed `delayedPreviewReply` responses and says nothing is persisted. |

No cross-service HTTP request or browser-to-AI flow ran. `docker info` failed
because access to `/var/run/docker.sock` was denied; no local backend, AI,
frontend or PostgreSQL listener was active on ports 8000, 8001, 3000 or 5432.
The available Python 3.12 virtual environments have no pytest or service
dependencies installed, so an in-process integration or PostgreSQL test could
not be run either. The direct platform/AI source comparison above is a contract
review, not execution evidence.

The blockers are platform-owned runtime wiring: mount and serve the private
ASGI app behind a real client-certificate-verifying listener; implement the
request-bound conversation-read route; configure Compose service credentials,
certificate/key/CA files and private endpoint; provision the isolated replay
role and inject its DSN into AI; then expose the authenticated public chat
proxy and connect the browser to it. Only after those gates exist can the
requested certificate-negative, lease, context, persistence and browser-flow
network checks be performed. No AI-owned source defect was confirmed in this
review, so no AI runtime behavior was changed.

## Private service infrastructure implementation · 2026-12-29

Person 2 explicitly agreed to the revised infrastructure ownership. Implemented
the private listener, actual mTLS enforcement, local synthetic certificates,
Compose overlay, service credentials, replay-role bootstrap, AI DSN wiring,
and an AI-side HTTPS probe. The public backend and frontend implementation
files were not changed.

### Changed file boundary shared for Person 2 review

- `backend/app/private_server.py` — new TLS-only entry point wrapping the
  existing internal AI ASGI app; it derives `sakhi.mtls_verified` from the
  server-owned HTTPS scheme, overwrites any pre-existing marker, and checks a
  scoped service token on its private transport probe.
- `backend/tests/test_private_server.py` — direct regression for trusted scope
  derivation and forged-header/marker rejection.
- `docker-compose.private.yml` — new opt-in integration overlay. Private
  backend has no published host port and joins only internal DB/AI networks.
- `infrastructure/postgres/provision-ai-replay-role.sh` — idempotent,
  least-privilege role bootstrap; grants on the replay table still come from
  migration `20261228_07`.
- `scripts/setup-local-private-integration.sh`,
  `infrastructure/mtls/README.md`, and `.gitignore` — local synthetic-only
  certificates, keys, tokens, and replay password; generated private material
  remains ignored and uncommitted.
- AI-owned files: `ai-service/.dockerignore`, `ai-service/Dockerfile`,
  `ai-service/app/backend_integration.py`,
  `ai-service/app/integration_config.py`,
  `ai-service/scripts/__init__.py`,
  `ai-service/scripts/verify_private_mtls.py`,
  `ai-service/tests/test_backend_integration.py`,
  `ai-service/tests/test_integration_config.py`, and
  `ai-service/AI_RUNTIME_INTEGRATION.md`.
- `docs/BUILD_LOG_AI.md` and this integration log record the implementation
  and actual results.

`backend/app/internal_ai.py`, `backend/app/main.py`, backend chat/conversation
handlers, frontend files, contracts, and decisions were not modified.

### Actual verification

The first unprivileged `docker info` attempt reported permission denied for
`/var/run/docker.sock`. The authorized Docker invocation succeeded and reported
Engine **29.9.2**, allowing actual Compose and HTTPS checks.

Generated a local CA and client/server certificates under the Git-ignored
`infrastructure/mtls/generated/`. OpenSSL verified the server and trusted AI
client certificates and rejected the test certificate signed by another CA.
The role bootstrap ran against new project `sakhi-private-infra-check` and a
fresh disposable `sakhi_private_test` database. Migrations through
`20261228_08` passed. Role verification showed only `SELECT`, `INSERT`, and
`DELETE`; 16 concurrent reservations for one synthetic JTI produced one
reservation and 15 replay results.

The final Compose stack reached healthy status for PostgreSQL, public backend,
private backend, AI service, and frontend. From the AI container, the real
configured HTTPX client received **200** for a valid client certificate and
the `authorization:lease` credential. A wrong scoped token received **403**;
missing and untrusted certificates failed during TLS; plaintext HTTP with
forged `X-Forwarded-Proto` and certificate-verification headers was rejected.
A request to the private lease resolver with a nonexistent synthetic lease
reached the handler and returned **403**. The private container had no host
port binding. The same private transport path on the host-published public
backend returned **404**.

The first live HTTPX request exposed an AI-owned client defect: HTTPX 0.29.0 did
not complete mutual TLS through `cert=(cert, key)`. Loading the client key and
CA into an explicit `ssl.SSLContext` fixed the live request. Added regressions
for SSL-context loading, distinct service tokens, and bounded public-key
directory loading.

| Command/check | Actual result |
|---|---|
| Full AI pytest suite, with live `TEST_REPLAY_DATABASE_URL` targeting the synthetic replay role | **694 passed**. |
| Focused AI backend-integration/configuration tests | **17 passed**. |
| Actual AI-to-private-backend HTTPS probe | Valid cert/token accepted; wrong token 403; no cert/untrusted cert rejected; forged plaintext headers rejected. |
| Lease resolution over the private HTTPS listener | Nonexistent synthetic lease reached handler and was denied with **403**. |
| PostgreSQL restricted-role/concurrency check | **1 accepted, 15 replayed**; no update or truncate privileges. |
| Uvicorn/Compose stack startup | All five services healthy; private service has no host port mapping. |
| Public backend `GET /_private/transport-check` | **404**. |
| `docker compose ... config --quiet`, OpenSSL chain checks, shell syntax, changed-source compile, and `git diff --check` | Passed. |

The only Docker failure was the initial sandbox socket denial; the escalated
local verification succeeded. Conversation reads, atomic chat writes, the
public chat proxy and the browser-to-AI path remain outside this infrastructure
change and are still required for end-to-end chat acceptance. No deployment or
real-user processing was performed.
