# Platform operation and release gates

Status: local development guidance. This document is not deployment approval.

## Existing configuration

The backend validates database URLs, the authentication secret, a dedicated cursor key ring, and explicit HTTPS origins when `ENVIRONMENT=production`. Production session cookies are host-only, `HttpOnly`, `SameSite=Lax` and `Secure`; state-changing authenticated routes require Origin and session-bound CSRF checks. Public registration/login have bounded in-process rate limits. Docker Compose binds frontend, backend and AI service host ports to loopback and does not publish PostgreSQL. The backend and AI service expose liveness endpoints; Compose waits for PostgreSQL health and checks application liveness.

Use a secret manager for the PostgreSQL roles, auth secret, and cursor keys. Never put these in images, logs, telemetry, browser bundles or committed files. Rotate cursor keys by adding a new active key, keeping the prior key available for at least the configured cursor lifetime, then retiring it. Session-secret rotation is a separate operation and can invalidate active sessions. Deploy behind HTTPS with an explicit browser origin in `AUTH_ALLOWED_ORIGINS`; verify proxy forwarding and cookie attributes in the actual deployment environment.

## Migration, backup and rollback

1. Take a verified database backup using an authorized operations account and store it outside source control with access controls and retention rules. Rehearse restoration into an isolated environment. A backup command alone does not prove recovery.
2. Confirm the target migration revision and restricted migration role. Run the migration profile before starting code that needs the new schema. Review irreversible data transformations separately.
3. Verify `alembic_version`, backend liveness, a synthetic restricted-role operation, and application routes. Keep runtime and migration roles separate. Do not grant the runtime role schema ownership or consent-history mutation rights.
4. On failure, stop new traffic and roll back the application image first. Use an Alembic downgrade only when that specific migration has been proven safe with retained data. Restore from the verified backup when a schema downgrade cannot preserve data. Record incident timing, revision, and affected requests without private payloads.

## Readiness and monitoring before public use

Current `/health` endpoints are liveness checks. They do not prove database readiness, successful migrations, external provider availability, approved knowledge sources or notification delivery. The Compose frontend image runs the Next development server; a production image and deployment-specific probes still require review. Do not treat a healthy Compose project as production readiness.

The Uvicorn access filter redacts cycle-history and observation query strings plus period and observation record path identifiers. Deployment must separately verify equivalent redaction in Next, reverse proxies, gateway logs, APM traces, metrics labels and error reporting. Query dates, cursors, record IDs, notes, prompts, credentials and health data must never enter telemetry. Use bounded retention and access for operational logs. Verify all third-party observability integrations before enabling them.

Before public exposure, both developers must review distributed authentication rate limiting, resource limits for password hashing and inference, durable cancellation and withdrawal handling, account-erasure orchestration, incident response, dependency scanning and CI gates, source governance, clinical and legal approval, and the real AI delegation boundary. ADR-010 observation record semantics are ratified; AI-processing consent and shared delegation remain unapproved. The synthetic notification and chat previews have no delivery or AI connection and must remain clearly labeled until jointly authorized interfaces and policies exist.


## Observation receipt retention

After migrating through `20261224_05`, schedule `python -m app.observation_retention` at least daily using the restricted runtime `DATABASE_URL`. This job removes expired seven-day minimal receipts in bounded transactions. It needs no migration credential and must not print the database URL or request metadata. A same-key request after expiry is evaluated as a new operation. Monitor job success and backlog by aggregate counts only; do not label metrics with account IDs, dates, cursors or receipt keys. The application does not yet deploy this schedule automatically.

Before public use, verify observation URL/query/body redaction in the actual reverse proxy, Next runtime, APM, traces and error reporting; the local Uvicorn and Compose checks do not establish those external controls. Real observation retrieval by AI remains disabled until jointly approved purpose-specific consent, delegation and tool grants exist.
