# Platform build log

## Phase 0 · 2026-12-10

Initial `main` tracked a heading-only README. The environment had Python 3.14 by default, Python 3.12 available, Node 22, npm 10, Docker 29 and Compose v5. Chose Python 3.12 and Node 22 as shared development targets. The new runtime has a static Next.js page and two standalone FastAPI liveness routes.

| Command | Actual outcome |
| --- | --- |
| `git status --short --branch`, `git ls-files`, `git log -4 --oneline`, tool version checks | Initial repository clean with one commit. |
| `npm install --no-audit --no-fund --cache /tmp/sakhi-phase0-npm` | Generated the frontend lockfile. Docker also completed `npm ci` against it. npm reported the ESLint 9 deprecation warning. |
| `python3.12 -m venv /tmp/sakhi-phase0-venv` and venv `python -m pip install -r backend/requirements-dev.txt` | Passed after approved network access to the package index. |
| Venv `python -m ruff check .` and `python -m pytest -q` from `backend/` | Ruff clean, 1 test passed. |
| `npm run lint` from `frontend/` | Passed without lint findings. |
| `docker compose exec -T frontend npm run build` | Production build and TypeScript passed. Host sandbox retries hit a Turbopack worker-port restriction. |
| `python3 -m unittest discover -s contracts -v` | 2 passed, covering fixtures for 44 operations and shared error responses. |
| `docker compose config --quiet`, `docker compose up --build --wait --wait-timeout 120` | Configuration parsed and all three apps reached healthy. After the ASGI smoke-test change, the two Python images were rebuilt and became healthy again. |
| HTTP requests to `127.0.0.1` on 8000, 8001 and 3000 | Both health replies matched status and service. The homepage returned HTTP 200 with the expected title. |
| Workflow YAML parse, `git diff --check`, local Markdown link and whitespace checks | Passed locally. Hosted workflow execution is pending an authorized push. |

## File inventory

- Updated root `README.md`. Added `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`, `.gitignore`, `.env.example` and `docker-compose.yml`.
- Added `.github/CODEOWNERS` and `.github/workflows/ci.yml`, plus `data/synthetic/README.md` and `infrastructure/README.md`.
- In each of `backend/` and `ai-service/`, added `app/main.py`, `tests/test_health.py`, `Dockerfile`, `.dockerignore`, `requirements.txt` and `requirements-dev.txt`.
- In `frontend/`, added `app/page.tsx`, `app/layout.tsx`, `app/globals.css`, `Dockerfile`, `.dockerignore`, `package.json`, `package-lock.json`, `tsconfig.json`, `next.config.ts`, `eslint.config.mjs` and `postcss.config.mjs`.
- In `contracts/`, added `v1/openapi.json`, `v1/mocks.json`, `test_contract.py` and `requirements-dev.txt`.
- In `docs/`, added `PRODUCT_REQUIREMENTS.md`, `SYSTEM_ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `AGENT_ARCHITECTURE.md`, `MEMORY_DESIGN.md`, `API_CONTRACTS.md`, `ML_STRATEGY.md`, `RAG_STRATEGY.md`, `MEDICAL_SAFETY.md`, `PRIVACY_AND_SECURITY.md`, `EVALUATION_STRATEGY.md`, `TEAM_RESPONSIBILITIES.md`, `DEVELOPMENT_ROADMAP.md`, `TASK_BOARD.md`, `INTEGRATION_PLAN.md`, `DECISIONS.md`, both build logs and both `phases/PHASE_01_*.md` prompts.

Next phase begins with the local PostgreSQL and account/cycle slice in the [Platform implementation prompt](phases/PHASE_01_PLATFORM.md). The [decision record](DECISIONS.md) lists pending trust, retention, clinical and release choices.

## Phase 1 persistence foundation · 2026-12-12

Implemented only the persistence foundation on `feature/platform-phase-1`: no platform API routes, authentication flow, frontend changes, predictive ML, or AI-service changes were made. All test values and CI credentials are explicitly synthetic.

The local Compose topology now includes PostgreSQL 16 on its internal network without a host port mapping. It initializes distinct administrative, migration, and runtime roles from environment variables. The `backend-migrate` service is an explicit Compose profile; API startup does not apply schema changes. This changes shared Compose behavior and should receive Person 1 review before merge, although the AI-service image, endpoint, and contract are unchanged.

| Command | Actual outcome |
| --- | --- |
| `python -m compileall app alembic` | Passed with Python 3.13 available on this workstation. The repository target remains Python 3.12. |
| `python -m pip install -r requirements-dev.txt` | Passed after approved package-index access; installed SQLAlchemy, Alembic, psycopg and pydantic-settings. |
| `python -m ruff check app tests alembic` | Passed. |
| `python -m pytest -q tests -p no:cacheprovider` | 1 passed (health), 6 PostgreSQL tests skipped because disposable test database URLs were intentionally not configured. |
| `DATABASE_MIGRATION_URL=... DATABASE_RUNTIME_ROLE=sakhi_runtime python -m alembic upgrade head --sql` | Passed: generated PostgreSQL transactional DDL, including the `btree_gist` extension, tables, constraints, overlap guard, grants and Alembic revision. No server connection is made by `--sql`. |
| `docker compose --profile migrations config --quiet` with synthetic environment values | Passed. |
| `python -m unittest discover -s contracts -v` | 2 passed; the versioned shared contract was not modified. |
| `docker compose --profile migrations config --quiet; docker compose --profile migrations up --build -d postgres; docker compose --profile migrations run --rm backend-migrate` | Could not run: Docker Desktop Linux daemon was unavailable (`//./pipe/dockerDesktopLinuxEngine` did not exist). Therefore fresh-database apply and rollback were not claimed as verified on this workstation. |

### Persistence implementation

- Added environment-only database configuration, pooled SQLAlchemy engine and request-scoped `get_db` dependency with guaranteed close.
- Added models and initial Alembic revision for accounts, one-to-one profiles, hashed-token sessions, append-only consent events, account-scoped periods, and idempotency metadata. Passwords and session tokens are represented only as hashes.
- Added database guards for normalized unique email; profile validity; owner foreign keys; unique period starts; inclusive end-date ordering; source/revision constraints; one open/overlapping-period exclusion per account; and account-scoped idempotency keys.
- Added real-PostgreSQL test coverage for connectivity, migrated schema, model creation, required/FK/unique/interval constraints, rollback behavior, and downgrade/reapply. CI provisions a disposable PostgreSQL service to execute those tests.

### Remaining verification and coordination

- Start Docker Desktop (or supply a disposable PostgreSQL database ending in `_test`) and run the exact Compose migration command plus `TEST_DATABASE_MIGRATION_URL`, `TEST_DATABASE_URL`, and `TEST_DATABASE_RUNTIME_ROLE` database tests.
- Person 1 should review the shared Compose change: it adds a private database and migration profile but does not alter `ai-service`. Both developers should review production role provisioning and secret delivery before any deployment.
- The migration role performs `CREATE EXTENSION btree_gist`; confirm the selected managed PostgreSQL provider permits this extension before production planning.

## Phase 1B persistence verification · 2026-12-12

Verified the existing persistence implementation on `feature/platform-phase-1` with the user-supplied local environment file. Commands loaded configuration only into their process and did not print passwords. PostgreSQL remains internal to the Compose network (`5432/tcp` only); no existing database was dropped. A new disposable `sakhi_test` database was created because it was absent and remains available locally after verification.

| Command / check | Actual outcome |
| --- | --- |
| `docker compose --profile migrations config --quiet` | Passed. |
| `docker info --format '{{.ServerVersion}}'` | Passed; Docker Engine 29.5.3 available. |
| `docker compose --profile migrations up -d postgres` | Passed; PostgreSQL 16 became healthy. |
| `docker compose --profile migrations run --rm backend-migrate` | Passed; applied revision `20261212_01` to the local development database. Re-run after rebuilding the image completed at head with no further revision. |
| Development permission query | Passed: runtime role has `USAGE` on `public` and `SELECT`/`INSERT` on `accounts`; it does not have `CREATE` on `public`. |
| Development constraint query | Passed: normalized-email, period start uniqueness, date ordering, and no-overlap constraints are present. |
| Disposable PostgreSQL test suite | Final result: **7 passed, 0 failed, 0 skipped** in 4.15s. It covers connectivity, migrated tables, model creation, required/FK/unique/period overlap constraints, transaction rollback, runtime DDL denial, migration downgrade, and reapplication. |
| Host `python -m pytest -q tests -p no:cacheprovider` | 1 passed, 7 skipped. The seven database tests correctly skip on the host because it has no host-exposed disposable PostgreSQL URL; they passed in the Compose-network test container instead. |
| `python -m ruff check app tests alembic` | Passed. |
| `git diff --check` | Passed. |

## Sprint 2A authentication acceptance · 2026-12-12

Completed backend-only authentication on `feature/platform-auth`. No AI-service, shared OpenAPI contract, frontend, commit, push, or merge action was performed. All exercised records use synthetic accounts only; no secret, password, cookie token, or CSRF value was printed.

- Registration creates `accounts`, the required default `profiles` row, and a durable `idempotency_records` result in one transaction. The record contains response metadata plus an HMAC-SHA-256 request comparison value only; it never stores a password or raw registration body. An identical key/request replays `201`; changed credentials with that key and a pre-existing email under another key return `409`. The normalized-email uniqueness constraint is the concurrency backstop.
- Argon2id password hash/verify calls use AnyIO worker threads. Unknown-email login verifies a fixed dummy hash to narrow timing differences. Browser sessions are random opaque tokens; database storage contains SHA-256 token and CSRF hashes only.
- CSRF is an HMAC-SHA-256 derivation for one session token with a separate `sakhi-auth-csrf-v1` domain label. Active logout requires both allowed Origin and matching CSRF. Missing, expired, or revoked cookies retain Origin-checked idempotent `204` behavior. Auth responses use `Cache-Control: no-store`.
- Session cookies are host-only (`Path=/`, no Domain), `HttpOnly`, and `SameSite=Lax`; `Secure` is enabled for `ENVIRONMENT=production`, while loopback development remains non-Secure.
- Fresh-volume bootstrap transfers `public` schema ownership to the migration role after granting its limited database/schema privileges. The runtime role does not gain schema ownership.

| Command / check | Actual outcome |
| --- | --- |
| Argon2id benchmark (3 hashes, 3 verifications) | Memory cost **65,536 KiB (64 MiB)**, time cost **3**, parallelism **4**; mean hash **147.4 ms**, mean verification **174.8 ms** on this Windows workstation. Parameters were not weakened. |
| Disposable `sakhi_auth_sprint2_test` migration rehearsal | Fresh install, head upgrade, downgrade, and reapplication passed under the restricted migration role. Existing development databases and volumes were not deleted. |
| Complete backend suite in Compose test container | **22 passed, 0 failed, 0 skipped** in **9.95 s**. Covers migrations/permissions, registration replay/conflict/concurrency, rollback, login, token hashing, expiry/revocation, session isolation, CSRF/origin/logout, cookies, and sensitive-response handling. |
| Focused cross-session CSRF / expiry check | **1 passed** in **5.01 s**. |
| Host primitive and health tests | **5 passed** in **3.45 s**, including production cookie attributes. |
| `python -m ruff check app tests` | Passed. |
| `python -m unittest discover -s contracts -v` | **2 passed**. |
| `docker compose config --quiet` and `git diff --check` | Passed. |
| Local Compose HTTP cookie-jar flow | Passed: registration `201`, login set session/CSRF, current session `200`, CSRF logout `204`, revoked session `401`. |

Before public deployment, add authentication rate limiting, abuse controls, credential/token-safe observability, and a lockout/recovery policy. At 64 MiB per Argon2 operation, worker concurrency must be bounded to avoid memory exhaustion under login/registration abuse. Special-character password handling remains a documented Compose URL-encoding limitation, not an implemented raw-interpolation escape feature. Health-data and AI-processing consent are not granted by registration.

## Sprint 1D permission hardening · 2026-12-12

Addressed the requested pull-request review changes without modifying `ai-service/`. The security correction is revision `20261212_02`, rather than an edit to the already-applied initial migration. It revokes the runtime role's schema-wide and default table privileges, then grants only the operations required for the current tables. In particular, `alembic_version` receives no runtime access and `consent_events` receives only `SELECT` and `INSERT`.

| Command / check | Actual outcome |
| --- | --- |
| Local development `backend-migrate` | Passed; upgraded `20261212_01` to `20261212_02`. |
| Development permission query | Passed: runtime cannot update `alembic_version`, update consent, or delete consent; it can read and insert consent. |
| Disposable `sakhi_test` PostgreSQL suite | **10 passed, 0 failed, 0 skipped** in 5.28s. Added checks for Alembic-version protection, append-only consent events, and database cascades on account deletion. |
| CI bootstrap probe | **10 passed, 0 failed, 0 skipped** in 4.31s after creating a new disposable `sakhi_ci_probe_test` database and running the same restricted migration/runtime role bootstrap used by CI. The new database was retained; no existing database or volume was deleted. |
| Host backend suite | 1 passed, 10 skipped; PostgreSQL tests skip without explicit disposable database URLs. |
| Ruff, contract tests, Compose configuration, `git diff --check` | Passed. Contract tests: 2 passed. |

### Review fixes

- Added explicit per-table grants in `20261212_02`; removed runtime access to `alembic_version` and schema-wide/default privileges.
- Made consent events append-only for ordinary runtime access. Direct update/delete is denied; an authorized account deletion relies on tested database `ON DELETE CASCADE` behavior.
- Set SQLAlchemy account relationships to `passive_deletes=True`, so loaded ORM relationship state does not issue child updates that conflict with database-managed cascades.
- CI now starts PostgreSQL as a separate admin user and uses `bootstrap_ci_roles.py` to create restricted migration and runtime roles. Both CI test URLs are validated by tests to target the same disposable database.
- Added `.gitattributes` to enforce LF line endings for shell scripts and enabled `psql` `ON_ERROR_STOP` in local bootstrap.
- Documented URI-safe local Compose passwords and percent-encoding requirements for deployment database URLs.

## Sprint 1C final acceptance · 2026-12-12

Performed the requested focused acceptance review on disposable synthetic databases. No commit, push, merge, or AI-service modification was made. The review found and fixed one additional security issue: ordinary runtime `DELETE` permission on `accounts` could invoke PostgreSQL `ON DELETE CASCADE` and erase consent history. Revision `20261212_03` revokes that permission. A future account-erasure workflow must use a separately authorized credential or narrowly scoped database operation; it is intentionally not implemented in this sprint.

| Acceptance check | Actual outcome |
| --- | --- |
| Runtime `alembic_version` privileges | Passed: `INSERT`, `UPDATE`, `DELETE`, and `TRUNCATE` each denied. |
| Runtime consent privileges | Passed: `UPDATE`, `DELETE`, and `TRUNCATE` each denied; `SELECT`/`INSERT` remain available. |
| Runtime account deletion | Passed: direct `DELETE` denied, so ordinary runtime access cannot cascade-delete consent history. |
| Authorized account deletion | Passed for both unloaded and loaded ORM dependent relationships. `passive_deletes="all"` delegates to database cascades without attempting to null a loaded profile primary key. |
| Fresh installation | Passed in a separate Windows PowerShell Compose project with a new volume/database. Bootstrap, all three migrations, and revision `20261212_03` completed successfully without changing existing development volumes. |
| Upgrade/downgrade/reapplication | Passed in the database suite: fresh install, explicit `20261212_01` → `20261212_02` privilege upgrade, downgrade to base, and reapplication to head. |
| Disposable URL validation | Passed: before `DROP SCHEMA`, tests require matching database name, host, port, runtime URL user, and distinct migration/runtime roles. |
| PostgreSQL acceptance suite | **13 passed, 0 failed, 0 skipped** in 4.74s. |
| Development migration | Passed: upgraded to `20261212_03`; direct permission query confirmed runtime cannot delete accounts or consent. |

Special-character password support is **documented but not implemented** in Compose URL construction. Local Compose credentials must remain URI-safe because Compose interpolates raw values into `postgresql+psycopg` URLs. Deployment systems must provide a fully percent-encoded URL or an equivalent secret-injection mechanism. This remains a configuration limitation, not tested escaping behavior.

## Sprint 2A authentication foundation · 2026-12-12

