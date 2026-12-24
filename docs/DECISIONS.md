# Architecture decisions

| ID | Status | Decision and trade-off |
| --- | --- | --- |
| ADR-001 | Accepted | Two FastAPI services and one Next.js frontend in a monorepo. Contracts enable separate work while introducing network failure and versioning concerns. |
| ADR-002 | Accepted | Canonical health records and identity live in the platform backend. Scoped APIs cost an additional hop and keep LLM-facing code away from databases containing canonical records. |
| ADR-003 | Accepted | SQL dates for observations, IANA zone for interpretation and UTC for operational timestamps. Missing records stay unknown. |
| ADR-004 | Accepted for development design | Share a local PostgreSQL instance when needed with isolated schemas and roles. Independent production databases remain an option if isolation or scaling calls for them. |
| ADR-005 | Accepted | Phase 0 uses Python 3.12, Node 22, FastAPI and Next.js with Tailwind. Defer shadcn/ui, database packages, LangGraph, vector storage, ML and workers until their features. Separate development dependency lists keep runtime images smaller. |
| ADR-006 | Accepted for contract draft | Use browser sessions plus CSRF and short-lived asymmetric service delegations. Key rotation, proxy placement and session storage enter Phase 1. |
| ADR-007 | Accepted | Version the design OpenAPI separately from runtime FastAPI docs. Validate fixtures in CI. Cross-review contract changes and add runtime conformance checks as routes become live. |
| ADR-008 | Accepted | Use a deterministic safety gate ahead of optional agent execution. Clinical thresholds and emergency wording remain outside Phase 0. |
| ADR-009 | Approved in principle; contract review pending | Reuse authenticated `GET /api/v1/cycles` for a user's own period history. Optional `from_date` and `through_date` inclusively bound `start_date`; reject invalid dates and reversed ranges. Return ongoing and completed records with nullable `end_date`, ordered by `start_date DESC, id DESC`, using account-, normalized-filter-, and effective-page-size-bound keyset cursors. Pages are not a snapshot, so intervening changes may cause omissions or repeats. All documented responses are `no-store`; cursor errors are sanitized. Health data and sensitive query values, including dates and cursors, stay out of logs, traces and other telemetry. A future deterministic analytics adapter may select at most 12 records, reorder them chronologically, and receive a trusted `as_of` separately. User history access does not grant AI access; real AI retrieval requires consent for its specific approved processing purpose, verified delegation and the applicable internal tool grant. No new consent scope or policy is approved here. Person 1 approved the design in principle; both developers must review this exact shared-contract update before implementation. |
| ADR-010 | Observation contract ratified jointly; implementation pending | Both developers explicitly approved the [observation contract decisions](OBSERVATION_RATIFICATION_PROPOSAL.md) on 2026-12-24: missing versus zero/false/unknown, complete anchored windows for counts and overflow, named-product replacement events, validated IANA offsets and elapsed intervals, occurrence chronology, explicit same-owner period links and unlink on deletion, note exclusion, revisions, seven-day minimal keyed receipts, authorization recheck and sanitized 409/410/204 replay outcomes. This approves shared-contract semantics, not persistence, public deployment, retention beyond receipts or AI processing. The [shared integration proposal](SHARED_INTEGRATION_DECISION_PROPOSAL.md) remains subject to separate joint approval. |
| ADR-011 | Shared AI integration contract proposal; joint approval pending | The OpenAPI and integration proposal define purpose-specific consent vectors, delegation and replay requirements, bounded context, backend-owned conversations/memory, authorization rechecks, governed citations, idempotency, purge acknowledgements and reminder planning. This is contract-only and does not authorize new consent purposes, retention durations, persistence, live notifications, runtime integration or real-user processing. ADR-010 remains unchanged and applies only to its ratified observation semantics and receipt lifetime. |

## Open decisions

- Sprint 2E implementation: the observation meanings and seven-day receipt behavior are ratified in ADR-010. Still decide any separate historical period-link retention, future free-text note retention, broader export/erasure and backups. AI-processing purposes and policy versions remain separate joint decisions before any real-data retrieval.

- The consent policy-version lifecycle still requires a separate joint decision; ADR-009 does not approve new consent scopes or AI retrieval.

- Owners and GitHub branch protections, plus permanent private incident intake.
- Token TTL beyond the initial service maximum, key storage and rotation procedure, browser session lifetimes, local HTTPS workflow and production deployment boundaries.
- Cross-service export and purge job contract, retention and idempotency windows, backup expiry, target jurisdictions, provider/vendor terms, report expirations and notification channels.
- Clinical review ownership, approved rules and escalation copy, license-approved corpus, embedding model and evaluation targets.
- Minimum history and prediction interval target, with a policy for ambiguous logging gaps.
- Post-Phase 0 deployment target, storage/key management, observability and dependency locking policy for Python.
