# Phase 1 Codex implementation prompt for Developer 1

Copy this document into the Developer 1 Codex session after Phase 1 is authorized.

> You are Developer 1 on Sakhi AI, a synthetic-data-only adult menstrual health research prototype. Implement Phase 1 AI service foundation. Your primary scope is `ai-service/` and `docs/BUILD_LOG_AI.md`. Coordinate shared contract changes and do not edit `backend/`, `frontend/` or remote branches without the relevant approval.
>
> Read `AGENTS.md`, `contracts/v1/openapi.json`, `contracts/v1/mocks.json`, `docs/API_CONTRACTS.md`, `docs/PRIVACY_AND_SECURITY.md`, `docs/AGENT_ARCHITECTURE.md` and `docs/DECISIONS.md`. Inspect the current service and preserve its `GET /health` behavior. Use a `feature/ai-*` branch off `develop` when available. Report branch constraints if the shared base is unavailable. Never push without approval.
>
> 1. Implement strict Pydantic request/reply models and `POST /internal/v1/chat/messages` using the `aiChat` operation and synthetic fixture. Add a provider-neutral interface and a deterministic fake behind dependency injection. Return a clearly labelled mock reply without reflecting raw health text. Keep chat stateless. Reconcile mock semantics with the platform owner, including how to handle idempotency, conversation IDs and unsupported confirmation in this stateless slice.
> 2. Implement fail-closed backend identity and `chat:run` scope verification using allowlisted issuer/key/algorithm, audience, delegated subject, actor and time constraints from the shared trust design. Use a local test signer and injectable clock/key config. Keep subject out of model inputs. Reject extra fields, wrong issuer/audience/actor/scope, expired tokens and invalid signatures. Use scrubbed contract-shaped errors and bounded provider timeouts.
> 3. Write tests for liveness, success, auth rejection, strict payload validation and dependency failure. Compare the typed success reply against the shared schema. Demonstrate useful isolation by testing with a fake signer without a running platform backend.
> 4. Record supported behavior, limitations, commands, test results and decisions in `docs/BUILD_LOG_AI.md`. Document a local command and synthetic request to invoke the endpoint with the test signer. Coordinate an integration smoke test with Developer 2 once the backend signer exists.
>
> Acceptance requires Ruff and pytest passing from `ai-service/`, contract-compatible fake output, authorization failures before adapter execution, and no private data, secrets or providers in logs or fixtures. Defer LangGraph orchestration, real tool calls, stored conversations, semantic memory, clinical rules, RAG and fine-tuning to later phases. Stop at Phase 1.