Started backend-only authentication and session management on `feature/platform-auth`. Added Argon2id password hashing through `argon2-cffi`, opaque browser session and CSRF credential hashing, origin checks, session expiry/revocation lookup, and contract routes for registration, login, current session, and logout. Password hashing and verification run in AnyIO worker threads, so Argon2 work does not block the asynchronous event loop. Registration creates a minimal non-consent profile transactionally; because the existing credentials contract has no profile fields, it uses `Member`/`UTC`/`en` pending later user profile completion.

`AUTH_SECRET_KEY` is now required configuration and must be at least 32 characters. It is intentionally blank in `.env.example`; no private `.env` was edited. Database-backed endpoint tests require that local setting plus the disposable PostgreSQL environment before they can be executed.

| Command | Actual outcome |
| --- | --- |
| `python -m ruff check app tests` | Passed. |
| `python -m pytest -q tests -p no:cacheprovider` | 3 passed, 13 PostgreSQL tests skipped without disposable database URLs. |
| `git diff --check` | Passed. |

Known gaps before Sprint 2A can be accepted: registration/login/session endpoint tests against restricted PostgreSQL, explicit idempotency persistence for registration, rate limiting, and local end-to-end cookie verification remain to be run after `AUTH_SECRET_KEY` is configured in the private local environment.

### Bugs found and fixed during verification

- Initial disposable-suite run: 5 failed and 2 passed; all five failures were runtime access attempts against tables hidden by the missing schema `USAGE` grant. The final rerun passed 7/7.
- `backend/.dockerignore` excluded `alembic.ini`, migration scripts, and migration requirements, preventing the migration image from building. Added narrow allow rules for those files.
- A fresh database granted runtime DML on tables but not `USAGE` on the `public` schema. Added the missing schema grant to the initial migration; the bootstrap configuration had masked this defect on the development database.
- PostgreSQL tests now locate `alembic.ini` relative to the backend test file rather than the test runner working directory, assert migration reapplication actually recreates `accounts`, and test that the runtime role cannot create schema objects.
- Added `path_separator = os` to the Alembic configuration, eliminating the observed Alembic deprecation warning.

## Sprint 1C CI failure resolution · 2026-12-12

Investigated pull request #2 failures using the supplied GitHub Actions logs because GitHub CLI is not installed on this workstation. No hosted rerun has been requested or claimed as passing.

### Confirmed root causes and fixes

- **`backend-database`:** the workflow configured PostgreSQL's service user as `sakhi_migrator` and also used that same superuser as the runtime test role. The runtime-DDL-denial test therefore correctly failed with “DID NOT RAISE ProgrammingError.” The workflow now creates a distinct synthetic `sakhi_runtime` login before tests, uses it for `TEST_DATABASE_URL`, and identifies it as `TEST_DATABASE_RUNTIME_ROLE`. The migration role remains the database owner for migration setup.
- **`integration`:** the Ubuntu runner completed Compose startup and both health requests, then failed with exit code 127 because `rg` is not installed on the hosted runner. Replaced that page-content assertion with POSIX `grep --quiet`, which is available on `ubuntu-latest`. This does not weaken the assertion.

`infrastructure/postgres/init-roles.sh` was checked as LF-only; its local container execution had already succeeded, so Windows line endings were not a cause.

| Command / check | Actual outcome |
| --- | --- |
| Workflow inspection and supplied hosted logs | Confirmed the two independent root causes above. |
| `docker compose --profile migrations config --quiet` | Passed. |
| `python -m ruff check app tests alembic` | Passed. |
| `python -m pytest -q tests -p no:cacheprovider` | 1 passed, 7 skipped; database tests correctly require explicit disposable database URLs on the host. |
| `python -m unittest discover -s contracts -v` | 2 passed. |
| PostgreSQL integration suite in the Compose network | **7 passed, 0 failed, 0 skipped** in 3.73s. |
| `docker compose up --build --wait --wait-timeout 120` | Passed: PostgreSQL, backend, AI service, and frontend all became healthy. |
| Local HTTP checks | Backend and AI health replies passed; frontend content check passed with `curl.exe`. Windows PowerShell `Invoke-WebRequest` raised a local null-reference error and was not used for the final assertion. |
| `git diff --check` | Passed. |

## Sprint 2A authentication acceptance review · 2026-12-12

Focused acceptance review found and fixed three security defects without changing `ai-service/`, shared OpenAPI, frontend code, or existing persistence revisions. No commit, push, merge, private secret, or real user/health record was involved.

- Added a process-local AnyIO capacity limiter around every Argon2 hash and verification. `AUTH_PASSWORD_MAX_CONCURRENCY` defaults to **4**, so one backend process permits at most four concurrent 64 MiB password operations. `abandon_on_cancel=False` retains the capacity slot until a worker actually finishes, and a cancellation regression test confirms a cancelled waiter cannot leak or bypass capacity.
- Registration keys are now globally unique only for the public `auth.register` operation, through revision `20261212_04`'s partial unique index. This prevents one public idempotency key from creating accounts for multiple emails while retaining the pre-existing account-scoped key behavior for future authenticated writes. Replay comparison is HMAC-SHA-256 keyed by `AUTH_SECRET_KEY`, domain-separated, and stores neither a password, raw body, session token, nor reusable credential.
- Replaced reflective FastAPI validation output with the contract-shaped generic `422 invalid_request` response, preventing invalid passwords from appearing in validation bodies. Logout cookie clearing now repeats the session cookie security attributes.
- Standardized application `HTTPException` replies on the shared `Error` envelope (`error.code`, generic message, generated request ID), fixing the remaining authentication error-body contract mismatch without exposing request values.

| Command / check | Actual outcome |
| --- | --- |
| Complete backend test suite with restricted migration/runtime PostgreSQL roles | **25 passed, 0 failed, 0 skipped** in **11.63 s**. Includes prior migrations, consent append-only and account-delete permissions, concurrent registration with same/different keys, CSRF isolation, expiry/revocation, validation redaction, error envelope, and password-limit cancellation coverage. |
| Host primitive/health regression suite | **7 passed, 0 failed** in **3.30 s**. |
| Existing development database migration | `docker compose --profile migrations run --rm backend-migrate` passed at head; revision `20261212_04` was applied non-destructively. Previously initialized volumes do not rerun the init script, but only require this normal Alembic upgrade. |
| Fresh disposable schema/database rehearsal | Passed through upgrade, downgrade, and reapplication under the restricted migration role. Fresh Compose volumes run the amended bootstrap, which transfers `public` ownership to that migration role; runtime remains `USAGE` only. |
| Contract tests | **2 passed**. |
| Ruff, Compose configuration, `git diff --check` | Passed. |

Remaining release work is operational rather than a Sprint 2A code defect: edge/WAF and per-account/IP registration/login rate limits, bounded process/replica concurrency sizing, credential-safe audit/metrics, lockout/recovery policy, HTTPS/production Origin configuration, secret rotation, and cross-owner review of shared authentication/security integration. Argon2 parameters remain 64 MiB, time cost 3, parallelism 4; they were not reduced.

## Post-merge regression verification · 2026-12-13

Verified clean merge commit `2d3b22e` on `feature/platform-auth` against `origin/develop`. The merge-base diff contains only intended platform authentication, Alembic, PostgreSQL bootstrap/configuration, tests, `.env.example`, and platform build-log changes; no `ai-service/`, frontend, or shared contract source file changed.

| Command / check | Actual outcome |
| --- | --- |
| Backend Ruff and host authentication/health tests | Ruff passed; **7 passed** in 2.74 s. |
| Merged AI-service compatibility | AI-service Ruff passed; **34 passed** in 1.78 s. The only warning was pytest cache directory access on Windows. |
| Shared contract tests | **2 passed** in 0.019 s. |
| `git diff --check` including `origin/develop...HEAD` | Passed. |
| Compose configuration | Passed with `docker compose config --quiet`. |
| PostgreSQL suite with restricted migration/runtime roles | **25 passed, 0 failed, 0 skipped** in **9.06 s** against the existing disposable synthetic database. |
| Integrated Compose startup | `docker compose up --build --wait --wait-timeout 120` passed: PostgreSQL, backend, merged AI service, and frontend all became healthy. Backend and AI health endpoints returned their expected service identities. |

## CI integration configuration fix · 2026-12-13

The hosted integration job failed before startup because Compose correctly required `AUTH_SECRET_KEY`, while the workflow supplied no CI environment value. Added a synthetic CI-only key at workflow scope; production and local development still obtain their secret from private configuration. Local validation with that same synthetic value passed: `docker compose config --quiet` and `git diff --check` both succeeded. Hosted CI has not yet rerun.

## Sprint 2A request-changes remediation · 2026-12-13

Addressed the authentication acceptance review findings without modifying `ai-service/`, shared OpenAPI, frontend features, or existing persistence migrations.

- Registration and login are synchronous FastAPI handlers, so their SQLAlchemy operations execute in FastAPI worker threads rather than the asynchronous event loop. They explicitly roll back the read transaction before handing off Argon2 work, releasing checked-out connections while password work runs.
- Password permits now use an explicit per-operation borrower. The permit is released only in `finally` after `abandon_on_cancel=False` waits for active Argon2 work to finish; cancellation cannot release capacity while memory-hard work remains active.
- Invalid `Settings` construction is wrapped as a safe `SettingsConfigurationError`, which is rendered as generic `503 service_unavailable` instead of returning Pydantic configuration details that can contain database URLs or secrets.
- Added bounded in-process per-client/per-operation rate limits for public registration and login, with `429 rate_limited` and `Retry-After`. Defaults are 10 attempts per 60 seconds and remain deployment-configurable. Distributed rate limiting at the edge remains required for multi-instance production deployment.
- Production mode now requires explicit HTTPS `AUTH_ALLOWED_ORIGINS`; Compose passes `ENVIRONMENT`, origins, and rate-limit settings through to the backend. Production cookies remain `Secure`, `HttpOnly`, and `SameSite=Lax`.

| Command / check | Actual outcome |
| --- | --- |
| Full restricted-role PostgreSQL backend suite | **28 passed, 0 failed, 0 skipped** in **10.05 s**. |
| Focused authentication primitive/health tests | **10 passed** in **3.16 s**. Covers safe configuration errors, rate-limit headers, cancellation ownership, and production HTTPS-origin/cookie rules. |
| Shared contract tests | **2 passed**. |
| Ruff, production-mode Compose config, `git diff --check` | Passed. |

GitHub CLI and browser automation access were unavailable on this workstation, so the open PR base could not be changed programmatically. Retarget it from `main` to `develop` in GitHub before re-requesting review. Hosted CI must be rerun after these changes are committed and pushed.

## Sprint 2B consent management · 2026-12-13

Implemented authenticated, append-only consent management on `feature/platform-consent` without modifying `ai-service/`, shared OpenAPI, frontend code, or database permissions. The existing contract defines effective-state `GET /api/v1/consents` and idempotent state-changing `PUT /api/v1/consents`; it defines no separate history endpoint. Historical `consent_events` remain preserved in PostgreSQL for authorized internal/audit use.

- Every consent change derives the account only from the verified session, enforces Origin plus session-bound CSRF, and appends a new event with a server timestamp. Reads and responses use `Cache-Control: no-store`.
- Effective state chooses the highest per-account/per-scope revision, with UUID as deterministic tie-breaker. Missing or withdrawn scope denies use. `has_affirmative_consent()` is reusable for future backend health processing, AI delegation, and memory work.
- Per-account/scope PostgreSQL transaction advisory locks serialize concurrent changes. The handler calculates the next revision only after acquiring that lock and stores the idempotency result in the same transaction.
- Idempotent replays return the original response; a changed request fingerprint returns `409`. The keyed fingerprint includes only canonical consent data and contains no session credential or sensitive health content.
- AI-specific consent purposes are not added here. Any purpose beyond the approved `semantic_memory`, `reminders`, and `history_retention` scopes—including AI-processing/delegation—requires joint platform/AI contract and privacy review.

| Command / check | Actual outcome |
| --- | --- |
| Full restricted-role PostgreSQL backend suite | **31 passed, 0 failed, 0 skipped** in **12.32 s**. Includes consent default denial, grant/withdraw/re-grant, deterministic revisions, replay, account isolation, CSRF/Origin denial, concurrency serialization, append-only history, and prior authentication/permission regressions. |
| Shared contract tests | **2 passed** in **0.029 s**. |
| `python -m ruff check app tests alembic` | Passed. |
| `docker compose config --quiet` and `git diff --check` | Passed. |

Remaining limitations: the in-process rate limiter is not distributed across replicas; public deployment needs a shared edge/application limiter and review-approved retention/purge orchestration. Consent history is deliberately not exposed as a new public endpoint because the shared contract does not define one.

## Sprint 2B consent acceptance review · 2026-12-13

Focused review found no confirmed consent integrity or authorization defect. Added regressions for an old idempotent grant replay after later state changes and for reuse of the same idempotency key with a different consent scope. The former returns only its durable historical response and does not append or change effective state; the latter returns `409`.

| Acceptance check | Actual outcome |
| --- | --- |
| Effective state / default denial | Passed: absence is denied by `has_affirmative_consent`; effective rows are ordered by revision and UUID tie-breaker. |
| Concurrent updates and advisory locks | Passed: separate request sessions produced revisions 1 and 2 under PostgreSQL transaction advisory locking. The PostgreSQL `pg_advisory_xact_lock` scope is database-wide across connections/processes and releases on transaction completion. |
| Atomic idempotency and replay | Passed: consent event plus replay record share one transaction; same key/different scope conflicts, and old replay creates no new event. |
| Authentication boundaries | Passed: session-derived identity, CSRF, Origin, expiry/revocation, and cross-account isolation regressions remain covered. |
| Consent-history permissions | Passed through existing restricted-runtime tests: UPDATE, DELETE, and TRUNCATE are denied; ordinary runtime account DELETE is denied, preventing indirect cascade deletion. |
| Final verification | **31 passed, 0 failed, 0 skipped** in **13.42 s**; shared contract tests **2 passed** in **0.025 s**; Ruff and `git diff --check` passed. |

`feature/platform-auth` remains unchanged by this consent branch. PR #6 was not modified. The branch is ready for a local commit after normal reviewer approval; hosted CI still requires a push and rerun.

## Consent integration verification — 2026-12-13

Verified merged `feature/platform-consent` commit `806949a` against `origin/develop` `869f624` using a newly created disposable PostgreSQL 16 container with restricted synthetic migration and runtime roles. No existing development database, volume, shared contract, or AI-owned source file was changed. The branch diff contains only the consent service/routes, backend test coverage, backend route registration, and this platform build log.

Two integration defects were found and corrected. Concurrent consent requests for different scopes use different advisory locks. If they reused the same idempotency key, one transaction could win the shared `(account_id, operation, key)` uniqueness race and the loser could raise an uncaught replay-fingerprint `ValueError` after rollback. `routes_consents.py` now maps that race to the contract-compatible `409 idempotency_conflict`; the focused regression verifies one `200`, one `409`, and only one appended event. The complete backend run also exposed a `Retry-After: 61` result for a 60-second authentication rate-limit window. `auth.py` now uses a ceiling of the remaining window rather than floor-plus-one, preserving enforcement and returning the correct bounded retry interval.

| Command / check | Actual outcome |
| --- | --- |
| Complete restricted-role PostgreSQL backend suite | **32 passed, 0 failed, 0 skipped** in **13.01 s**. Covers default denial; grant, withdrawal and re-grant; concurrent revision serialization; same-key cross-scope race handling; idempotent historical replay; atomic rollback; isolation; CSRF, Origin, expiry and revocation; append-only permission boundaries; and authentication rate-limit behavior. |
| Shared contract tests | **2 passed** in **0.026 s**. |
| Existing merged AI-service regression suite | **34 passed** in **2.01 s**. |
| Backend and AI Ruff; `pip check`; `git diff --check` | Passed. |
| Compose configuration and isolated full-stack smoke | Passed. A uniquely named Compose project on alternate loopback ports built all images; PostgreSQL, backend, AI service, and frontend were healthy; both health endpoints and the frontend title check passed. Test containers and network were removed without touching development resources. |

Remaining deployment limitations are unchanged: the authentication rate limiter is process-local, and consent enforcement for future AI delegation requires joint platform/AI approval of an approved purpose, signing boundary, durable replay store, and processing/retention policy. No public consent-history endpoint was added because the shared contract does not define one.

