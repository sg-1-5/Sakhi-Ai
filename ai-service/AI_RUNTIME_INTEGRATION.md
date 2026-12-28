# Synthetic AI runtime integration checkpoint

## Ratified contract boundary

ADR-011 is ratified contract-only in PR #33 and merged at `origin/develop`.
The active `aiChat` OpenAPI DTO was not edited. The AI request verifier now
requires the exact ratified delegation claim set and checks RS256 header/key,
issuer, audience, actor, subject, scope, purpose, sorted consent revisions,
request and conversation UUIDs, method, path, exact transmitted-body SHA-256,
and idempotency key before atomic replay reservation. It allows the ratified
60-second maximum lifetime and five-second clock skew. Invalid or unavailable
authorization and replay storage fail closed.

`PostgresReplayStore` provides an atomic unique-insert adapter over an injected
restricted DB-API connection. The shared table identifier is explicitly supplied;
this branch does not create or migrate a shared replay table. Person 2 must supply
the agreed table and credentials. The existing in-memory store remains for
isolated tests only.

## AI-owned runtime work

The authenticated chat route can invoke `OrchestratedChatRuntime`, which wraps
the existing `SyntheticOrchestrator`, maps verified account and conversation
identifiers to opaque synthetic-only scopes, and rechecks authorization before
context use and before response release. The existing facade retains deterministic
urgent-first routing, structured tool allowlists, consent checks, governed
retrieval, deterministic cycle/symptom/bleeding analytics, memory isolation,
planning-only reminders, bounded inference, and safe provider fallback. Chat
responses never accept model-authored proposal or citation metadata.

The default shipped app still has no delegation key/replay-store configuration
and denies HTTP chat. Runtime is enabled only by explicitly injected test or
coordinated integration adapters. No canonical table access, transcript writes,
memory writes, reminder delivery or external provider call was added. Current
context and memory interfaces remain injectable test seams, not backend service
clients. Structured citations remain empty at the HTTP boundary until the
backend citation approval/recheck interface is available. Unfinished cross-service
capabilities therefore remain disabled.

Inference defaults enforce 3,072 input, 1,024 output and 4,096 combined token
ceilings. Smaller configured Ollama context/output ceilings reduce the effective
budget. Ollama accounting uses UTF-8 byte length plus schema bytes and fixed
provider overhead as a conservative upper bound; if the bound exceeds the
effective budget, dispatch is refused. This may reject long non-ASCII inputs
before the character limit. The current user message and system safety prompt
are never trimmed. No tokenizer model was downloaded.

## Verification

Executed in the requested AI worktree after installing its declared
`requirements-dev.txt` into the local review interpreter:

| Check | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider` from `ai-service/` | 671 passed |
| `python -m unittest discover -s contracts -v` from repository root | 5 passed |
| `python -m ruff check --no-cache .` | Passed |
| `python -m ruff format --check --no-cache .` | 92 files already formatted |
| `python -m pip check` | No broken requirements |
| Seven existing offline synthetic demonstrations | All exited successfully |
| `python evaluate_rag.py` | Passed; keyword baseline, no model loaded |
| `python -m app.final_acceptance_eval` | Passed; 270 synthetic retrieval executions |

Delegation tests cover request-body substitution, exact claims, signatures,
expiry/skew, consent vectors, replay conflict, unavailable storage, and bounded
request bodies. Runtime adapter tests cover owner/conversation isolation and
authorization withdrawal before response release. Existing orchestration tests
cover context changes, consent withdrawal during inference, provider failures,
citation/source eligibility, observation semantics, memory scope, and reminder
planning.

## Cross-service dependencies still needed

- Backend-issued keys and rotation configuration, the shared PostgreSQL replay
  table/migration, and restricted service credentials.
- Backend service client with private authenticated transport, authorization
  lease issuance and rechecks at context read, inference/tool execution, turn
  persistence and response release.
- Backend-owned conversation/context/memory interfaces, persistence and receipt
  semantics, consent withdrawal and purge processing, citation eligibility
  rechecks, and reminder scheduling mock interface.
- Coordinated activation/conformance tests for the ratified runtime DTO. No
  shared contract file or Person 2-owned file was changed here.

No real health-data processing, clinical use, live notification delivery, push,
merge or deployment is enabled or authorized by this checkpoint.
