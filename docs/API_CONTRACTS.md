# API contracts

[OpenAPI v1 draft](../contracts/v1/openapi.json) defines HTTP methods, paths, schemas, input constraints, authorization and error responses. [Synthetic fixtures](../contracts/v1/mocks.json) are keyed by operation ID with request data, success status and body where applicable. The service processes implement only `GET /health` in Phase 0.

| Surface | Scope |
| --- | --- |
| Application public API `/api/v1` | Registration, session lifecycle, profile, consent, period start/end/correction/deletion and history, symptoms, bleeding, predictions, anomaly status, chat and history, memory, notification preferences, reports, data export and account removal |
| AI internal API `/internal/v1` | Chat, conversation history and semantic memory operations |
| Backend internal API `/internal/v1` | Scoped cycle history, period start/end, symptom/bleeding logging, next-period predictions and anomaly status |
| Operations `/health` | Independent liveness on both service ports |

## Normative conventions

Use JSON and UTF-8 unless an operation defines another media type. Structured objects reject unknown fields. UUIDs and timestamps are canonical text. Calendar dates are reported in the event's IANA timezone. Resolve relative dates using a trusted current clock and profile zone. Pagination cursors are opaque and bound to account and filters. Accept a default limit of 20 and maximum of 100. List operations use deterministic ID tie-breakers. Missing or foreign resources share the same 404 behavior. Never include supplied credentials, notes, message text, storage identifiers or stack traces in errors. Return `Retry-After` where appropriate for 429 or temporary 503.

Use same-origin cookies for browser auth, an allowed Origin for state changes and a session-bound CSRF token on authenticated writes. Public registration and sign-in use Origin checks. Use signed short-lived scoped delegations for internal auth as specified in [privacy and security](PRIVACY_AND_SECURITY.md). OpenAPI security scope strings on internal operations document required JWT claims. No model-generated or body user ID is accepted. Apply ownership, consent and scope checks to each read, write and replay.

Record-changing operations requiring `Idempotency-Key` must persist the final result with the mutation or durable job in one transaction. Scope by authenticated subject, operation (including resource path), and key. Fingerprint the validated request, including conditional headers, without retaining password or raw sensitive text in the idempotency store. An identical retry returns the original status and body. A changed fingerprint or outstanding operation returns 409 with a distinguishable error code. Cross-service callers propagate a stable key for the same action. Recheck authorization before replay. Account deletion disables the session immediately, so subsequent authenticated retries can receive 401. Login intentionally creates a fresh session per successful request. Logout is an idempotent revocation even after its session cookie has expired. Keep idempotency metadata for a review-approved replay window.

For confirmed agent writes, the AI service first returns an internal typed proposal. The backend validates and registers the exact payload, account and expiry, then sends only the proposal ID and summary to the browser. The backend issues `X-Action-Grant` on explicit confirmation and binds it to the canonical write and stable action key. The AI service forwards the grant unchanged with the tool request. The backend validates eligibility and consumes the grant in the write transaction.

Use no-store for health records, history, reports, export and auth responses. Only confirmed period starts mark observed early or late cycles. When a prediction is unavailable, return `insufficient_history` with null estimate/interval fields. Keep severity, overflow and leakage separate. Reports use inclusive date windows and reflect user-reported events.

Phase 1 commitment covers the mock AI chat adapter and core platform accounts, profile/consent and period endpoints listed in the phase prompts. Product contracts remain subject to cross-review. Use the fixtures to run mock transports in-process during development without auth bypass on real routes.