## Consent PR review corrections — 2026-12-15

Addressed the required consent review corrections on `feature/platform-consent` without modifying shared contracts or AI-owned code.

- Server-owned current policy versions are now defined per approved scope. The consent route rejects an unsupported supplied version with sanitized `422`, and `has_affirmative_consent()` fails closed for historical grants that no longer match the current version.
- `granted` now uses Pydantic `StrictBool`; JSON strings and numbers cannot become affirmative consent through coercion.
- Advisory locking sets a transaction-local PostgreSQL `lock_timeout` from `CONSENT_LOCK_TIMEOUT_SECONDS` (default five seconds). A timed-out lock rolls back and returns sanitized retryable `503 consent_unavailable` with `Retry-After: 1`.
- Common backend error envelopes now set `Cache-Control: no-store`, which covers consent authentication, validation, and conflict failures as well as successful consent responses.

| Command / check | Actual outcome |
| --- | --- |
| Restricted-role PostgreSQL backend suite | **32 passed, 0 failed, 0 skipped** in **24.20 s**. |
| Focused host primitive/health suite | **16 passed** in **6.85 s**, including strict consent boolean, current-policy, and no-store regressions. |
| Backend Ruff | Passed. |

## Consent PR #9 final verification — 2026-12-15

Verified the uncommitted consent review corrections in an isolated detached worktree using a newly created disposable PostgreSQL 16 container on a loopback-only alternate port. The test database used synthetic migration and restricted runtime roles; no development database, development volume, shared contract, or AI-owned source file was changed.

- The OpenAPI `setConsent` operation requires the current policy version and explicitly permits `503`; its fixtures and examples use `v1`. The implemented server-owned mapping is therefore `v1` for the three existing approved scopes. There is **no separate policy decision record that formally approves `v1`** in the repository, so joint platform/privacy approval must name that mapping (and its change process) before a production policy change.
- A current `v1` grant succeeds. A supplied `v0` version is rejected with sanitized `422 unsupported_policy_version`; persisted old-version affirmative events fail closed in `has_affirmative_consent()`. Withdrawal remains available using the current version, and an old idempotent grant replay returns only its historical receipt without appending an event or restoring the withdrawn effective state.
- A separate runtime connection held the exact transaction advisory lock while an authenticated competing request waited for the configured one-second test deadline. It returned `503 consent_unavailable`, `Retry-After: 1`, and `Cache-Control: no-store` after about one second. No consent event or `consents.set` idempotency record was committed. Releasing the lock allowed the same retry to succeed at revision 1, demonstrating transaction rollback and request-session/pool recovery.
- `503` and `Retry-After` are contract-compatible: OpenAPI defines `503` for `setConsent`, and it does not prohibit additional response headers. `Cache-Control: no-store` was verified on success, malformed/unsupported-version validation, unauthenticated access, CSRF and Origin denial, idempotency conflict, and lock-timeout responses.
- Compose now passes the documented `CONSENT_LOCK_TIMEOUT_SECONDS` setting to the backend (default `5`), so deployments can configure the bounded lock deadline rather than being limited to the code default.

| Command / check | Actual outcome |
| --- | --- |
| Focused policy/replay and separate-connection advisory-lock regressions | **2 passed** in **9.65 s**. |
| Complete restricted-role PostgreSQL backend suite | **40 passed, 0 failed, 0 skipped** in **22.62 s**. |
| Shared contract tests | **2 passed** in **0.032 s**. |
| Backend and consent-branch AI Ruff; `pip check`; `git diff --check` | Passed. |
| Latest merged AI suite at `origin/develop` `96d0ee7` | **191 passed** in **3.47 s**; Ruff passed in an isolated temporary worktree. The consent branch's older merged AI checkout has **34 passed** tests. |
| Compose validation and isolated full-stack smoke | Passed. A distinct Compose project on alternate loopback ports made PostgreSQL, backend, AI service, and frontend healthy; both API health endpoints returned their expected identities and the frontend title check passed. Its exact containers, network, and newly created volume were removed. |

The review fixes are ready for a local commit. Before final PR approval, merge or rebase the consent branch onto current `origin/develop` `96d0ee7` and repeat the integration checks; that integration step is intentionally not performed here. The formal owner and lifecycle for current consent-policy versions remains a joint platform/privacy decision.

## Consent PR #9 integration finalization — 2026-12-15

Committed the nine verified consent/platform files as `3936d9f` (`Fix consent policy validation, strict inputs and bounded advisory locks`), then merged the current `origin/develop` `96d0ee7` into `feature/platform-consent` without conflicts. The merge preserved the AI Sprint 3A implementation unchanged; no AI-owned file was edited by the platform work.

The final branch diff against `origin/develop` contains only the consent implementation and review hardening, their backend tests, platform configuration/documentation, and the already-reviewed authentication rate-limit correction carried by the consent branch. The OpenAPI `setConsent` operation explicitly allows `503`; `Retry-After` is an additive standard response header and is contract-compatible. Current-version withdrawal remains available after a policy upgrade; old affirmative events deny authorization, and historical receipts do not establish current consent.

| Command / check | Actual outcome |
| --- | --- |
| Complete restricted-role PostgreSQL backend suite | **40 passed, 0 failed, 0 skipped** in **15.81 s**. |
| Complete merged AI regression suite | **191 passed** in **4.59 s**. |
| Shared contract tests | **2 passed** in **0.029 s**. |
| Backend and AI Ruff; `pip check`; `git diff --check` | Passed. |
| Compose validation and final isolated full-stack smoke | Passed. A unique Compose project on alternate loopback ports made PostgreSQL, backend, AI service, and frontend healthy; both API health endpoints and the frontend title check passed. |

The smoke project uses only a newly created volume and will be removed after verification. The formal owner and lifecycle of consent-policy versions are still awaiting explicit joint platform/privacy approval, so `docs/DECISIONS.md` was intentionally not changed.

## Sprint 2C period tracking APIs — 2026-12-13

Added the contract-defined authenticated period start, end, correction, and deletion routes. The existing `periods` model and its unique-start, date-order, and PostgreSQL exclusion constraints were reused; no migration was needed. The contract defines no public period history or individual-record GET endpoint, so none was invented. Period CRUD remains available to the authenticated owner for correction and deletion; `history_retention` is reserved for future downstream retention/AI use and does not block those privacy rights.

Period business logic is in `app/periods.py`; route handlers enforce verified-session ownership, Origin and CSRF, scoped durable idempotency, `If-Match` revision checks for deletion, row locks for owned updates, and `Cache-Control: no-store`. PostgreSQL exclusion violations map to sanitized `409` responses. A rollback-state defect found during overlap testing was fixed by retaining the verified account ID before any flush can fail.

| Command / check | Actual outcome |
| --- | --- |
| Complete restricted-role PostgreSQL backend suite | **33 passed, 0 failed, 0 skipped** in **14.56 s**. |
| Backend Ruff | Passed. |

## Sprint 2C final acceptance — 2026-12-14

Reviewed period concurrency and integrity without changing the schema. The period service relies on PostgreSQL's account-scoped exclusion constraint as the final guard against concurrent overlapping or ongoing records, while owned end/correction/deletion operations lock the row and enforce revisions. Durable idempotency is scoped by account and operation (including the period ID for mutations), so identical completed requests replay and changed requests conflict. Historical delete replay remains possible because the idempotency result is checked before the owned-row lookup.

| Command / check | Actual outcome |
| --- | --- |
| Targeted AI regression | `python -m pytest -q tests -p no:cacheprovider` from `ai-service`: **34 passed** in **2.29 s**. This avoids the inaccessible unrelated cache directory. |
| AI Ruff | Passed. |
| Compose configuration and isolated smoke | Passed. A unique Compose project on alternate loopback ports built all services; PostgreSQL, backend, AI service, and frontend became healthy; both health endpoints and the frontend title check passed. |

No further period integrity defect was found. The existing backend integration test covers idempotent replay, overlap rejection, completion, correction, stale-revision protection through the contract's `If-Match`/`expected_revision` checks, cross-account denial, and delete replay. Full concurrency stress across separate processes remains an appropriate hosted-CI or future acceptance extension; the database constraints and transaction locks are already process-independent.

## Period tracking integration merge verification — 2026-12-15

Resolved the `feature/platform-period-tracking` integration merge with current `develop` by retaining both the finalized consent policy/advisory-lock regressions and the period route regression. No production route or schema change was made during conflict resolution. The authoritative consent-policy lifecycle remains an outstanding joint platform/privacy decision; it was not independently added to `docs/DECISIONS.md`.

| Command / check | Actual outcome |
| --- | --- |
| Complete merged restricted-role PostgreSQL backend suite | **41 passed, 0 failed, 0 skipped** in **25.46 s**. Includes period creation, idempotent replay, overlap rejection, completion, correction, deletion, cross-account denial, revision enforcement, consent policy/replay/timeout protections, and existing authentication regressions. |
| Backend Ruff and staged `git diff --check` | Passed. |

| Isolated authenticated period smoke | Passed against the disposable Compose backend: registration **201/201**, login **200/200**, period creation **201**, idempotent replay **201**, overlap rejection **409**, completion **200**, correction **200**, cross-account correction **404**, and deletion **204**. The backend health check returned **200**. |

## Period tracking review-fix regression verification — 2026-12-16

Ran only the requested backend regression phase against a new disposable PostgreSQL 16 database on a loopback-only port, using synthetic migration and restricted runtime roles. Existing development databases, volumes, AI-owned code, contracts, and Compose services were not used or changed.

- Added controlled-concurrency regressions for identical period start, end, correction, and deletion requests. Each pair receives the original durable success receipt; changed payloads using the same key return `409`, deletion receipts remain replayable, and competing distinct correction keys yield one success and one stale-revision `409`.
- Added a separate-connection advisory-lock regression. A held operation-key lock returns `503 period_unavailable` after the configured one-second deadline with `Retry-After: 1` and `Cache-Control: no-store`; no period or operation receipt is committed. Releasing the transaction lock permits a successful retry, demonstrating rollback and request-connection recovery.
- Added strict input and temporal regressions. Numeric and boolean dates, numeric timestamp strings, date-time strings, invalid calendar dates, invalid IANA zones, future observations, and boolean/string/floating revisions return `422` without a successful mutation or idempotency receipt. A frozen-clock test confirms that the trusted clock is interpreted in the applicable IANA record timezone around a calendar-day boundary.
- The Windows-host regression used Python `zoneinfo` successfully, and an existing backend Docker image resolved `Asia/Kolkata`, `Pacific/Kiritimati`, and `America/Los_Angeles`; the required IANA timezone data is available in both checked environments.
- Corrected the earlier route fixture dates from future `2030` observations to historical synthetic `2020` observations, so the pre-existing period route regression continues to test its intended behavior under the new future-date protection.

| Command / check | Actual outcome |
| --- | --- |
| Focused PostgreSQL period regressions | **4 passed, 0 failed, 0 skipped** in **8.25 s**. |
| Complete restricted-role PostgreSQL database suite | **29 passed, 0 failed, 0 skipped** in **18.61 s**. |
| Backend Ruff (`app`, `tests`) | Passed. |
| Changed-file Ruff formatting | Passed: `periods.py`, `routes_periods.py`, and `test_database.py` are formatted. |
| `git diff --check` | Passed. |

The prior historical log count of 41 refers to the then-merged integration tree; this checkout's actual current `test_database.py` collection is 29 tests, and none were skipped. The scope of this phase intentionally excludes AI tests and full-stack Compose smoke verification.

## Final period tracking review verification — 2026-12-16

Reconciled the apparent backend-test count discrepancy. The earlier **41** was the complete backend suite at that revision: **25** restricted-role database cases plus **16** host primitive/health cases. The review adds four database regressions, so the current collected backend suite is **45** total: **29** database cases plus the unchanged **16** host cases. No authentication, consent, or prior period test was removed; the database collection grew from 25 to 29, while the host collection remains 16.

| Command / check | Actual outcome |
| --- | --- |
| Host primitive and health tests | **16 passed, 0 failed** in **2.81 s**. |
| Current complete backend collection | **45 tests**: 29 restricted-role database and 16 host. |
| Shared contract tests | **2 passed** in **0.030 s**. |
| Complete merged AI suite | **274 passed** in **8.20 s**. |
| Backend and AI Ruff; changed-file formatting; backend and AI `pip check` | Passed. Ruff reported only inaccessible unrelated cache-directory warnings. |
| Compose configuration and migrations | Passed in a uniquely named isolated Compose project. Alembic applied revisions `20261212_01` through `20261212_04` to its new disposable volume. |
| Authenticated Compose smoke | Passed. Backend/AI/frontend health **200/200/200**; registration **201/201**; login **200/200**; period start/replay **201/201**; overlap **409**; future date **422**; invalid timezone **422**; completion **200**; correction **200**; string revision **422**; cross-account update **404**; deletion/replay **204/204**. |
| `git diff --check` | Passed. |

The period endpoints explicitly allow `503` in the shared OpenAPI `Error503` responses. The normative contract also calls for `Retry-After` on temporary `503` and `no-store` for health-record/auth responses; `period_unavailable`, `Retry-After: 1`, and `Cache-Control: no-store` are therefore contract-compatible and need no shared-contract change. Strict `YYYY-MM-DD` parsing and trusted-clock IANA-zone validation implement the documented requirement that calendar dates use the event timezone and disallow future local observations.

GitHub CLI is not installed on this workstation, so the PR base cannot be verified locally through `gh`. Confirm manually in GitHub that the period-tracking PR targets `develop`, not `main`, before requesting review.

## Sprint 2D cycle-history contract proposal — 2026-12-22

Created `feature/platform-cycle-history-contract` from local `develop` at `0453aca` with a clean starting tree, leaving the completed period-tracking branch unchanged. Person 1 approved the design in principle. Recorded ADR-009 with that status and prepared the shared OpenAPI and fixture changes for both developers' exact-contract review. No endpoint, migration, AI-owned source, or runtime behavior changed.

The proposal reuses authenticated `GET /api/v1/cycles`, adds inclusive `from_date` and `through_date` start-date filters, specifies descending `(start_date, id)` keyset order and account/filter/effective-limit cursor binding, preserves nullable end dates, and requires `no-store` and sanitized cursor errors. Documentation separates users' own history from future consented, delegated AI retrieval and specifies an analytics adapter limited to 12 chronological observations with a separate trusted `as_of`. The consent policy-version lifecycle remains a separate open joint decision.

| Command / check | Actual outcome |
| --- | --- |
| `python -m unittest discover -s contracts -v` | 3 passed, 0 failed, 0 skipped. Includes new cycle-history contract assertions. |
| `python -m ruff check contracts/test_contract.py` | Passed after formatting and simplifying the new fixture loop. |
| `python -m ruff format --check contracts/test_contract.py` | Passed. |
| `python -m json.tool contracts/v1/openapi.json` and `python -m json.tool contracts/v1/mocks.json` | Both JSON files parsed successfully. |
| `git diff --check` | Passed before build-log update; final whitespace check follows. |

These are schema/fixture checks only. Runtime behavior, database queries and security responses require implementation tests after joint contract review.

## Sprint 2D contract cross-review corrections — 2026-12-22

Used a separate worktree on `feature/platform-cycle-history-contract` at `d51c840`, leaving the uncommitted `feature/platform-cycle-history-api` draft untouched. PR #13's exact hosted review text could not be retrieved here: GitHub CLI is unavailable and the private PR page was inaccessible through the web tool. Applied the four corrections supplied by Person 1 in the task request.

The `cycleHistory` OpenAPI operation now declares a required `Cache-Control: no-store` header on 200, 401, 403, 422, 429 and 503. Its error responses retain the shared error descriptions and `Error` schema. The operation also documents `Retry-After` for rate limiting and temporary dependency failures without changing the shared error components. A focused contract test checks the required header on every documented response, compares each error body and description with the shared response, and checks `Retry-After` where applicable. API notes and ADR-009 now prohibit health data and sensitive query values in logs, traces, metrics and other telemetry. Future AI history retrieval is conditioned on separately approved purpose-specific consent, verified delegation and the applicable internal tool grant; no new consent scope or policy was approved.

