# AI build log

## Phase 0 · 2026-12-10

Repository inspection found a heading-only README and no AI implementation. Added the FastAPI liveness service, a typed response and an ASGI smoke test. AI diagrams and the Phase 1 prompt describe the future workflow. Product-contract examples are synthetic. There is no provider client, graph, storage, retrieval or clinical policy implementation.

| Command | Outcome |
| --- | --- |
| `python3.12 -m venv /tmp/sakhi-phase0-venv` and `python -m pip install -r backend/requirements-dev.txt` using that environment | Installed Python test dependencies after using approved package-index access. Both services use identical Phase 0 requirements. |
| `python -m ruff check .` from `ai-service/` | Passed. |
| `python -m pytest -q` from `ai-service/` | 1 passed with HTTPX ASGI transport. The original blocking test client stalled, so the smoke test now sends the request on one event loop. |
| `python3 -m unittest discover -s contracts -v` | 2 passed, including the internal synthetic reply and proposed-action fixture. |

Next authorized phase starts with typed mock chat and delegation validation, as defined in the [AI implementation prompt](phases/PHASE_01_AI.md).

## Phase 1, Sprint 1 · 2026-12-12

Started on a clean `feature/ai-phase-1` branch descended from `develop`. The AI service previously exposed only `GET /health`. Uvicorn imports `app.main:app` from `ai-service/`, then dispatches ASGI requests to FastAPI. The existing health test sends an in-process request through HTTPX's ASGI transport and checks the exact JSON response.

Added the [shared `aiChat` operation](../contracts/v1/openapi.json) at `POST /internal/v1/chat/messages`. The default app returns a contract-shaped `401` with a Bearer challenge before reading the body. Sprint 1 keeps chat out of the generated runtime API docs while the route is closed. The versioned spec describes the intended integration. A fresh app instance inside the test suite supplies a synthetic authorization override and can inject a different provider.

- The request model validates the shared `ChatInput` structure. It accepts a 1–4,000 character message with some non-whitespace content and canonical UUID text for optional IDs. Explicit null IDs and unknown fields are rejected. The endpoint requires JSON and checks the required `Idempotency-Key` length of 16–128 characters.
- The async provider interface accepts only message text. The mock returns fixed text labeled for local testing, without echoing the input. The service applies a two-second async timeout. Adapter exceptions and invalid reply values return a generic `503`. Input and unsupported confirmation errors return a generic `422` without copying input values into the error.
- The reply implements the mock subset of `InternalChatReply` with `status: "mock"`, `proposal: null`, and an empty citations array. The service copies a supplied conversation UUID or generates one, and generates a fresh message UUID for each success. IDs are transient. Header validation does not provide durable idempotency or stable replay. Confirmation requests and action grants are unsupported in this sprint.
- Tests read the shared synthetic fixture and validate actual success and error bodies against the shared OpenAPI schemas. The AI development requirements reuse the contract tests' JSON Schema dependency.

### Verification

Commands used Python 3.12 in `/tmp/sakhi-ai-sprint1-venv`.

| Command or check | Actual outcome |
| --- | --- |
| `python3.12 -m venv /tmp/sakhi-ai-sprint1-venv` and `python -m pip --disable-pip-version-check install -r ai-service/requirements-dev.txt -r contracts/requirements-dev.txt` from the repository root | Package index DNS failed inside the sandbox. The permitted network retry installed the dependencies. |
| `python -m ruff check .` from `ai-service/` | Passed. |
| `python -m ruff format --check app tests/test_chat.py` from `ai-service/` | All six files already formatted. |
| `timeout 30s /tmp/sakhi-ai-sprint1-venv/bin/python -m pytest -q` from `ai-service/` | 32 passed, including the original health test. The isolated mock-path command below also passed. The initial run stalled on a synchronous provider test override and was interrupted. Async overrides kept the ASGI tests on the event loop. |
| `python -m unittest discover -s contracts -v` from the repository root | 2 passed. |
| Uvicorn `Config("app.main:app").load()` with in-process HTTPX requests | Uvicorn resolved the entry point. Health returned `200` with the original body. Unauthorized chat with malformed JSON returned `401`. |
| `git diff --check` | Passed. |

