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