| Command / check | Actual outcome |
| --- | --- |
| `python -m unittest discover -s contracts -v` | 3 passed, 0 failed, 0 skipped. |
| `python -m json.tool contracts/v1/openapi.json` and `contracts/v1/mocks.json` | Both parsed successfully. |
| `python -m ruff check contracts/test_contract.py` | Passed. |
| `python -m ruff format --check contracts/test_contract.py` | Passed; one file already formatted. |
| `git diff --check` | Passed before this log update; final whitespace check follows. |

No endpoint implementation, AI access, commit, push or merge was performed in this worktree. The exact shared contract still awaits Person 1's re-review.

## Sprint 2D cycle-history API draft — 2026-12-22

On `feature/platform-cycle-history-api` at parent `d51c840`, added a draft synchronous `GET /api/v1/cycles` route using the proposed contract. The route derives the account from the verified session, predicates every period query by that account, applies inclusive `start_date` bounds, and orders by `(start_date DESC, id DESC)` with a `limit + 1` keyset lookup. It returns ongoing records with null end dates. Query, cursor, and authentication failures use sanitized error envelopes and `Cache-Control: no-store`. It does not expose an AI route or database connection to the AI service.

The cursor uses AES-GCM with a random nonce, authenticated account/filter/effective-page-size bindings, and a domain-separated subkey derived from `AUTH_SECRET_KEY`. This hides the record position and dates from the client. Rotation of the root auth key invalidates outstanding cursors; independent cursor-key rotation is not implemented in this draft and needs review before deployment. A Uvicorn access-log filter removes the history query string so filter dates and cursors are not written to that logger. Reverse proxies and other access logs also need query-string redaction before public use. Pages are not snapshots, and a changed observation may reappear after a cursor boundary.

Used a uniquely named disposable PostgreSQL 16 container bound to loopback, with synthetic migration and restricted runtime roles and a database ending in `_test`. The existing development database and volumes were untouched. No migration or shared contract file changed. The proposed contract PR is still awaiting exact-contract review, so the route remains a draft.

| Command / check | Actual outcome |
| --- | --- |
| `python -m pytest -q tests/test_database.py -k cycle_history` with disposable restricted PostgreSQL | 2 passed, 29 deselected, 0 failed. |
| `python -m pytest -q tests` with the same disposable PostgreSQL | 48 passed, 0 failed, 0 skipped, including 31 database and 17 host tests. |
| `python -m pytest -q tests/test_auth_primitives.py -k history_access_log` | 1 passed, 14 deselected. |
| `python -m unittest discover -s contracts -v` | 3 passed, 0 failed. |
| `python -m ruff check app tests` and changed-file `ruff format --check` | Passed; 6 changed Python files formatted. |
| `python -m pip check` | Passed; no broken requirements. |
| `git diff --check` | Passed. |

The database tests cover empty and multiple pages, inclusive boundaries, nullable current record, tampered and mismatched cursors, wrong-account isolation, revoked and expired sessions, sanitized failures, no-store headers and a correction between page requests. Contract review and operational query-log redaction remain predeployment requirements.

## Sprint 2D API integration preparation — 2026-12-22

Fetched `origin/develop` at `7e4621b`; the final PR #13 merge (`e4b53ca`) is an ancestor. The original `feature/platform-cycle-history-api` checkout remains uncommitted and untouched. After verifying all five tracked draft edits and three new backend files existed, created a detached, separate worktree from latest develop and copied only the seven backend draft files. Appended the draft build-log entry after develop's PR #13 log without replacing merged history. No backend or shared-contract file on develop was overwritten; this worktree is an uncommitted review artifact.

Reconciled the route with the final `cycleHistory` contract. Every period query uses the verified session account; inclusive strict start-date filters, descending `(start_date, id)` keyset order, encrypted account/filter/limit-bound cursors, nullable end dates, sanitized validation/auth errors and `no-store` responses remain intact. Added a focused database/pool failure path in the history route: rollback, invalidate the session if rollback fails, return sanitized `503 service_unavailable` with `Retry-After: 1`; the existing request-scoped database dependency closes the session. Added a backend exception handler for database failures during authentication before the route executes, with the same sanitized 503 and no-store header. Synthetic regressions cover query failure, pool timeout, rollback failure and the authentication error envelope. No database details are returned.

Logging review: the route does not log health data; the Uvicorn access-log filter strips `/api/v1/cycles` query strings and has a focused regression. No backend tracing exporter is configured in this tree. This filter does not control reverse-proxy access logs, gateway telemetry, APM, infrastructure traces or other URL collectors. Deployment must redact sensitive query values and health data at each of those layers before exposure; this cannot be verified locally.

Cursor-key decision remains open. The draft derives a distinct AES-GCM subkey from `AUTH_SECRET_KEY` with domain separation, but rotating that root key invalidates every outstanding cursor. It does **not** implement independent cursor-key rotation or a key ring, so it does not fully establish the final contract's key-rotation behavior. Joint options are: (1) approve a dedicated cursor key ring with key IDs and a bounded old-key acceptance period, or (2) explicitly approve cursor invalidation on root-key rotation and amend the contract's rotation language. No option was chosen or implemented here.

| Command / check | Actual outcome |
| --- | --- |
| Focused host database-failure/access-log regressions | 6 passed, 14 deselected, 0 failed. |
| `python -m pytest -q tests -p no:cacheprovider` with disposable restricted-role PostgreSQL | 53 passed, 0 failed, 0 skipped. |
| `python -m unittest discover -s contracts -v` on merged contract | 3 passed, 0 failed. |
| Backend `python -m ruff check app tests` and six-file format check | Passed. |
| `python -m pip check` | Passed; no broken requirements. |
| `git diff --check` | Passed. |

The PostgreSQL 16 container used a unique name, loopback-only host port, synthetic credentials and a disposable `_test` database. Existing development databases and volumes were not touched. No AI access, commit, push or merge was performed. Deployment telemetry and cursor-key rotation remain review gates.

## Sprint 2D cursor-key rotation — 2026-12-22

The approved dedicated cursor key-ring policy is implemented in the isolated integration worktree. `CYCLE_HISTORY_CURSOR_KEYS_JSON` is a private JSON object mapping up to four ASCII key IDs (1–16 letters, digits, `_` or `-`) to independent 32-byte random AES keys encoded as canonical, unpadded base64url. `CYCLE_HISTORY_ACTIVE_KEY_ID` identifies the only issuance key. `CYCLE_HISTORY_CURSOR_TTL_SECONDS` defaults to 3600 and is bounded to 1–86400. Keys are independent of `AUTH_SECRET_KEY`; no key material belongs in source, logs or the build log. A missing or invalid key ring fails closed with a sanitized configuration error when history tries to issue a cursor. Malformed configuration fails Settings validation. The cursor contains an authenticated issuance time and key ID; AES-GCM authenticates the ID, account, normalized filters, page size and keyset position. Unknown, retired, expired and tampered tokens return the same sanitized cursor error. Pre-release version-1 draft cursors are rejected.

Rotation order: (1) securely generate a new 32-byte key, (2) distribute it to every backend replica while retaining the old active ID, (3) switch the active ID on all replicas, (4) keep the previous key readable for at least one full configured cursor lifetime after the *last* old-key issuance, then (5) remove it. Synchronize backend clocks. Early retirement deliberately invalidates outstanding cursors. Configure identical key rings and TTLs on all replicas; do not place the JSON in committed files. `.env.example` lists names only, and Compose forwards private values to the backend.

The route's Uvicorn access-log filter redacts cycle-history query strings, but deployment proxy logs, gateways, APM, traces and metrics are outside local enforcement. Before public deployment, verify at each telemetry layer that health data, dates and cursor query values are absent. This remains unverified here. AI access to records remains disabled.

| Command / check | Actual outcome |
| --- | --- |
| `python -m pytest -q tests/test_cycle_history_cursor.py -p no:cacheprovider` | 3 passed, 0 failed, 0 skipped. |
| `python -m pytest -q tests -p no:cacheprovider` with disposable restricted-role PostgreSQL | 56 passed, 0 failed, 0 skipped. |
| `python -m unittest discover -s contracts -v` | 3 passed, 0 failed. |
| Backend Ruff check and changed-file format check | Passed after formatting. |
| `docker compose config --quiet` with synthetic values | Passed. |
| `git diff --check` | Passed. |

The restricted-role suite was rerun after the final configuration validation changes: **56 passed, 0 failed, 0 skipped**. It used only a uniquely named disposable PostgreSQL 16 container and synthetic credentials; the container was removed after verification. The original uncommitted draft checkout and all development databases remain untouched. No commit, push or merge was performed.

## Sprint 2E shared observation contract draft — 2026-12-22

Created isolated `feature/platform-observation-contract` worktree from fetched `origin/develop` at `fb8fe97`; the active cycle-history API checkout and its tracked and untracked draft files were not changed. Person 1 approved principles for drafting, **not** this exact contract or new consent and retention rules. No backend endpoint, migration, AI source or frontend file changed.

Extended the existing public symptom and bleeding POST draft with owner-scoped list, detail, full correction and deletion operations. The proposed schemas add strict local dates, optional owned period links, server-managed revisions, strict expected revisions, bleeding-window start instants with explicit offsets, positive elapsed durations for counts, and separate null/missing versus explicit zero/false/unknown semantics. All observation responses, including documented errors, declare `Cache-Control: no-store`; applicable 429/503 responses retain `Retry-After`. Synthetic fixtures for public operations, existing internal write drafts, reports and export were reconciled with the revised shared observation schemas. This fixture change does not enable internal AI writes or real-data retrieval.

The draft proposes deferring the existing optional symptom note. It removes that field from draft inputs and synthetic observation fixtures because note retention and privacy-safe durable receipts have no joint decision. `docs/DECISIONS.md` marks ADR-010 as **proposal only**. Open decisions include count meanings, incomplete windows, product compatibility, within-day occurrence order, period-link history, notes, consent policy and AI-processing authorization. The database document describes a future composite owner/period foreign key and period deletion that clears only `period_id`, preserving `account_id` and the observation; no migration was created.

| Check | Actual result |
| --- | --- |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. Includes new operation, security, header, strict-value and fixture checks. |
| `python -m json.tool contracts/v1/openapi.json` and `python -m json.tool contracts/v1/mocks.json` | Both parsed successfully. |
| `Draft202012Validator.check_schema` over OpenAPI components | All **48** component schemas validated. |
| `python -m ruff check contracts/test_contract.py` | Passed. |
| `python -m ruff format --check contracts/test_contract.py` | Passed; file already formatted. |
| `git diff --check` | Passed after the build-log update. |

The OpenAPI and fixtures are draft specifications only. IANA offset/date consistency, cross-midnight/DST behavior, idempotent transaction semantics, database constraints, owner isolation and telemetry redaction require runtime tests after joint contract approval and implementation. No commit, push or merge was made.

## Sprint 2E contract PR preparation after Sprint 4D merge — 2026-12-23

Preserved the active cycle-history worktree and verified exactly seven intended staged contract and documentation files with no unstaged changes. Contract tests, JSON parsing, Ruff, formatting and staged whitespace checks passed before creating local commit `ea627db` (`Draft Sprint 2E observation contracts and design`). Fetched latest `origin/develop` at `f5b6f92`, which includes PR #18 (`a3a8c1c`) and its correction commit `6b19828`, then integrated it locally in merge commit `14d5d49` without conflicts. The incoming merge changed only AI-owned analytics files and `docs/BUILD_LOG_AI.md`; the PR diff against latest develop remains the seven intended contract and platform-documentation files.

Inspected the final three Sprint 4D corrections and aligned the draft text and schema descriptions: empty bleeding reports are invalid; symptom score comparisons are withheld when either compared day has multiple same-kind scored entries; and `product_type: "other"` remains a reportable canonical category but is excluded from compatible-product count comparisons while its meaning is unresolved. The synthetic absolute-minute window coordinate remains separate from the proposed public offset-bearing timestamp. Focused merged analytics tests exercised the final behavior; no AI source was edited.

| Check | Actual result |
| --- | --- |
| `python -m pytest -q tests/test_symptom_analytics.py -p no:cacheprovider` in `ai-service` | **35 passed, 0 failed, 0 skipped**. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `python -m json.tool` on OpenAPI and mocks | Both JSON files parsed successfully. |
| `python -m ruff check contracts/test_contract.py` | Passed. |
| `python -m ruff format --check contracts/test_contract.py` | Initial check identified one formatting change in the new assertion; formatted it and reran the check successfully. |
| AI Ruff check and format from `ai-service/` on the two inspected analytics files | Passed; both files already formatted. An initial cross-root Ruff invocation applied the wrong import-order configuration and reported two import-order errors; running from the AI service root with its own configuration passed without editing AI files. |
| `git diff --check` and staged whitespace check | Passed after integration changes. |

ADR-010 and the product, retention, historical-link and purpose-specific AI consent decisions remain **unapproved**. This contract-only branch adds no backend endpoint, migration, real-data AI retrieval or direct AI database access. No push or PR merge was performed.

## Sprint 2F persistence authorization check — 2026-12-23