To exercise the successful mock HTTP path locally, run the following from `ai-service/` using an environment with its development requirements installed.

```sh
python -m pytest -q tests/test_chat.py::test_mock_chat_matches_shared_contract
```

### Shared decisions pending

Before enabling authenticated HTTP chat, both developers need to ratify the accepted issuer, audience, service actor, delegated subject and `chat:run` claims, token lifetime and clock skew, approved algorithm, key IDs, key distribution and rotation, and replay handling. Person 2 owns backend session verification, signing, the proxy and canonical records. Review which service owns conversation IDs and request retries, how the proxy treats the idempotency header in the stateless slice, and the public behavior for unsupported confirmation. After review, add verifier tests using local synthetic signing keys and run a signed smoke test against Person 2's proxy.

## Sprint 1 review and Sprint 2A delegation proposal

### Sprint 1 review

- The branch was `feature/ai-phase-1`. Sprint 1 changes were local and uncommitted. The runtime mock success and error bodies match the shared schemas. Rejecting whitespace-only messages is an additional input policy. The shared fixture still passes.
- The default chat app returns `401` before reading the body, including with an unverified bearer header. Only fresh in-process test apps override the gate. Authorization remains fail-closed.
- Normal validation and provider failure paths return fixed messages without copying prompts, tokens or adapter exception details. The provider receives only message text. Manual review and a targeted scan of the AI files and build log found no private-key headers or common credential patterns. This scan covers those patterns only.
- The async provider interface and app factory support isolated tests with minimal coupling. One confirmed deadline bug allowed a late success when an adapter caught cancellation or returned before the timer callback ran. The service now rejects results at or beyond the monotonic deadline and tests both paths. Cancellation is cooperative. A blocking adapter still needs its own deadline and execution strategy.
- Existing tests exercise contract fixtures, validation, no-store errors, health, provider injection, and rejection before body reads. JWT verification and cross-service tests belong to the delegation work below. The authorized test path buffers the body before validating message length. Set an agreed wire-size limit before accepting signed traffic.

| Command | Actual outcome |
| --- | --- |
| `/tmp/sakhi-ai-sprint1-venv/bin/python -m pytest -q` from `ai-service/` before the fix | 32 passed. The focused reproduction returned a late success. |
| `timeout 30s /tmp/sakhi-ai-sprint1-venv/bin/python -m pytest -q` from `ai-service/` after the fix | 34 passed, including both deadline regressions. |
| `/tmp/sakhi-ai-sprint1-venv/bin/python -m ruff check .` and `/tmp/sakhi-ai-sprint1-venv/bin/python -m ruff format --check app tests/test_chat.py` from `ai-service/` | Passed. |
| `/tmp/sakhi-ai-sprint1-venv/bin/python -m unittest discover -s contracts -v` from the root | 2 passed. |
| `git diff --check` and a trailing whitespace check on the new files | Passed. |

Sprint 1 is ready for local commit review as the closed mock slice. Hosted CI and signed integration remain unverified. Sprint 2A below is a joint-review proposal. The verifier and issuer are pending approval.

### Existing repository requirements

ADR-002 assigns canonical account identity and records to the backend. ADR-006 accepts browser sessions, CSRF and short-lived asymmetric service delegation for the contract draft. The privacy design requires pinned issuer, key and algorithm, validation of `iss`, `aud`, `sub`, actor, `scope`, `iat`, `exp` and `jti`, and an initial lifetime maximum of 60 seconds. Internal transport uses TLS outside isolated development. Distinct trust grants apply in the reverse direction. The shared spec documents `chat:run` on `aiChat`, requires `Idempotency-Key`, and reserves `X-Action-Grant` for confirmation. Consent, ownership, and replay authorization stay at the appropriate service boundary. The draft requires transactional idempotency for record-changing operations. [Decisions](DECISIONS.md) · [Privacy and security](PRIVACY_AND_SECURITY.md) · [API contracts](API_CONTRACTS.md) · [OpenAPI](../contracts/v1/openapi.json)

