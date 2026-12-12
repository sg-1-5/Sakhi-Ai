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