Fetched `origin/develop` and created the isolated `feature/platform-observation-persistence` worktree at `4c4e764` (the merged Sprint 2E contract PR #20). The active cycle-history checkout and its uncommitted files were left untouched. Inspected the merged OpenAPI contract, ADR-010, database design, existing models, migrations and restricted runtime grants.

No Sprint 2E persistence semantics have been formally approved. ADR-010 still says **proposal only; joint contract review required** and explicitly does not approve implementation. `DATABASE_DESIGN.md` labels its observation migration **not approved**. The contract notes still defer count definitions, incomplete reporting windows, same-day occurrence ordering, historical period-link retention, notes and receipt privacy, and purpose-specific AI consent. In particular, implementing the required count-window constraints and period-deletion unlink behavior now would make product and retention choices that the decision record reserves for both developers. Stopped before adding models, a migration or tests for an unapproved schema. No source, shared contract, AI or frontend files were changed.

| Check | Actual result |
| --- | --- |
| `git fetch origin develop --prune` | Passed; `origin/develop` is `4c4e764`. |
| `python -m unittest discover -s contracts -v` | 4 passed, 0 failed, 0 skipped. |
| `python -m ruff check app tests` from `backend/` | Passed. |
| `python -m ruff check contracts/test_contract.py` and `python -m ruff format --check contracts/test_contract.py` | Passed. |
| `python -m ruff format --check app tests` from `backend/` | Failed on 6 pre-existing files; 12 were already formatted. No backend file was edited. |
| `git diff --check` before this log entry | Passed. |
| Restricted-role PostgreSQL tests and migration upgrade/downgrade | Not run: no approved observation schema or migration exists to verify. Existing development data was not touched. |

Before implementation, both developers need to record the approved Sprint 2E storage semantics and amend ADR-010's proposal status. This includes the exact count and incomplete-window rules, period-deletion link retention, note and idempotent-receipt policy, and the boundary between canonical records and future AI processing. Product approval does not itself authorize AI access or a new consent purpose.

## Sprint 2E joint-ratification preparation — 2026-12-23

Rechecked `origin/develop` at `4c4e764` and read ADR-010, the database and API notes, merged OpenAPI schemas, synthetic fixtures, and contract tests. No exact joint approval of Sprint 2E count, incomplete-window, historical-link, notes, receipt-retention or AI-consent semantics is recorded. Prepared [the ratification review packet](OBSERVATION_RATIFICATION_PROPOSAL.md) with precise **candidate** rules, consequences and remaining decisions. ADR-010 remains proposal-only; the API and database notes link to the packet. No proposed rule was promoted into the normative OpenAPI contract or fixtures, and no endpoint, model, migration or AI access was added.

| Check | Actual result |
| --- | --- |
| `git fetch origin develop --prune` | Passed; latest `origin/develop` remained `4c4e764`. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `python -m pytest -q tests/test_symptom_analytics.py -p no:cacheprovider` in `ai-service/` | **35 passed, 0 failed, 0 skipped**; compatibility check only, with no AI source changes. |
| `python -m ruff check contracts/test_contract.py` and `python -m ruff format --check contracts/test_contract.py` | Passed; contract test file already formatted. |
| `python -m ruff check app tests` and two-file analytics format check in `ai-service/` | Passed; both checked analytics files already formatted. |
| `python -m json.tool` on OpenAPI and mocks | Both parsed successfully. |
| `git diff --check` | Passed before this log update; final check follows. |

The ratification packet is ready for both developers' review. It is not approval to build observation storage. The existing uncommitted cycle-history checkout and development databases were not touched. No commit, push or merge was made.

## Sprint 3A frontend dashboard foundation — 2026-12-23

Fetched `origin/develop` at `4c4e764` and created isolated `feature/platform-dashboard`; the active cycle-history API checkout and observation worktrees were not changed. The existing frontend was a single landing page with no auth, dashboard, API client or tests. Inspected the merged register/login/session, period write and cycle-history routes and their OpenAPI operations before building the UI.

Added a responsive Sakhi identity, landing and account pages, a session-gated dashboard, period start/completion/correction/deletion forms, and cursor-paginated history with nullable end dates, filters, loading and empty states. The browser calls same-origin `/api/v1` through a Next external rewrite. Compose gives the frontend the internal `http://backend:8000` target; local `npm` development defaults to loopback port 8000. Fetch includes same-origin credentials and `no-store`; the session cookie is never read by JavaScript. The session-derived CSRF value stays in component memory, is refetched from the current-session endpoint after reload, and is attached to authenticated writes. Each pending mutation keeps its idempotency key in memory for a retry with identical input. No token or health record is saved in localStorage. Protected dashboard content is rendered only after a successful session check; a 401 redirects to login, while service failures show a retry state. Registration creates an account but does not sign the user in or grant consent.

The Compose frontend environment is a shared infrastructure integration change requiring Person 1's review. The backend's `AUTH_ALLOWED_ORIGINS` must contain the browser-visible frontend origin; production must use its existing HTTPS origin and Secure cookie configuration. The rewrite must be deployed on a trusted same-origin host. Reverse-proxy and Next access telemetry still require verification that cycle-history dates and cursors are not logged. No backend, AI service, shared contract, symptom endpoint, prediction or chat change was made.

| Check | Actual result |
| --- | --- |
| `npm ci --offline=false --no-audit --no-fund` | Installed 361 locked packages. Initial cache-only attempt failed because a package tarball was absent; network-enabled retry passed. |
| `npm test` | **9 passed, 0 failed, 0 skipped**. Covers same-origin cookies, CSRF, idempotency and conditional headers, nullable corrections, history queries, rewrite configuration and sanitized errors. Tests run directly with Node's test API because the default runner's child process spawn returned EPERM in the restricted shell. |
| `npm run typecheck` | Passed. |
| `npm run lint` | Passed after moving timezone initialization out of an effect. |
| `npm run build` | Passed with Next.js 16.5.1 after correcting CSS syntax and moving login query parsing into a server page. The first restricted build could not spawn its TypeScript worker (EPERM); the final build ran with process permission and generated `/`, `/dashboard`, `/login`, and `/register`. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `docker compose config --quiet` with synthetic environment values | Passed. |
| Isolated production Next rewrite smoke with a temporary synthetic Node HTTP backend | Login proxy **200**, session proxy **200**; `Origin` forwarded, `HttpOnly` cookie set and sent on the next request, and both responses retained `Cache-Control: no-store`. The first PowerShell `Invoke-WebRequest` probe failed with a local `NullReferenceException`; a bounded Node fetch probe passed. Both temporary servers and probe files were removed. |
| `git diff --check` | Passed before this log entry; final whitespace check follows. |

The API-client tests and proxy smoke use synthetic responses. A real-browser cookie and Origin flow and deployment proxy telemetry have not been verified in this sprint. No commit, push or merge was made.

## Sprint 3A final acceptance review — 2026-12-23

Used `feature/platform-dashboard` at base `4c4e764` without changing the cycle-history or observation worktrees. Docker Desktop's Linux engine was unavailable: `docker info` could not connect or complete, and the installed Docker service could not be started from this session. Instead, initialized a **new PostgreSQL 17 cluster** under a uniquely named temporary directory on loopback port 15433, with synthetic admin, migration and restricted runtime roles and a database ending in `_test`. This was separate from the existing PostgreSQL service on port 5432. Applied Alembic through `20261212_04`, started the unmodified backend with the restricted runtime URL on port 18230, and built/started the production Next frontend on port 13230 with a same-origin rewrite to that backend. Both health/landing HTTP requests returned 200. Stopped both services and the temporary cluster, then verified the temporary directory was within the intended temp root before removing it. No existing development database, volume or other worktree was altered.

Added `playwright-core` and `axe-core` as development-only dependencies and a real-Chrome acceptance regression. It uses unique synthetic accounts and bounded waits. The browser verified registration, login, HttpOnly SameSite=Lax cookie forwarding, unprotected dashboard redirect, current-session protection, missing/wrong CSRF and invalid Origin denial, period creation/completion/correction/deletion, cross-account 404, stale revision 409, an identical idempotent 201 replay with the same record ID, nullable ongoing end dates, nine-record cursor pagination, loading/empty/validation states, logout and cookie clearing, and expiry after updating only the disposable database. Browser storage and CacheStorage remained empty after records were loaded. Every observed `/api/v1` response had `Cache-Control: no-store`; the browser console and local backend/Next stdout showed no synthetic observation values. The disposable PostgreSQL log contained no synthetic emails, observation dates or cursors.

The first automated WCAG A/AA scan found **four** mobile text contrast failures in the add-panel description, page count, history note and footer. Darkened only those foreground colors and reran scans of the landing page, registration, login and mobile dashboard with **zero reported violations**. The screenshot review at 390 px showed no horizontal overflow. Source review found that an already open dashboard kept record data visible until reload after the advertised session expiry. Added an expiry timer that clears session and record state and redirects to login; the real-browser regression now verifies this behavior. A server-side revocation before the advertised expiry is still enforced on the next API call or reload; the open tab is not continuously polled.

| Check | Actual result |
| --- | --- |
| `npm run test:e2e` with installed Chrome and disposable backend/database | **15 browser steps passed, 0 failed**, including WCAG scans, mobile layout, storage/cache/privacy assertions and expiry. |
| `npm test` | **9 passed, 0 failed, 0 skipped**. |
| `npm run typecheck` and `npm run lint` | Both passed after fixes. |
| `npm run build` with the disposable backend rewrite target | Passed; production Next build compiled and generated all four app routes. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `docker compose config --quiet` with synthetic values | Passed. Full Compose startup was **not run** because the Docker engine was unavailable. |
| Alembic `upgrade head` and revision query | Passed; revision `20261212_04` in the disposable database. |
| `git diff --check` and trailing-whitespace check of new frontend files | Both passed after this log update. |

Remaining limits: no full Docker Compose runtime test, HTTPS production-cookie browser test, external proxy/APM telemetry review, or comprehensive assistive-technology audit was run. Production requires the browser-visible origin in backend `AUTH_ALLOWED_ORIGINS` and verification that proxies do not log sensitive cycle-history query values. The Compose frontend environment change still needs shared infrastructure review. No backend, AI-service or shared-contract source changed; no commit, push or merge was made.

## Sprint 3B calendar and descriptive history — 2026-12-23

Fetched `origin/develop` (`4c4e764`) and confirmed the clean, committed Sprint 3A head `4595cee`. Created isolated `feature/platform-calendar-analytics` from that exact dependent head. The active cycle-history API checkout, Sprint 3A branch and other worktrees were left unchanged. No backend, AI-service, shared contract or migration files were edited.

Added a responsive monthly calendar with month and year controls, recorded completed-period spans, and an ongoing-start marker. Local `YYYY-MM-DD` arithmetic uses UTC calendar components solely to avoid machine-timezone shifts; it does not convert health dates into timestamps. Ongoing records mark only their observed start because an unrecorded end does not establish every intervening day. The dashboard also shows completed-period durations (inclusive start/end dates) and intervals between consecutive **loaded recorded starts**, with explicit denominators, ranges and simple charts. These are descriptive measurements: missing records are unknown and no predictions or clinical classifications are shown.

The new panel calls only authenticated `GET /api/v1/cycles`, with the existing inclusive `from_date` and `through_date` filters. It reads at most three pages of 100, deduplicates repeated IDs, and flags both repeated records and a remaining cursor. It states that pages are not a frozen snapshot, so even a final page cannot prove no omission. The original eight-record history list and period-write flow remain available. The analytics panel unmounts and clears in-memory records when the parent session expires or is rejected; it stores no health data in browser storage. The calendar-specific browser test uses synthetic mocked API responses; the existing browser suite uses a restricted-role backend and isolated PostgreSQL.

| Check | Actual result |
| --- | --- |
| `npm test` | **18 passed, 0 failed, 0 skipped**: nine existing API tests and nine calendar/statistics/pagination regressions. |
| `npm run test:calendar-e2e` | **7 browser steps passed, 0 failed**: bounded pagination, calendar navigation, filtered requests, mobile axe scan, browser storage, partial-history warning and session expiry. |
| `npm run test:e2e` | **14 browser steps passed, 0 failed** against a production Next build and unchanged backend using a fresh PostgreSQL 17 cluster, restricted runtime role and synthetic accounts. The optional direct database-expiry step was not selected; advertised session expiry and logout were verified. |
| `npm run typecheck`, `npm run lint`, `npm run build` | Passed. The final production build generated the four application routes. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| Alembic `upgrade head` on disposable `sakhi_calendar_test` | Passed through revision `20261212_04`. |
| `git diff --check` | Passed after this log update. |

The first calendar browser scan exposed invalid ARIA grid roles; replacing them with a labeled date group produced zero automated WCAG A/AA violations at 390 px and no horizontal overflow. A test locator also needed exact matching after accessible labels were improved. The browser test first ran with a synthetic mocked history service, then the Sprint 3A authenticated suite ran against the isolated real backend and database. Docker Desktop's Linux engine remained unavailable, so no full Compose runtime startup was claimed. Existing production HTTPS cookie behavior, external proxy/APM telemetry and comprehensive assistive-technology behavior were not tested. The two disposable cluster directories and both local application servers were stopped and removed after testing; development databases and volumes were untouched. No commit, push or merge was made.

## Sprint 3B final acceptance review — 2026-12-23

Fetched the latest `origin/develop` at `1582062`; the committed Sprint 3A head remains `4595cee` and is **not** an ancestor of develop. Sprint 3B therefore remains dependent on Sprint 3A and must not be submitted independently to develop. The Sprint 3A session-expiry timer was present and preserved. Source inspection confirmed that its Docker build context excluded the imported `frontend/lib/` directory, so a frontend image build would omit the API client. Added only `!lib/` and `!lib/**` to the frontend Docker whitelist and a focused test; the same correction needs review/backport in Sprint 3A before that PR merges.

Reviewed leap and cross-month dates, inclusive completed durations, chronological start ordering, explicit interval/duration denominators, nullable ongoing records and local-date handling across IANA zones. Ongoing records still mark only their start; unmarked days remain unknown. Bounded history continues to flag remaining pages, duplicate IDs and the lack of a frozen snapshot. A confirmed request-lifecycle gap allowed a paginated calendar fetch to continue after logout and potentially send the old cursor with a changed account session. Added `AbortSignal` forwarding through the frontend API client, cancellation checks before and after each loaded page, and component cleanup. The parent dashboard now cancels in-flight history requests, rejects late responses using a session epoch and clears date/editor/idempotency state on logout, expiry or unauthorized responses. No backend, AI-service, shared contract, prediction or clinical logic changed.

| Check | Actual result |
| --- | --- |
| `npm test` | **21 passed, 0 failed, 0 skipped**: 11 API/client tests and 10 calendar/statistics/pagination tests. |
| `npm run test:calendar-e2e` with installed Chrome | **9 browser steps passed, 0 failed**. Includes leap/cross-month display, month/year navigation, filters, 300-record cap, duplicate-page warning, expiry, and delayed old-account page cancellation after logout/account change. Mobile axe A/AA scan reported zero violations and no horizontal overflow. |
| `npm run test:e2e` against production Next, unchanged backend and disposable restricted-role PostgreSQL | **15 browser steps passed, 0 failed**, including registration, login, period mutations, account isolation, CSRF/Origin, idempotency, cookie clearing and a forced database-session expiry in the `_test` database. |
| `npm run typecheck`, `npm run lint`, `npm run build` | All passed on the final frontend source. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| Alembic `upgrade head` in disposable PostgreSQL 17 | Passed through `20261212_04`. |
| `docker compose config --quiet` with synthetic values | Passed. `docker info` could not connect to the Docker Desktop Linux engine, so full Compose startup/image build was unavailable. |
| `git diff --check` and new-file trailing-whitespace check | Passed after this log update. |

The PostgreSQL cluster was bound to loopback port 15433 and used a new `sakhi_dashboard_test` database; the existing development service and volumes were untouched. The temporary backend, frontend and cluster were stopped, and the verified temporary cluster directory was removed. The PostgreSQL log contained no synthetic account email or period date values. Browser storage and CacheStorage remained empty; all observed API responses were `no-store`. Production HTTPS cookies, external proxy/APM telemetry, comprehensive assistive-technology testing and Docker image startup remain unverified. No commit, push or merge was made.
## PR #24 review corrections — 2026-12-23

Returned to the clean `feature/platform-dashboard` worktree at reviewed head `4595cee`; the Sprint 3B calendar worktree and original cycle-history checkout were not changed. Person 1's high finding was confirmed: the frontend Docker whitelist omitted `lib/`, even though `/login` and `/dashboard` import `lib/api.ts`. Added only `!lib/` and `!lib/**`; `frontend/lib/` currently contains just `api.ts`, while the leading `*` still excludes secrets and unrelated files. A focused test checks the whitelist. The final local production build succeeded and direct requests to `/login` and `/dashboard` each returned HTTP 200. A Docker image build and container route check remain necessary because the Docker Desktop Linux engine was unavailable.

The exact mocked 2.5-second `expires_at` scenario redirected and cleared records **even before** this correction, so the reviewer's visible-page failure could not be reproduced in that local run. An expanded controlled browser test did reproduce a related security defect: a pending second history page after expiry had **two history starts, zero cancellation signals and zero aborts**. Implemented explicit cancellation of initial/session and history requests, a generation guard against late responses, denial before history loading for an already-expired session, wall-clock expiry checks on timer, focus, page show and visibility return, and clearing of record, editor, date-filter, notice and idempotency state before redirect. Late mutation responses cannot trigger a history reload or restore sensitive UI state. The reviewer-style reload with a 2.5-second response now clears records and reaches `/login` within six seconds. This is an independently verified lifecycle correction; the precise cause of Person 1's original visual failure remains unconfirmed.

Person 1's low backend privacy note was confirmed by inspection: `HistoryAccessLogRedaction` removes cycle-history query strings, but Uvicorn mutation access paths can contain period UUIDs. This predates Sprint 3A and needs a separate backend privacy change; no backend file was edited here.

| Check | Actual result |
| --- | --- |
| `npm test` | **11 passed, 0 failed, 0 skipped**; includes Docker context and AbortSignal forwarding tests. |
| `npm run test:expiry-e2e` with installed Chrome | **5 focused browser cases passed, 0 failed**: 2.5-second expiry, reviewer reload, already-expired denial, pending-history cancellation and late-mutation response. |
| `npm run test:e2e` with production Next, restricted-role backend and fresh disposable PostgreSQL 17 | **15 browser steps passed, 0 failed**, including real registration/login, period writes, logout, CSRF/Origin, accessibility and forced database-session expiry. |
| `npm run typecheck`, `npm run lint`, `npm run build` | Passed on final source. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| Alembic `upgrade head` on disposable `sakhi_dashboard_test` | Passed through `20261212_04`. |
| `docker compose config --quiet` with synthetic values | Passed. `docker info` could not find the Docker Desktop Linux engine, so full Compose startup and image route checks were unavailable. |
| `git diff --check` and new-test whitespace check | Passed after this log update. |

The isolated PostgreSQL cluster used loopback port 15433, synthetic roles and a new `_test` database. Its log contained no synthetic account email or period date; the browser suite confirmed no sensitive values in storage or console and `no-store` on observed API responses. Both local servers and the cluster were stopped and its verified temporary directory removed. Existing development data and volumes were untouched. Person 1 should rerun the Docker image `/login` and `/dashboard` checks plus the original near-future browser repro before re-review. No commit, push or merge was made.

## Sprint 3B integration after Sprint 3A merge — 2026-12-23

Fetched `origin/develop` at `ba1288b` and verified it contains PR #24's merge and reviewed dashboard fix `42b1a8e`. Before integration, explicitly staged the twelve existing Sprint 3B files, checked their whitespace, and made local checkpoint `1656695`. The merge conflicted in this log, `dashboard.tsx`, `package.json`, and `api.test.mjs`. Resolved the dashboard from the reviewed Sprint 3A version, then added only Sprint 3B's calendar panel, navigation and refresh trigger. Kept the merged wall-clock expiry checks, request cancellation, generation guards, state clearing and pending-mutation protections. Preserved both browser test scripts; the Docker `lib/` whitelist and broader API cancellation test now come from develop once, without a duplicate feature diff. All four conflict files were resolved without removing historical log entries.

| Check | Actual result |
| --- | --- |
| `npm test` | **21 passed, 0 failed, 0 skipped**: 11 API/client and 10 calendar/statistics/pagination tests. |
| `npm run test:calendar-e2e` against production Next | **9 browser steps passed, 0 failed**. Includes navigation, bounded pages, partial-history and duplicate warnings, expiry, account-switch cancellation, mobile accessibility and empty browser storage. |
| `npm run test:expiry-e2e` | Initial integrated run failed one assertion because Sprint 3B performs a second legitimate initial history request for the calendar. Updated the assertion to await both initial views and compare the request count after expiry. Final rerun: **5 passed, 0 failed**; late mutation response did not reload history. |
| `npm run test:e2e` against production Next, restricted-role backend and isolated native PostgreSQL | **14 browser steps passed, 0 failed**. The optional direct database-session expiry step was not selected because `E2E_DB_ADMIN_PASSWORD` was not configured for that run; the five focused expiry regressions above passed. |
| `npm run typecheck`, `npm run lint`, `npm run build` | All passed. The production build compiled and generated `/`, `/login`, `/dashboard` and `/register`. The first build attempt was blocked by the sandbox's child-process policy; the allowed rerun passed. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `docker compose config --quiet` with synthetic values | Passed. Docker Desktop Linux engine was available for runtime verification. |
| Isolated Compose migration and full-stack startup | Fresh `sakhicalendarpr3b` volume migrated to `20261212_04`; PostgreSQL, backend, AI service and frontend all became healthy. Backend and AI `/health`, frontend `/`, `/login` and `/dashboard` each returned **HTTP 200**. Through the frontend proxy, synthetic registration **201**, login **200**, period creation **201** and history **200** (`no-store`, one item) passed. Only this project's containers, network, volume and temporary synthetic env file were removed afterward. |
| `git diff --cached --check`, `git diff --check`, and unresolved-conflict check | Passed; no whitespace errors or unresolved paths after staging the merge resolutions and log. |

The final feature diff against `origin/develop` is limited to the Sprint 3B calendar/statistics component, its date and pagination helpers, dashboard integration, styles, browser and unit regressions, and this log. It does not reintroduce Sprint 3A's Docker context or session fixes as feature changes. No backend, AI-service or shared-contract source was edited for Sprint 3B. The independent native preview database was separate from the Compose project. Hosted CI, production HTTPS cookies, external proxy/APM telemetry and comprehensive assistive-technology testing remain for PR review.

Before push, `origin/develop` advanced to `8dbbbf0` with PR #26's AI medical-knowledge governance changes. Merged it cleanly as `d23903d`; the feature-only diff still contains the same ten platform files and no AI-owned source. Rebuilt the isolated Compose stack from this final tree, reapplied Alembic in a fresh project volume, and confirmed revision `20261212_04`. PostgreSQL, backend, AI service and frontend were healthy; backend and AI health plus frontend `/`, `/login` and `/dashboard` returned HTTP 200.

An initial Compose browser run through `127.0.0.1` could not hydrate the dashboard because Next development HMR blocked that origin. The second run through `localhost` reached 10 browser steps, then the near-future expiry case timed out: Next development mode fetched the session more than once, while the test shortened only the first response. Changed only the browser regression to assign the same fixed 2.5-second expiry to every intercepted session response. With `localhost` included in the isolated backend Origin configuration, `npm run test:e2e` passed **14 browser steps, 0 failed** against the final Compose stack. This includes registration, login, period mutations, pagination, expiry, logout, account isolation, accessibility and API no-store assertions. The production-build browser run and the focused five-case expiry suite had already passed. No production source change was needed for the development-server test setup. Removed only the isolated Compose project's containers, network, volume and synthetic env file after verification.

## Platform MVP completion workspace audit - 2026-12-23

Created isolated `feature/platform-mvp-completion` at `origin/develop` `8dbbbf0`; the original cycle-history checkout and all existing worktrees remained unchanged. The first fetch found that PR #28 merged Sprint 3B at `7f638bb` into `main` while `develop` remained at `8dbbbf0`. A later fetch confirmed corrective PR #29 merged the same calendar head into `develop` at `205fece`. This branch integrated `origin/develop`, preserving the incoming Sprint 3B implementation and its full build-log history. ADR-010 remains proposal only, so symptom/bleeding persistence and APIs are blocked pending explicit joint approval of product, retention, link and consent semantics. AI MVP PR #27 remains separate and unmerged. `PLATFORM_COMPLETION_PROGRESS.md` records milestones and exact resume steps. No database, notification transport, real-data AI route or deployment was enabled in this audit.

## Sprint 3C and 3D synthetic frontend previews - 2026-12-23

Added authenticated reminder and chat demonstration pages to the merged dashboard navigation. Both reuse the verified session, redirect on expiry or account switch, and keep preview state only in React memory. Reminder opt-in defaults off; preview types, IANA zone, quiet hours, read/unread and cancellation are local UI state with no scheduler or transport. Chat replies are fixed English, Hindi or Hinglish abstentions with no fabricated citations. No browser request reaches the AI service. AI-processing consent and real notification delivery remain disabled pending joint approval.

| Check | Actual result |
| --- | --- |
| `npm test` | 26 passed: 11 API/client, 10 calendar and 5 preview unit tests; 0 failed, 0 skipped. |
| `npm run typecheck`, `npm run lint` | Passed; final lint had 0 errors and 0 warnings. |
| `npm run build` | Passed after the sandbox blocked Next's child TypeScript worker (`spawn EPERM`); the allowed rerun generated `/chat` and `/notifications` alongside existing routes. |
| `npm run test:demo-e2e` against production Next | 6 browser steps passed, 0 failed: unauthenticated redirect, opt-in/cancellation, multilingual abstention/clear, mobile accessibility/storage, expiry and account switch. The sandbox first blocked Chrome launch; the allowed rerun passed. |
| `npm run test:e2e` against isolated Compose | 15 browser steps passed, 0 failed, including synthetic registration/login, real-session navigation through both preview pages, period flows, CSRF/Origin, expiry, logout and account isolation. |
| `npm run test:calendar-e2e` against isolated Compose | 9 passed, 0 failed after two test assertions were adjusted to allow Next development-mode duplicate initial requests while still bounding pages and requiring old-account cursor cancellation. |
| `npm run test:expiry-e2e` against production Next | 5 passed, 0 failed. The initial fixed 2.5-second expiry could redirect before history rendered on this machine; the test now accepts that safe early redirect and separately verifies visible history is cleared after a bounded 5-second reload expiry. |

The browser previews used synthetic responses only and automated WCAG A/AA checks at mobile width found no violations. Real notification delivery, actual AI chat, persistent preview preferences, external telemetry review and production HTTPS-cookie verification remain outside this milestone. The calendar and expiry browser assertions were test-only changes; their production components were preserved.

## ADR-011 shared contract ratification - 2026-12-24

Recorded Developer 1 and Developer 2's explicitly approved final resolutions, as supplied for this ratification. Ratified the contract-only purpose registry and separate consent scopes; 30-day absolute persistent conversation lifetime; conversation-retention consent; backend ownership and atomic turn/receipt persistence; shared PostgreSQL replay reservation under restricted credentials; authorization/dependency checks and withdrawal serialization; replay, deletion and tombstone semantics; 24-hour live-derivative purge target; proposed 35-day synthetic-MVP backup expiry; governed citations; private authenticated service communication; and backend-owned mock-only reminder scheduling. ADR-010 is unchanged. The active AI chat contract remains compatible and the new OpenAPI interfaces remain runtime-inactive. Synthetic integration is authorized only; real health-data processing, clinical use and public deployment are not authorized.

The existing 32,768-byte body cap is retained. No exact model-token budget appears in the approved packet available in this checkout, so it remains an explicit open decision and is not guessed. Updated OpenAPI, fixtures, contract regressions, ADR-011 and memory design. No runtime implementation, database migration, commit, push, merge or deployment was performed.

| Check | Actual result |
| --- | --- |
| `python -m unittest discover -s contracts -v` | **5 passed, 0 failed**. Includes active-contract compatibility, all seven consent scopes, unique vector scopes, delegated lease bindings, bounded context, new lifecycle/replay fixtures, ADR-010 rules and sanitized outcomes. |
| JSON parse and `Draft202012Validator.check_schema` over `contracts/v1/openapi.json` | **Passed**; all 82 component schemas valid. `contracts/v1/mocks.json` parsed; operation fixtures validate in the focused suite. |
| `git diff --check` | Passed; no whitespace errors. |
| `ruff check contracts` / `ruff format --check contracts/test_contract.py` | Not run: Ruff is not installed in the available environment (`ruff: command not found`; `python -m ruff`: no module named `ruff`). |

## ADR-011 synthetic-MVP token budget resolution - 2026-12-24

Developer 1 and Developer 2's explicitly approved final resolution now sets **3,072 input**, **1,024 generated output**, and **4,096 combined** token ceilings, retaining the separate **32,768-byte** HTTP body cap. The effective budget is lowered for configured model input/output/context limits. Accounting includes rendered system instructions, current user input, memory, observations, retrieved evidence and provider-specific prompt overhead; it requires reliable model/revision-specific token accounting or a documented conservative bound. Mandatory safety instructions and current user input are preserved, optional context is reduced first, and an unfit mandatory prompt returns sanitized `context_budget_exceeded` without provider inference. ADR-011 no longer has an open token-budget item. Runtime remains unchanged.

| Check | Actual result |
| --- | --- |
| `python -m unittest discover -s contracts -v` | **5 passed, 0 failed** after the token-budget fixture and error regression updates. |
| OpenAPI component schema validation with `Draft202012Validator.check_schema` | **83 schemas valid**; OpenAPI and mocks JSON parsed. |
| `git diff --check` | Passed; no whitespace errors. |

## Sprint 4A platform privacy boundary - 2026-12-24

Extended the existing Uvicorn access-log filter to replace period-record path identifiers with `{record}` and strip query strings from period collection and record URLs. The prior filter handled only cycle-history query strings. Five focused access-log cases passed after the final change; backend Ruff lint and changed-file formatting passed. The final complete restricted-role PostgreSQL backend suite passed **60 tests, 0 failed, 0 skipped**. The isolated Docker stack rejected an unsigned AI internal chat request with HTTP **401**, and the backend has no public `/api/v1/chat` route (HTTP **404**). No live AI path, signing key, consent scope or shared contract was added. Reverse-proxy, Next and APM telemetry remain deployment verification requirements.

## Sprint 4B and 4C isolated integration and operations - 2026-12-24

Used a new `sakhi_mvp_completion` Compose project, synthetic random credentials, `sakhi_mvp_test` database and loopback-only PostgreSQL port 15436. The database tests used distinct migration and restricted runtime roles and validated the disposable `_test` name. Alembic applied revisions through `20261212_04`. PostgreSQL, backend, frontend and AI containers all became healthy. Backend and AI `/health`, frontend `/`, `/login`, `/dashboard`, `/chat` and `/notifications` returned HTTP **200**; unauthenticated session returned **401**, and unsigned internal AI chat returned **401**. The frontend production build generated all routes. The frontend browser suites and contract results are recorded in the Sprint 3C/3D section above. `python -m unittest discover -s contracts -v` passed **4/4**; `python -m pip check` passed; Compose configuration passed. An initial unrestricted `pytest` collection encountered a sandbox-created unreadable cache directory; selecting the actual `tests/` directory resolved collection. A first test invocation with cursor-key environment variables incorrectly affected a configuration unit test (58 passed, 1 failed); removing those unrelated variables yielded 59 passed. After the last log-redaction case, Docker Desktop stopped the isolated database between sessions, causing a setup-only run with 29 host tests passing and 31 database errors. Restarted only that disposable PostgreSQL container and reran the complete suite: **60 passed, 0 failed, 0 skipped**. Removed only the `sakhi_mvp_completion` containers, network, volume and synthetic environment/override files after verification. These setup failures were not production defects.

Added `LOCAL_DEMO.md` and `docs/PLATFORM_OPERATIONS.md` with PowerShell startup, migration order, synthetic demo steps, safe shutdown, secret/cursor-key handling, backup/restore and rollout gates. Current health endpoints are liveness only and the Compose frontend runs a development server. Production readiness, distributed rate limits, HTTPS proxy cookies, external telemetry redaction, backup restoration, clinical review and real AI authorization remain unverified or unapproved. No deployment was performed.

## Platform MVP post-PR #27 integration verification - 2026-12-24

After the user integrated `origin/develop` `f8a204b` (including PR #27), verified local branch `feature/platform-mvp-completion` at `774c37d`. `git diff origin/develop...HEAD` contains 19 intended platform and documentation files; no AI-owned or shared-contract file is in the feature diff. No implementation edits were needed.

| Check | Actual result |
| --- | --- |
| `python -m pytest -q tests -p no:cacheprovider --tb=short` with isolated PostgreSQL, migration role and restricted runtime role | **60 passed, 0 failed, 0 skipped**. |
| `npm test` | **26 passed, 0 failed, 0 skipped**. |
| `python -m unittest discover -s contracts -v` | **4 passed, 0 failed, 0 skipped**. |
| `npm run typecheck`, `npm run lint`, `npm run build` | Passed. Production build generated `/chat`, `/notifications`, `/dashboard`, `/login`, `/register` and `/`. |
| Backend Ruff lint and changed-file formatting, `python -m pip check`, Compose configuration, Git whitespace | Passed. |
| Alembic and isolated `sakhi_mvp_final` Compose startup | Migrated to `20261212_04`. PostgreSQL, backend, frontend and merged AI service all healthy. Backend/AI `/health` and AI `/readyz` returned **200**; readiness reported `mode: mock`. Frontend `/`, `/dashboard`, `/chat`, `/notifications` returned **200**. Unsigned internal AI chat returned **401**. Backend has no readiness endpoint; its `/health` is liveness only. |
| Authenticated browser suites | Dashboard **15**, calendar **9**, synthetic chat/reminder **6**, and production-build session-expiry **5** steps passed, 0 failed. Includes real registration/login, period mutations, account isolation, consent-independent previews and state clearing. |
| Live backend access-log probe | Synthetic `PUT /api/v1/periods/<UUID>/end?note=synthetic` returned **401**; log displayed `/api/v1/periods/{record}/end` without the UUID or query. |

The isolated project's containers, network, synthetic volume and temporary environment files were removed after verification. Other worktrees and development volumes were untouched. PR #27 is merged, but canonical observations and real-user AI processing still require the joint decisions listed in `PLATFORM_COMPLETION_PROGRESS.md`. No commit, push, merge or deployment was made during this verification.

## PR #23 shared-contract ratification check - 2026-12-24

Fetched `origin/develop` at `d7c48c5`; PR #27 head `fadff260` and PR #30 head `5422743` are ancestors. In the existing `feature/platform-observation-persistence` worktree, integrated develop with `git merge --no-commit --no-ff origin/develop`. The sole conflict was this build log: retained the PR #23 observation entries and the incoming platform MVP entries in chronological order. No merge commit was made; all other worktrees were preserved.

Reconciled Person 1's PR #23 comments in [the observation decision record](OBSERVATION_RATIFICATION_PROPOSAL.md) and prepared [the separate shared integration proposal](SHARED_INTEGRATION_DECISION_PROPOSAL.md). After the initial review packet, the user supplied both developers' explicit joint approval of twelve observation rules. ADR-010 now marks **observation contract semantics ratified**. Updated OpenAPI and synthetic fixtures for complete anchored windows on counts/overflow, named-product replacement counts, minimal seven-day keyed receipts, and sanitized changed/deleted/deletion replay outcomes. Corrected four malformed date-filter descriptions. No endpoint, migration or live AI integration was added.

| Check | Actual result |
| --- | --- |
| `python -m unittest discover -s contracts -v` | 4 passed, 0 failed, 0 skipped after ratification changes. |
| `python -m json.tool contracts/v1/openapi.json` and `python -m json.tool contracts/v1/mocks.json` | Both passed. |
| `Draft202012Validator.check_schema` over OpenAPI component schemas | 48 component schemas valid. |
| `python -m ruff check contracts` and `python -m ruff format --check contracts` | Both passed; 1 Python file already formatted. |
| `git diff --check`, `git diff --cached --check`, `git diff --name-only --diff-filter=U` | No whitespace errors or unresolved conflicts. |

The receipt expires 604800 seconds after transaction commit. Within that window, incompatible key reuse and changed-resource replay return sanitized 409; deleted-resource replay returns sanitized 410 `result_unavailable`; authorized deletion replay returns bodyless 204. After expiry, the key has no replay guarantee and a repeated creation can create a new record. Contract regressions cover the schema and declared outcomes; runtime, migration and PostgreSQL behavior remain untested because persistence is not implemented. Separate joint approval is still needed for purpose-specific AI consent, delegation, conversation/memory persistence, reminders, broader retention/erasure and any public integration errors. Existing development databases were not used.
## Final observation integration — persistence checkpoint — 2026-12-24

Created isolated `feature/platform-final-integration` from `origin/develop` `c8a9d90`, which includes merged PR #23 and ratified ADR-010. Added separate owner-scoped symptom and bleeding models, a seven-day minimal observation receipt table, explicit runtime grants, database constraints and optional same-owner period foreign keys. PostgreSQL `ON DELETE SET NULL (period_id)` preserves observation ownership and content when a period is deleted. No AI-owned files or shared contracts changed.

The isolated `sakhi_obs_final` PostgreSQL 16 container uses synthetic credentials and a disposable `sakhi_observation_test` database. Alembic upgraded from an empty schema through `20261224_05`, downgraded to `20261212_04`, then reapplied `20261224_05`. `python -m pytest -q tests/test_database.py -k test_observation_ -p no:cacheprovider --tb=short` with distinct migration and restricted runtime roles: **2 passed, 31 deselected, 0 failed, 0 skipped**. Backend Ruff lint and Python compilation passed for the persistence files. These are phase-specific results; the complete suite and application behavior remain pending.

## Final observation integration — authenticated API checkpoint — 2026-12-24

Added session-owned symptom and bleeding create/list/detail/correct/delete routes. Synchronous SQLAlchemy work runs in FastAPI's worker thread. Inputs enforce strict dates, revisions and booleans, IANA offset consistency, complete anchored count/overflow windows, named-product replacement counts and optional same-owner period links. Owner-bound encrypted keyset cursors use the existing dedicated cursor key ring with a separate authenticated-data label. Mutation receipts store keyed request and current-state fingerprints plus minimal outcome metadata; no response snapshot. Transaction-scoped advisory locks, row locks, rollback and restricted-role tests cover concurrent replay, stale revisions and a retryable lock timeout.

The final complete restricted-role backend command `python -m pytest -q tests -p no:cacheprovider --tb=short` passed **72 tests, 0 failed, 0 skipped**. Seven observation database tests and five focused host validation/access-log cases passed within that suite. The first complete run had **67 passed, 1 failed** because test-only cursor key environment variables changed an existing fail-closed configuration test; the rerun omitted those unrelated variables and passed. `python -m unittest discover -s contracts -v` passed **4/4**. Backend Ruff lint, changed-file Ruff formatting and `git diff --check` passed. The API has not yet been checked through the final Docker stack or browser frontend.


## Final observation integration ? frontend checkpoint ? 2026-12-24

Added authenticated symptom and bleeding forms and paginated owner-scoped history to the existing dashboard. Corrections use optimistic revisions; deletion uses If-Match. The UI distinguishes blank/unreported from explicit zero, false and unknown, requires complete anchored windows before count/overflow submission, and allows only explicit period linkage. Requests use the existing same-origin cookie and CSRF client, durable idempotency keys and cancellation on logout/session expiry. No observation data is stored in browser storage or sent to AI.

`npm test`: **29 passed, 0 failed, 0 skipped** (14 API, 10 calendar, 5 preview). `npm run typecheck`, `npm run lint` and `npm run build` passed. The first optimized build was blocked by sandbox child-process `spawn EPERM`; the permitted rerun passed. Isolated `sakhi_obs_final` Compose built backend, frontend and AI mock images; PostgreSQL and all three services became healthy. The test fixture had reset the disposable schema, so Alembic was reapplied through `20261224_05` before browser acceptance. The first browser attempt at `127.0.0.1` was blocked by Next development-origin handling; `localhost` succeeded without weakening application configuration.

Chrome suites against the isolated stack: new observation flow **8 steps passed** (registration/login, severity zero, correction, bleeding zero/false window, invalid count, deletion, mobile accessibility, cross-account 404); existing dashboard **15 passed**, calendar **9 passed**, expiry **5 passed**, and synthetic chat/reminder **6 passed**. An existing dashboard test initially used ambiguous `Page 1` text after the new history panel; scoping it to the period region resolved the test ambiguity. All observation HTTP responses inspected by the browser had `Cache-Control: no-store`. A count-only inspection of backend/frontend container logs found **0** observation UUID paths, query strings, synthetic emails, tested health dates or window payload keys. Proxy/APM telemetry remains unverified.


## Final observation integration ? privacy, retention and final verification ? 2026-12-24

Added `app.observation_retention` to prune expired minimal observation receipts in bounded batches with the restricted runtime role. The seven-day replay rule already rejected expired receipts; the command supplies physical cleanup for keys that are never reused. A disposable PostgreSQL regression inserted two expired and one unexpired synthetic receipt: batch size one deleted each expired row and preserved the live row. The command ran successfully against the isolated migrated database (`exit 0`). Daily scheduling is an operations requirement and has not been deployed. The runtime role correctly received `permission denied` when an inspection command attempted to read `alembic_version`; the migration role confirmed revision **`20261224_05`**. This expected permission boundary is not a migration failure.

Final restricted-role backend command `python -m pytest -q tests -p no:cacheprovider --tb=short`: **73 passed, 0 failed, 0 skipped**. `python -m ruff check .` from `backend/` and changed-file `python -m ruff format --check` passed; `python -m pip check` found no broken requirements. `python -m unittest discover -s contracts -v`: **4 passed**. Frontend `npm test`: **29 passed**; TypeScript, ESLint and optimized Next build passed. Chrome acceptance against the final isolated stack: observations **8**, dashboard **15**, calendar **9**, near-future expiry **5**, synthetic chat/reminder preview **6** steps, all passing. A page-number selector in the existing dashboard browser test was scoped to the period panel after the observation panel introduced its own pagination.

Compose configuration validated. The isolated stack's PostgreSQL, backend, frontend and merged AI containers were healthy. Alembic migrated the disposable schema from empty through `20261224_05` after the test fixture reset; earlier migration verification also downgraded to `20261212_04` and reapplied the new revision. Backend `/health`, AI `/health`, AI `/readyz`, frontend `/` and `/dashboard` returned **200**. AI readiness reported `mock`; unsigned `/internal/v1/chat/messages` returned **401**. The observation browser suite verified HTTP **404** for another account's record and `Cache-Control: no-store` on its observed API responses. Container log inspection printed aggregate pattern counts only: **0** observation UUID paths, observation query strings, synthetic emails, tested health dates or window payload keys. External reverse-proxy/APM redaction, production cookies, scheduled receipt pruning, real-user AI authorization and deployment remain unverified or unapproved. No AI-owned code or shared contract was modified.


## PR #31 integrated observation compatibility verification - 2026-12-24

At the start of this verification, `feature/platform-final-integration` was already clean at local merge commit `134a8ce`, with `origin/develop` `fb07079` (PR #31) as an ancestor. This verification did not create the merge, modify AI-owned code, change shared contracts, commit, push or deploy. PR #31 changes only shared contracts and integration documentation relative to prior develop `c8a9d90`. The four public symptom/bleeding OpenAPI paths and ten observation schemas compare unchanged; ADR-010's decision row is unchanged. ADR-011 is explicitly a proposal and does not authorize runtime interfaces or real-user AI processing. The feature-only diff against `origin/develop` remains platform code and documentation.

| Check | Actual result |
| --- | --- |
| `python -m unittest discover -s contracts -v` | **5 passed, 0 failed**; includes the new draft integration-contract fixture test. |
| `python -m pytest -q tests -p no:cacheprovider --tb=short` from `backend/` with distinct migration and restricted runtime roles on disposable `sakhi_observation_pr31_test` | **73 passed, 0 failed, 0 skipped**. |
| `npm test` from `frontend/` | **29 passed, 0 failed, 0 skipped** (14 API, 10 calendar, 5 preview). |
| `python -m ruff check .` and changed-file `python -m ruff format --check` from `backend/`; `git diff --check origin/develop...HEAD` | Passed. |
| `docker compose ... config --quiet`; migration profile; `up -d --build --wait` | Passed. Disposable PostgreSQL, backend, frontend and merged AI containers healthy; Alembic revision **`20261224_05`**. |
| Backend/AI `/health`, AI `/readyz`, frontend `/` and `/dashboard` | HTTP **200**; AI readiness mode **`mock`**. Unsigned AI `/internal/v1/chat/messages` returned **401**. Draft backend authorization-recheck and public chat routes returned **404**. |
| `npm run test:observations-e2e` with Chrome and synthetic accounts | **8 passed, 0 failed**: registration/login, explicit zero/false, correction, complete-window validation, deletion, mobile accessibility and cross-account 404. |

Only the new `sakhi_obs_pr31_check` Compose containers, network, synthetic volume, ignored `.env` and untracked override were removed. Existing development databases, containers and other worktrees were untouched. No confirmed integration regression was found. The build-log update remains uncommitted by request; hosted PR CI and production telemetry were not verified in this local check.


## PR #32 review findings - 2026-12-24

Added revision `20261224_06` and aligned the ORM check so a non-null replacement count requires a non-null named product. Restricted-runtime PostgreSQL regressions cover null, other, mixed, zero, positive and missing counts. The complete backend suite passed **80 tests, 0 failed, 0 skipped**; shared contracts passed **5 tests**. Fresh migration upgrade, downgrade to `20261224_05`, and reapplication passed on disposable `sakhi_review32` PostgreSQL. Backend Ruff, changed-file formatting, pip check and whitespace checks passed. The disposable container, volume and synthetic configuration were removed.

A deterministic one-second transaction delay confirms the receipt timestamp is sampled before commit; expiry may occur early. ADR-010 requires exactly 604800 seconds after commit. No non-atomic post-commit write or contract change was introduced. Exact anchoring remains unresolved: jointly decide whether to retain the existing atomic transaction with a precisely defined pre-commit server timestamp, or approve and verify a database commit-timestamp mechanism and its operational guarantees. Until then this finding blocks acceptance.


## Observation persistence hotfix verification - 2026-12-28

Both developers explicitly approved amending ADR-010: observation receipt expiry is exactly 604800 seconds after a trusted server UTC timestamp sampled at the end of mutation processing immediately before the atomic commit; commit latency can shorten the post-commit replay window. Renamed the receipt timestamp to `recorded_at` through reversible migration `20261224_06`, retained atomic receipt and mutation persistence and fixed the nullable product-type CHECK in both migration and ORM. The earlier unresolved timestamp note above describes the state before this joint amendment.

The complete restricted-runtime PostgreSQL suite passed **82 tests, 0 failed, 0 skipped**, including null/mixed/named product count checks, delayed commit, exact expiry boundary, rollback and concurrent duplicate requests. The first run reported **81 passed, 1 failed** from a test-only Python clock scoping error; after correction the full suite passed. Fresh upgrade, downgrade to `20261224_05` and reapplication succeeded. Shared contract tests passed **5/5**, JSON validation passed, backend and contract Ruff and changed-file formatting passed, pip check and Git whitespace passed. The isolated `sakhi_hotfix_test` database was used; the existing synthetic demo was preserved.


## PR #34 review corrections - 2026-12-28

Migration `20261224_06` now creates its replacement-product check `NOT VALID`: legacy observations with a count and missing product remain unchanged, while inserts and updates are constrained. An isolated migration regression inserted a legacy incompatible row at revision 05, upgraded to 06, confirmed the row and count were preserved and verified a restricted runtime update is rejected. Remediation requires a separate joint decision; the database design documents private inventory and later explicit constraint validation.

Receipt creation now computes the keyed state fingerprint first, flushes the mutation, and executes a single PostgreSQL insert using `clock_timestamp()` materialized once for both the recorded timestamp and 604800-second expiry. Commit follows immediately, with the mutation and receipt in the same transaction. A delayed-flush regression verifies the recorded timestamp follows the delayed mutation flush; existing delayed-commit, exact expiry, rollback and concurrency regressions remain.

Disposable restricted-role backend suite: **84 passed, 0 failed, 0 skipped**. The first run had **83 passed, 1 failed** due to recursion in the new test's flush hook; fixed the test and reran the full suite. Fresh upgrade, downgrade to revision 05 and reapplication passed.


## Deployment preparation - 2026-12-28

Prepared a separate synthetic tester Compose configuration and Linux runbook based on `origin/develop` `2e3ce2f`. Only Caddy publishes host ports; frontend, backend, PostgreSQL and mock AI use private networks. Caddy requires tester basic authentication and blocks public registration. The backend uses production Secure cookies and an explicit HTTPS origin; the frontend uses a production Next build with the backend rewrite fixed at build time. The AI service is isolated, and reminder/chat remain previews. This preparation does not authorize deployment or real health data.

Using synthetic credentials, `docker compose ... config --quiet` passed; rendered configuration showed only proxy ports and internal app/data/AI networks. Caddy config validation passed with a generated synthetic hash (an initial intentionally invalid placeholder hash failed as expected). Production frontend image built and its rewrite was verified as `http://backend:8000`. An isolated no-public-port rehearsal applied migrations through `20261224_05` and PostgreSQL, backend, frontend and AI became healthy. Synthetic account registration succeeded; initial period seeding failed with 401 because Secure cookies were not sent over internal HTTP. After explicitly forwarding the container-local session cookie, login and three synthetic period writes succeeded. Linux shell syntax and `git diff --check` passed. The rehearsal containers and volumes were removed.

Not verified: live HTTPS/ACME, public proxy access control and registration bypass resistance, complete clean-seed rerun, backup restoration, external proxy/APM log redaction and production security review. The application cannot enforce that tester-entered content is synthetic; this remains a deployment blocker. The observation hotfix is not in the develop base. No paid infrastructure or deployment was created.


## Restricted synthetic demonstration mode - 2026-12-28

Added backend demo-mode enforcement: only `demo@example.test` may authenticate; the session dependency also rejects other accounts; registration and all writes except sign-in and sign-out return sanitized 403 before request-body parsing. Demo mode requires the dedicated `sakhi_synthetic_demo` database and is disabled by default for normal development. A one-off command provisions one fixed synthetic account, three fixed periods and one fixed symptom only into an empty account table. The production dashboard hides editing and preview chat controls and displays a synthetic-only notice; the proxy blocks registration, chat and notification pages. No AI-owned code or shared contract changed.

Backend Ruff and **7 focused tests passed**; pip check passed. The production frontend built and the isolated PostgreSQL, backend, frontend, AI and Caddy containers became healthy. Through an HTTPS proxy bound to loopback with a local test certificate, unauthenticated access returned **401**, authenticated page **200** with notice, public registration **403**, foreign account login **401**, demo login **200**, fixed history contained **3** periods, and period/symptom/bleeding/chat writes and the chat page returned **403**. A PostgreSQL custom-format backup restored into a separate disposable database; restored counts were **1 account, 3 periods, 1 symptom**. This validates the dump/restore approach, not offsite encryption or production restoration. Existing demo resources were not deliberately touched. Live public TLS, external telemetry, authorization credential operations and independent security review remain deployment gates.

Shared contract tests passed **5/5**. Unauthenticated cycle history returned 401 and authenticated logout returned 204 through the local proxy. The existing demo configuration was not changed.


## PR #35 restore workflow correction - 2026-12-28

Added `deployment/restore.sh` and documented a separate-project restore workflow. The script validates a trusted custom-format dump, creates only a new explicitly named `_restore` database, refuses the ordinary deployment project and existing targets, and runs `pg_restore --exit-on-error --no-owner` without dropping databases. Operators must verify grants, ownership, migration access and data before any cutover; failure can leave a partial new database.

In disposable Compose project `sakhi_restore_review`, the script restored a synthetic fixture and a migrated Sakhi schema to separate new databases; the full restore contained Alembic revision `20261224_05` and the synthetic row. Repeating the first restore returned exit 1 because the target already existed; source and restored rows both remained intact. Initial script execution found and fixed a shell quote error. The first migration attempt failed because the test-only table was owned by the admin rather than migration role; after correcting that temporary table's owner, migration and full-schema restore passed. Git Bash syntax and `git diff --check` passed. Existing development and demo databases were not used. No production cutover, encryption verification or application-level restored-database acceptance was performed.


## Deployment branch develop integration - 2026-12-28

Integrated `origin/develop` `2b94155` locally, retaining the PR #33 ADR-011 and PR #34 observation history together with all deployment, restricted-demo and restore entries. Updated the deployment runbook to reflect that the observation hotfix is now merged. Shared contract tests passed **5/5**, demo-mode backend tests **7/7**, backend and contract Ruff passed, and Git whitespace checks passed. PostgreSQL integration and full-stack deployment rehearsal were not repeated for this documentation conflict resolution.


## PR #35 backend CI reproduction - 2026-12-28

After merging develop, the GitHub summary reported failing backend and backend-database jobs; individual hosted logs were not available in this environment. Reproduced a likely common cause locally: with `DATABASE_URL` absent, demo middleware loaded full settings on every request and the health and validation tests returned 503 (2 failed, 7 passed in the focused reproduction). The middleware now parses the demo switch independently, validates full settings when demo mode is enabled, and returns sanitized 503 on an invalid switch or invalid enabled-demo configuration.

With the CI-style environment and no global DATABASE_URL, `python -m pytest -q -p no:cacheprovider --tb=short` passed **43 tests, 0 failed, 50 skipped** (PostgreSQL tests intentionally not configured). A disposable restricted-role PostgreSQL run of `tests/test_database.py` with no global DATABASE_URL passed **50 tests, 0 failed, 0 skipped**. Shared contracts passed **5/5**; backend and contract Ruff and Git whitespace passed. No hosted CI result has been verified for these uncommitted changes.

## Render synthetic preview preparation - 2026-12-31

Fetched `origin/develop` at `453b985` and used the existing clean deployment-preparation worktree, whose file tree matched develop. Added a free-tier Blueprint, a single-image Caddy/Next.js/FastAPI deployment, dedicated role-provisioning instructions, and an image context allowlist. The backend and frontend listen on loopback; only Caddy listens on Render's `PORT`. The image forces read-only synthetic demo mode and production cookies. Tester Basic authentication gates the application, while health is unauthenticated. The synthetic chat has preset questions only in demo mode; it remains disconnected from live AI. No real data, notification delivery, AI runtime, migration-owner credentials or shared contracts were enabled.

`docker build -f Dockerfile.render -t sakhi-render-rehearsal:local .` passed, including frontend ESLint, TypeScript and production build. `npm test` passed **29 tests**, shared contract tests passed **5**, and backend `tests/test_demo_mode.py` passed **9**; backend demo Ruff passed when run from `backend`. Host `npm run lint` and `npm run typecheck` could not find their local executables, so the successful image build supplied those checks. Blueprint YAML and OpenAPI JSON parsed successfully. `docker compose -f docker-compose.deploy.yml config --quiet` without its required environment values failed as expected and did not validate that existing deployment configuration.

An isolated PostgreSQL 16 rehearsal applied Alembic head `20261224_06`, verified `btree_gist`, seeded three synthetic periods, and verified the runtime role lacked schema CREATE, Alembic UPDATE, consent UPDATE and account DELETE. The combined image produced HTTP 200 for health, frontend, login, history and synthetic chat, 401 without tester credentials, and 403 for registration, private paths and a period write; the session cookie had Secure, HttpOnly and SameSite=Lax attributes. Local HTTP testing manually supplied the Secure cookie and is not a live HTTPS verification. A 512 MiB-limited container used **128.6 MiB** at the measured light load. The initial rehearsal exposed a health-check ordering issue and a startup race; the proxy is now started only after frontend and backend liveness checks. A separate headless Chrome test, using a synthetic mocked session, confirmed preset chat works without a free-text field. Only disposable rehearsal resources were removed.

The Render-managed role/extension privileges, hosted migrations and seeding, real HTTPS cookie transmission, infrastructure telemetry, memory under load, and hosted service availability remain unverified. Free Render PostgreSQL expires after 30 days and has no managed backups. No Render resources were created and no deployment is claimed. Independent review and explicit approval to push remain required.

Publication preparation: on explicit user approval, fetched origin and fast-forwarded the existing deployment branch to develop 453b985 without content conflicts, preserving the Render changes. The proposed PR is limited to Render configuration, restricted synthetic preview UI, its browser regression, and this log. Live Render deployment remains unauthorized for this publication task.


## Render startup/readiness fix - 2026-12-31

Fetched develop and fast-forwarded this worktree to deployed PR #38 commit `6271007`; its startup files matched the previous preparation. Confirmed the startup design withheld the only public listener until a bounded loop of one-second HTTP probes succeeded, discarded all probe errors, and used static proxy health afterward. A controlled healthy 1.2-second response reproduced failure of the one-second probe and success with a five-second timeout. The specific dependency or configuration that failed on the hosted instance cannot be recovered from the supplied logs; no hosted environment, records or credentials were changed.

Caddy now validates configuration with a sanitized failure diagnostic and starts alongside the local application processes, explicitly binding `0.0.0.0:$PORT`. Its public `/health` forwards to a backend readiness handler, which reports fixed component/status labels and returns 503 until backend configuration, restricted database role/schema/extension checks, and the localhost frontend pass. Database connects/statements and frontend requests have bounded timeouts; exceptions and connection details are not logged. Child exits identify the failed component and stop the group. Caddy error-log request objects are removed, preventing request headers/query data from being dumped on transport errors. Existing production cookies, tester authentication, loopback application listeners and read-only synthetic mode remain enforced. Dockerfile resource defaults and password hashing strength remain unchanged.

Verification: `python -m pytest -q tests/test_readiness.py tests/test_demo_mode.py tests/test_health.py tests/test_auth_primitives.py -p no:cacheprovider` from backend passed **45, 0 failed, 0 skipped**. This includes five new readiness regressions. Backend Ruff and changed-Python formatting passed; shared contract discovery passed **5**; OpenAPI JSON and whitespace checks passed. `docker build -f Dockerfile.render -t sakhi-render-startup-fix:local .` passed, using the existing frontend lint/TypeScript/production build layers. No frontend source changed.

On a fresh disposable migrated/seeded PostgreSQL 16 fixture at `PORT=10000`, a cold web-container run limited to **0.1 CPU and 512 MiB** exposed its public listener at **29.0 seconds** and became ready at **127.1 seconds**. It passed tester gate, frontend, login, history and write-denial checks. An earlier 90-iteration observation window expired before readiness; it did not establish an application crash. The first socket assertion inspected only IPv4 and failed because Go used a dual-stack wildcard socket. The corrected inspection of both kernel listener tables confirmed port 10000 on a wildcard socket and application ports 8000/3000 on IPv4 loopback.

A separate complete final-image recovery run warmed the application before applying **0.1 CPU / 512 MiB**, verified health/login/history 200, unauthenticated gate 401, registration/write/internal denial 403, Secure/HttpOnly/SameSite cookie attributes, database outage health 503 with the database label, and recovery to 200. Measured memory was **129.9 MiB / 512 MiB**. Generated credentials and request-object dumps were absent from captured logs. Local HTTP cookie tests manually supplied the Secure cookie; hosted HTTPS was not tested. Only newly created disposable test resources were removed. Existing setup/recovery virtual environments were preserved and excluded from the commit. No push, hosted deployment, database recreation, real-user processing or notification activation was performed.


## Second Render Caddy validation investigation - 2026-12-31

Inspected `28ebae1` startup and the existing image (Caddy **v2.10.2**, UID **10001**). The script discarded the Caddy validator's entire stderr and return details. In synthetic exact-image trials, valid values passed; a quoted port and spaced username failed; quoted hashes, doubled-dollar hashes, HOME=/opt/render and unwritable XDG overrides passed Caddy's validator. Thus Caddy validation alone does not establish usable credential formatting or writable state storage. The user confirmed an unquoted default port, a single-token username, a raw 60-character bcrypt hash, and no custom directory overrides. Those confirmations rule out the common local reproductions as a confirmed hosted cause. Hosted image/runtime identity, actual captured Caddy error and termination status remain unavailable; no claim is made that the precise hosted root cause has been established.

Added a stdlib proxy preflight, copied explicitly into the Docker image and run before launching application children. It checks port/username/hash structure, readable Caddyfile and writable config/data directories; Caddy validation remains mandatory. It captures subprocess output without printing it, reports fixed error classifications, logs only the numeric Caddy version and UID, and includes the numeric validator exit code/signal when available. Moving validation ahead of the children also removes concurrent application cold-start pressure during that check. No authentication, production cookies, health checks, listeners, database configuration or synthetic read-only restrictions were relaxed. The Caddyfile itself was left unchanged after successful exact-image validation.

`deployment/render/test_proxy_preflight.py`: **21 passed, 0 failed, 0 skipped** using a fresh writable temporary directory outside the filesystem sandbox. Earlier attempts had pytest temporary-directory permission/setup errors (6 tests passed, 14 fixture errors); those were environment failures, not skipped tests. Root Ruff and formatter checks passed for the new files. The final Docker build passed. Eight initial container environment cases produced expected fixed diagnostics without hashes, followed by five finalized image cases (valid, quoted port, bad hash, bad username, unwritable XDG) all producing expected results. A full non-root final-image startup with PORT=10000 and fictional credentials validated Caddy, returned 401 without tester authentication, 200 with correct tester credentials and 403 for a private endpoint. An intentionally unavailable fictional database produced readiness 503, without connecting to any hosted database. Version/UID diagnostics were present and generated password/hash/DSN values were absent from inspected logs. Only newly created disposable test containers were removed; existing virtual environments and test directories were preserved. Backend demo/readiness regressions passed **14 tests, 0 failed, 0 skipped**, and their Ruff check passed. No hosted environment changes, database writes, pushes or deployments were performed. The next hosted diagnostic is needed to establish the exact remaining cause if the reordered preflight does not resolve it.


## Caddy executable capability fix - 2026-12-31

Fetched latest develop and inspected deployed merge `539cb74`, then fast-forwarded this worktree to its identical file tree. Traced `caddy_binary_not_executable` to `PermissionError` caught around Caddy version/validation subprocess execution. Confirmed a packaging defect: `/usr/local/bin/caddy` was mode 0755, ELF machine 62 (x86-64), statically linked (`ldd`: not a dynamic executable), with no PT_INTERP loader, but retained upstream effective `CAP_NET_BIND_SERVICE` in `security.capability`. Normal non-root Docker execution worked. The same original image under `--cap-drop=ALL --security-opt=no-new-privileges` failed direct execution with EPERM and reproduced exactly `startup component=proxy status=caddy_binary_not_executable` (exit 1). This is the Linux file-capability/bounding-set execution restriction, not a missing musl loader, invalid bcrypt value or missing executable mode. The hosted kernel policy was not inspected directly; the exact reported symptom was reproduced with the original final image under the corresponding restriction.

The Dockerfile now installs a fresh mode-0755 Caddy inode without inherited file capabilities, preserving non-root operation and requiring no additional privileges for port 10000. Startup and preflight use the absolute executable path. After `USER app`, a build regression executes `/usr/local/bin/caddy version` and asserts `security.capability` is absent. No Caddy validation, authentication, readiness, cookie, database or read-only controls were bypassed. The Caddyfile and backend/frontend implementation were unchanged.

`docker build --no-cache -f Dockerfile.render -t sakhi-render-capability-fix:local .` passed, including a fresh frontend ESLint, TypeScript and production build and the final-user Caddy regression. A final incremental packaging run incorporated Python formatting only, using the freshly rebuilt layers. Verified final linux/amd64 image `sha256:774d47d9d29195c2a9a9b9a79f4ab92068b09bcb02af22064b66b108b8e743d6`, user app/UID 10001, under dropped capabilities and no-new-privileges: Caddy version succeeded and the file capability was absent. An initial shell-wrapped metadata assertion had a PowerShell quoting error; argument-list subprocess execution corrected that test invocation and passed.

Focused proxy regressions: **21 passed, 0 failed, 0 skipped**; backend demo/readiness: **14 passed, 0 failed, 0 skipped**; shared contracts: **5 passed**. Ruff, changed-Python formatting and whitespace checks passed. The build retains the existing harmless Docker linter warning matching the non-secret `AUTH_PASSWORD_MAX_CONCURRENCY` environment name.

Complete final-image smoke ran as UID 10001 with `--cap-drop=ALL --security-opt=no-new-privileges --cpus 0.1 --memory 512m`, PORT=10000. Only a new disposable PostgreSQL instance was used. Test setup created schema from existing ORM metadata and fictional fixtures once, with a distinct restricted runtime role; no Alembic, demo seed command, hosted connection, migration rerun or existing-record modification was performed. Public port responded at **16.1 seconds**, readiness reached 200 at **89.8 seconds**. Tester gate 401, frontend 200, demo login 200, history 200 with three fictional periods, registration/private-path/write denial 403, Secure/HttpOnly/SameSite cookie attributes, wildcard proxy port with loopback-only application ports, required runtime-role readiness, and secret-free captured logs all passed. Measured memory: **128.1 MiB / 512 MiB**. Secure cookie reuse was manually supplied in the local HTTP client, not a hosted HTTPS verification. Only disposable test fixtures/containers were removed; all existing databases and worktrees were preserved. No plan change, hosted deployment, push or security weakening occurred. Hosted rollout remains pending approval; this test is synthetic and is not clinical or real-user production validation.

## Public fictional-data prototype

Added a separate Render web Blueprint and build-selected public mode from develop at ce21618. The public landing, registration and login use the existing app. Protected pages and APIs retain account sessions, Secure cookies, CSRF and Origin checks. The public proxy allows only enumerated application API paths, caps bodies at 4 KB, drops request objects from proxy errors and keeps both upstreams on loopback. A separate database named sakhi_public_prototype is required. The existing restricted Blueprint and default tester gate are preserved.

The forms offer preset fictional period, symptom and bleeding examples. A backend write policy checks the same fixture values before invoking the existing owner-scoped handlers. The existing revision and idempotency behavior remains in those handlers. Chat stays a preset-only client preview, reminders remain local previews, and live inference, external delivery and consent mutation are disabled for this mode. The existing password hashing is unchanged. Public mode ignores forwarded addresses so the existing separate registration and login limits apply as process-wide budgets on the single backend instance. An occupied budget can delay other visitors. Registration does not verify mailbox ownership.

Verification used only disposable local resources. The complete restricted-role PostgreSQL backend suite passed 106 tests with zero skips. Frontend unit tests passed 29, proxy preflight tests 21, and shared contracts 5. Backend and proxy Ruff, whitespace, and Blueprint parsing passed. Both Docker images built with ESLint, TypeScript and production Next.js checks. The production dependency prune reported zero vulnerabilities after npm ci reported two moderate advisories in the full build dependency set. The default restricted image returned 401 with a Basic challenge.

The hardened public Docker image served landing and registration 200 without a Basic challenge. Registration returned 201, sign-in and history 200, and logout and period deletion 204. Anonymous and revoked sessions received 401. Cross-account record operations returned 404. Foreign Origin, missing CSRF, arbitrary records, and private/internal routes returned 403. Valid fictional period creation, completion, correction, deletion, symptom and detailed bleeding writes succeeded. A changed forwarded address did not bypass the registration budget (429 with Retry-After), and an oversized body returned 413. The runtime used 164.7 MiB in a 512 MiB-limited test container. The local HTTPS Chrome smoke passed registration, login, secure cookie transmission, fictional forms, preset chat and logout. Its first attempt timed out using a local relay with case-sensitive Content-Length handling. The corrected relay and explicit registration assertion passed.

No hosted service, database or Render setting was changed. Hosted capacity and rollout remain to be verified after approval. The restricted and public databases must remain separate, and Render allows only one free PostgreSQL instance per workspace.