### Proposed backend-to-AI token profile

Every concrete profile value, rule marked proposed, storage choice and proxy behavior below requires joint approval.

| Item | Proposed value and verifier rule |
| --- | --- |
| Transport and format | Exactly one `Authorization: Bearer <token>` header containing a compact signed JWS JWT. Accept up to 4 KiB of token text. Require protected header `typ=sakhi-chat-delegation+jwt`. |
| Signing algorithm | `RS256` only, with RSA keys of at least 2,048 bits. Use PyJWT with its cryptography dependency. Pin the algorithm and RSA key type in local configuration. Accept only the profile's protected header fields `alg`, `typ`, and `kid`. |
| Issuer and audience | Exact string `iss=sakhi-backend` and exact single-string `aud=sakhi-ai-service`. Use separate trust configuration and signing keys per environment. |
| Delegated user | Required top-level `sub` is the canonical lowercase account UUID derived from Person 2's verified session. |
| Service actor | Required `act` is exactly `{"sub":"sakhi-backend"}`. The actor is the backend service acting for the account in top-level `sub`. Nested delegation is outside this profile. |
| Permission | Required `scope` is a string with the sole value `chat:run`. A different well-formed scope returns `403`. Missing or malformed mandatory claims invalidate the credential. |
| Issued-at and expiration | Required integer UTC Unix seconds `iat` and `exp`. Reject strings, booleans and fractions. Issue with `exp = iat + 30`. Verify `0 < exp - iat <= 60`. |
| Not-before | Issuer omits `nbf` for immediate use. If present, require the same integer type and `iat <= nbf < exp`. |
| Clock skew | Use five seconds of leeway. Require `iat <= now + 5`, `nbf <= now + 5` if present, and `now < exp + 5`. The 60-second signed lifetime cap applies independently of leeway. Synchronize clocks and inject a clock in tests. |
| Key identifier | Mandatory case-sensitive `kid`, one to 64 ASCII letters, digits, underscores or hyphens. Look it up in the configured key set for this trust profile. Unknown or removed IDs fail closed. |
| Public key distribution | Mount a locally configured `kid` → RSA public PEM mapping at the AI service through the environment's configuration channel. Treat the mapping's integrity as security-sensitive. Keys in tokens and token-supplied key locations have no role. |
| Key rotation | Install the new public key on all verifiers first. Switch the issuer to the new `kid` after verifying rollout. Retain the old key through the last old token's `exp + 5` and rollout propagation, then remove it. Revoke a compromised public-key ID immediately and replace the signer. Evaluate readiness separately from the existing liveness endpoint. |
| Replay protection | `jti` is a fresh canonical lowercase UUIDv4 for each HTTP attempt. After claim and scope checks, atomically reserve `(iss, jti)` until `exp + 5`, before reading the body. Return `409 token_replayed` if already reserved. A consumed token stays consumed even if input or the provider fails. Store only issuer, token ID and expiry in a bounded store. Store failure returns `503`. Use a store shared by all accepting workers that survives process restarts. An in-memory implementation is sufficient for isolated tests. The operational store choice is open. |
| Legitimate retries | Validate the existing 16–128-character `Idempotency-Key` on each request. The proxy may make one retry within its deadline on a transient transport failure or retryable upstream `503`, with the same validated body and key, a fresh token and a fresh `jti`, after rechecking session and authorization. Stateless mock chat has no writes or durable result cache. A retry can generate new IDs. The transactional idempotency rules still apply when mutations are implemented. |
| Conversation ownership | The backend owns any future conversation-to-account mapping. Start with new conversations only at the public synthetic proxy. If a conversation ID is supplied while ownership cannot be verified, return the same `404` used for unavailable and foreign IDs. AI treats any conversation ID forwarded by the authorized backend as a correlation value for the mock. History and ownership lookup are deferred. |
| Consent and permissions | Backend checks the active, eligible account and an affirmative synthetic chat opt-in before forwarding, including on retry. The current shared enum covers semantic memory, reminders and history retention. Agree on the synthetic opt-in source and any future chat-processing consent scope. No new shared field is proposed for this closed slice. AI runs only mock chat and keeps subject, token, cookies, identifiers and authorization state outside provider input. No tools, record access or other permissions derive from `chat:run`. |

Asymmetric signing gives the backend a private signing key and the AI service a public verification key. A shared-secret MAC such as HS256 gives both services the power to issue credentials. RS256 therefore keeps signing authority with the backend if the verifier's public configuration is exposed. The costs are separate key provisioning and coordinated rotation. A signed JWT protects integrity and remains readable, so keep health records and message text out of claims and protect the token with TLS. Single-use reservations block repeated use after the first accepted attempt. A stolen bearer token can still be used first, and a newly revoked session may have an already issued in-flight token until its short expiry. [JWT Best Current Practices](https://www.rfc-editor.org/rfc/rfc8725.html) · [JWT claims](https://www.rfc-editor.org/rfc/rfc7519.html) · [RS256](https://www.rfc-editor.org/rfc/rfc7518.html#section-3.3) · [Actor claim](https://www.rfc-editor.org/rfc/rfc8693.html#section-4.1) · [PyJWT API](https://pyjwt.readthedocs.io/en/stable/api.html)

### Proposed HTTP outcomes

Use the existing `error.code`, `error.message`, and UUID `request_id` envelope with `Cache-Control: no-store`. Use fixed messages, scrub exception details, and keep credentials and input fields out of logs and traces.

| Status | Meaning |
| --- | --- |
| `401 unauthenticated` | Missing or invalid credential, failed signature or invalid claim such as issuer, audience or actor. Return a Bearer challenge. An invalid supplied token may use `WWW-Authenticate: Bearer error="invalid_token"` without diagnostic details. |
| `403 forbidden` | Valid profile token with insufficient scope. Use `WWW-Authenticate: Bearer error="insufficient_scope", scope="chat:run"` at the AI boundary. Public consent or policy denial also uses `403` with the normal app response. |
| `404 not_found` | Backend cannot establish conversation ownership. Return the same response for absent and foreign IDs. |
| `409 token_replayed` | AI already reserved the token ID. Distinguish from future logical idempotency conflicts. |
| `422 invalid_input` | Invalid application headers or body after authorization, unsupported confirmation or action grant. |
| `429 rate_limited` | Rate limit reached. Include `Retry-After` where applicable. |
| `503 unavailable` | Replay store, signing configuration or provider unavailable. The public proxy maps upstream delegation failures to generic `503` so the browser receives no details of internal credentials. Include `Retry-After` when a retry interval is known. |

The HTTP status families already appear in the draft. Specific challenge parameters, replay code, proxy mapping and precedence above are proposed. [Bearer token errors](https://www.rfc-editor.org/rfc/rfc6750.html#section-3.1) · [OpenAPI](../contracts/v1/openapi.json)

### Synthetic example and request sequence

The example has a synthetic header and payload, evaluated against a fixed test clock. Tests generate their own RSA key pair and signature.

```json
{"alg":"RS256","typ":"sakhi-chat-delegation+jwt","kid":"synthetic-2026-a"}
```

```json
{
  "iss": "sakhi-backend",
  "aud": "sakhi-ai-service",
  "sub": "00000000-0000-4000-8000-000000000001",
  "act": {"sub": "sakhi-backend"},
  "scope": "chat:run",
  "iat": 1893456000,
  "exp": 1893456030,
  "jti": "00000000-0000-4000-8000-000000000009"
}
```

1. Browser sends the chat request and idempotency key to Person 2's backend using its session and CSRF token.
2. Backend verifies session, allowed Origin and CSRF, account eligibility, opt-in, and any supported ownership check. It validates the public request, signs the delegated claims and forwards the minimized JSON with a bearer header and original idempotency key.
3. Person 1's service checks the protected header, configured key and signature, then validates the claims and scope and reserves the token ID. Only then does it read JSON, invoke the mock and return the typed response.
4. Backend validates the upstream reply, maps it to the public contract and returns it without forwarding the internal bearer credential. A permitted retry repeats step 2 with a new token ID.

### Person 1 implementation handoff

After approval, add a verifier that accepts injected trust configuration, clock and replay store. Use the library for signature checks and enforce strict claim types and exact profile semantics. Produce a small immutable trusted context with account UUID, actor and scope. Retain replay metadata only where it is needed and pass only message text to the provider. Bind the verifier ahead of parsing and provider resolution. Keep the route closed on missing trust or replay configuration. Add an agreed streaming body byte limit after authorization, proposed at 64 KiB to allow escaped Unicode within the 4,000-character field. Use ephemeral synthetic signing keys, test the default denial path, and run the AI matrix without a live backend.

### Person 2 implementation handoff

After approval, implement the public proxy behind the existing browser session, Origin and CSRF checks. Derive the account from verified session state, authorize chat and any conversation access, and mint one scoped token per attempt. Load the private key from restricted local configuration for synthetic development and an approved secret store for deployment. Keep key material out of the repository, logs, browser, and AI service. Validate and map the upstream response with deadlines and one bounded retry as specified. Test the proxy with a fake AI transport that independently verifies outbound tokens using the public key. Use an ephemeral key fixture and synthetic accounts. Coordinate one signed end-to-end smoke test after both independent suites pass.

### Shared test matrix

| Scenario | Person 1, isolated AI tests | Person 2, isolated proxy tests |
| --- | --- | --- |
| Valid token and request | Local signer produces a valid token and fixture-shaped `200`. Provider receives only text. | Fake AI validates signature and every claim, required headers and forwarded JSON. Public reply matches schema. |
| Credential and route isolation | Missing or malformed credential, unknown key, wrong type/algorithm, invalid signature, issuer, audience, subject or actor produce `401` before body/provider. Valid token with wrong scope produces `403`. | Browser bearer or body-supplied identity has no effect. Missing or revoked session sends no AI request. Mapped upstream auth failures remain scrubbed. |
| Time boundaries | Fixed-clock cases cover missing or wrongly typed dates, expiry boundary, future `iat` or `nbf`, and lifetime over 60 seconds. | Verify 30-second issuance and fresh `iat`, `exp` and `jti` after advancing the test clock for a retry. |
| Replay and retry | Concurrent identical token attempts have at most one provider call. Reuse stays rejected after bad input or provider failure. Unavailable store fails closed. | Simulated lost response or retryable `503` yields at most one retry, with same body and key and fresh `jti`. Revocation between attempts prevents retry. |
| Key rotation | Both configured keys verify in overlap. Old key fails after removal. | Issuer changes `kid` and signing key only after the receiver's new key is installed. |
| Consent and ownership | Only the verified scope reaches the mock. No subject or consent state reaches the provider. | Wrong Origin or CSRF, missing consent, and unavailable or foreign conversation prevent forwarding. Missing and foreign IDs get identical `404` responses. |
| Malformed request and upstream failures | Authorized invalid body or unsupported confirmation returns scrubbed `422`. Provider deadline or invalid output returns scrubbed `503`. Health still returns `200`. | Validate upstream response and failure mapping. Preserve no-store, suppress token and prompt values in logs, and test the body limit and deadline behavior. |

Joint approval is needed for the token profile, environment-specific trust material and rotation procedure, replay store and recovery behavior, retry and ID semantics, opt-in source, wire-size limit, and HTTP mappings. Confirm the contract with a synthetic request through Person 2's proxy once both branches implement the agreed design.

## Sprint 2C · Isolated signed delegation verifier

### Implementation snapshot before acceptance review

PR #1 was open at `9a3946e`. The Sprint 2C worktree at `/tmp/sakhi-ai-sprint-2c` uses local branch `feature/ai-sprint-2c` based on that revision. The existing `feature/ai-phase-1` checkout stayed clean. The default chat dependency still returns `401` before reading a request body, including for a valid synthetic JWT. The verifier runs through direct calls and a dependency override in fresh in-process test apps.

- The verifier accepts a compact JWT up to 4 KiB. It resolves `kid` only through configured RSA public PEM keys of at least 2,048 bits. PyJWT verifies the RS256 signature. The protected header must contain exactly the expected type, algorithm and key ID. Strict JSON decoding rejects duplicate members. Verified claims must have the exact Sprint 2A structure, with optional `nbf`.
- The verifier checks exact issuer, single-string audience, actor object, canonical lowercase account UUID, canonical lowercase UUIDv4 token identifier, and integer timestamps. The synthetic signer issues 30-second tokens. Verification caps signed lifetime at 60 seconds and applies five seconds of leeway. The request must have exactly the `chat:run` scope.
- The verifier reserves `(iss, jti)` through the end of the acceptance window before returning a frozen account, actor and scope context. The in-memory store uses a lock and a default capacity of 1,024 entries. It reclaims expired entries as capacity is needed, retains live reservations, and guards against older clock samples reviving expired tokens. Store or clock failure produces a scrubbed unavailable outcome. Restart loses the reservations. A shared, durable atomic store remains a prerequisite for accepting multi-instance traffic.
- The chat parser now reads the stream after authorization. Its configurable candidate limit is 32 KiB, replacing the earlier 64 KiB candidate for this test implementation. It rejects malformed, repeated, oversized, and mismatched `Content-Length` values and checks the actual bytes even when no length is declared. The existing contract-shaped `422 invalid_input` response summarizes body failures without request values. A fully escaped Unicode representation can exceed 32 KiB while meeting the 4,000-character schema limit. Ratify the wire limit and error mapping before rollout.
- The test adapter exercises the proposed 401, 403, 409 and 503 outcomes. A synthetic signed request succeeds only in an isolated app, and a provider substitute verifies that it receives just the message text. The working JWT profile, error and body-size rules remain provisional. [JWT claims](https://www.rfc-editor.org/rfc/rfc7519.html) · [JWT best practices](https://www.rfc-editor.org/rfc/rfc8725.html) · [PyJWT API](https://pyjwt.readthedocs.io/en/stable/api.html) · [Starlette request streaming](https://www.starlette.io/requests/)

### Verification

| Command | Actual outcome |
| --- | --- |
| `python3.12 -m venv /tmp/sakhi-ai-sprint-2c-venv` and `python -m pip --disable-pip-version-check install -r ai-service/requirements-dev.txt` from the worktree root | Installed PyJWT 2.15.1, cryptography 51.0.1, and the repository test dependencies after the package download was allowed. |
| `python -m pytest -q` from `ai-service/` | **113 passed**, including the original 34 AI tests. The focused command below passed **79 tests**. An initial test attempted to encode a null key ID, which PyJWT rejects when signing. Replaced that fixture with signed empty and missing key IDs and reran the suite. |
| `python -m ruff check .` and `python -m ruff format --check app/chat_api.py app/delegation.py app/replay.py app/request_body.py tests/test_delegation.py tests/test_request_body.py` from `ai-service/` | Passed. |
| `python -m unittest discover -s contracts -v` and `python -m pip check` from the worktree root | **2 shared contract tests passed** and no dependency conflicts. |
| `git diff --check` and new-file whitespace check | Passed. |

### Person 2 handoff

Use `python -m pytest -q tests/test_delegation.py tests/test_request_body.py` from `ai-service/` to exercise the isolated receiver without the backend. For the issuer's independent tests, generate an ephemeral RSA pair and a fixed clock. Derive the canonical account UUID from the verified synthetic session. Sign with the private key, issue a fresh UUIDv4 `jti` per HTTP attempt, and configure the receiver fixture with only the matching public PEM and `kid`. A retry keeps the logical `Idempotency-Key` while using a fresh delegation. Keep private key material out of fixtures on disk and out of the AI service.

Before a signed smoke test, agree on exact claims and key rotation, the consent source and ownership checks, the durable replay store and outage behavior, and the final wire-size, HTTP error and retry mappings. Hosted CI and a Person 2 proxy integration were outside this sprint.

### Sprint 2C acceptance review

Use `create_app(delegation_verifier=verifier)` with an ephemeral RSA public key, an injected clock and `InMemoryReplayStore` in an isolated ASGI test. The normal auth dependency now validates the signed request and maps authorization outcomes before body reads or provider resolution. The default module app still returns `401` before reading a body. Scope denial now includes the proposed Bearer challenge. The verifier compares the clock directly with integer `nbf - 5` or `iat - 5` to preserve the activation boundary even when floating-point addition would round up. Expiry remains exclusive at `exp + 5`.

The bounded reader rejects conflicting Content-Length and Transfer-Encoding headers delivered by ASGI. On HTTP/1.x, the route's error response to that combination requests connection closure. The HTTP server or proxy may reject malformed framing before routing. JWTs, storage exceptions and account IDs are absent from the exercised error responses and logs. The recording adapter received only the message text. Replay protection remains atomic and bounded in process, with expired reservations reclaimed on demand. An unavailable or full store returns `503` before any body read. Shared restart-safe storage is still required for signed traffic.

A schema-valid 4,000-code-point message encoded as compact JSON used 48,014 bytes with escaped supplementary characters and 16,014 bytes with UTF-8. The candidate 32 KiB limit returned `422` for the escaped body and `200` for the UTF-8 body. Recommend joint approval of 64 KiB on the controlled internal hop, with the backend validating and serializing compact UTF-8 JSON and the 4,000-character schema preserved. If the services retain 32 KiB, agree on compact UTF-8 serialization without escaping non-ASCII characters as a requirement for that hop. Arbitrary JSON whitespace can exceed either cap. The shared contract and candidate limit were left as proposed. The exercised `401`, `403`, `409`, `422` and `503` use documented statuses and the common error envelope. Treat `413` as a joint contract decision because the operation does not declare it.

| Command | Actual outcome |
| --- | --- |
| `python -m pytest -q` in `ai-service/` | Baseline **113 passed**. After fixes, **119 passed**. |
| `python -m pytest -q tests/test_delegation.py tests/test_request_body.py` in `ai-service/` | **85 passed**. |
| `python -m unittest discover -s contracts -v` | **2 passed**. |
| `python -m ruff check .` and `python -m ruff format --check app/chat_api.py app/delegation.py app/main.py app/replay.py app/request_body.py tests/test_delegation.py tests/test_request_body.py` in `ai-service/` | Lint and Sprint 2C formatting passed. The broader `ruff format --check app tests` flagged the pre-existing formatting of `tests/test_health.py`. |
| `python -m pip check` and `docker compose config --quiet` | Passed. |
| `docker build -t sakhi-ai-sprint-2c-acceptance ai-service` and `docker run --rm --network none sakhi-ai-sprint-2c-acceptance python -c …` | Built successfully. The in-image Python check passed `pip check` and verified PyJWT 2.15.1 and cryptography 51.0.1. In-process ASGI returned health `200`, default auth `401`, isolated signed mock `200`, replay `409` and ambiguous framing `422`. |
| `git diff --check` and `git diff --no-index --check /dev/null <new-file>` | Tracked and new Sprint 2C files passed whitespace checks. |
| `gh pr view 1 --repo sg-1-5/Sakhi-Ai --json number,state,headRefName,headRefOid,baseRefName,updatedAt,url` | PR #1 remained open with head `9a3946e7afc08eeabbe0c6c29784d6f27b89ca42` targeting `develop`. The separate PR checkout was clean. |

The isolated Person 1 slice is ready for a local commit on the existing branch stacked on PR #1. Joint review of the provisional profile and proxy requirements is still required before signed traffic. No Person 2 changes, shared contract edits, commits or remote writes were made during acceptance.
