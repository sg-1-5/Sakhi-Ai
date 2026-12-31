# Render synthetic preview — preparation, not production approval

This deployment is limited to fictional records. Two layers protect the preview: a Caddy HTTP Basic tester gate and the application's seeded account and session. Backend writes other than login/logout are blocked by `SAKHI_DEMO_MODE`; the image fixes this setting and production cookie mode at startup. The backend and Next.js bind only to loopback. No AI service or external notification worker is included. Chat is a local synthetic preview; it does not send a request to an AI service. Do not enter real health information.

## Required environment values

Set these as secrets in the Render dashboard, never in the repository or Docker build arguments:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://.../sakhi_synthetic_demo?sslmode=require` using the restricted runtime role, not the Render owner or migration role. Use the internal hostname in the same Render region and percent-encode credentials. |
| `AUTH_SECRET_KEY` | Independent random secret, at least 32 characters. |
| `AUTH_ALLOWED_ORIGINS` | Exact `https://<service>.onrender.com` origin; no trailing slash or wildcard. |
| `CYCLE_HISTORY_CURSOR_KEYS_JSON` | Dedicated random cursor key ring, using the existing backend configuration format. |
| `CYCLE_HISTORY_ACTIVE_KEY_ID` | Active ID present in that key ring. |
| `DEMO_BASIC_USER` | Dedicated, non-sensitive tester-gate username. |
| `DEMO_BASIC_HASH` | Caddy-compatible bcrypt password hash; generate privately with `caddy hash-password`, not a plaintext password. |

Render supplies `PORT`. Use independent passwords for the tester gate, demo account, migration role and runtime role. Deliver tester credentials privately. Never enable the privileged owner URL in the web service. The application requires the database name to be exactly `sakhi_synthetic_demo` in demo mode. The Blueprint disables automatic deployments; publish only a reviewed commit.

## One-time database preparation

The free service has no interactive shell. Before serving traffic, use an authorized administrative workstation and a temporary, narrowly allowlisted client IP to connect to a **new dedicated** Render Postgres database. Protect connection strings and secrets from shell history and logs. Disable that external access again after provisioning. Do not use an existing database. Render documents `btree_gist` as supported on PostgreSQL 13 and newer, but the actual managed database permissions and installed extension must be verified in the specific account.

1. Verify the database name, PostgreSQL version, and that the Render owner can create the `btree_gist` extension and two distinct login roles. From the repository root, run `psql -X -v ON_ERROR_STOP=1 -f deployment/render/provision-roles.sql` using the owner's connection settings in a protected password file or secure prompt. Enter two independently generated passwords at the `\password` prompts. The script creates `sakhi_demo_migrate` and `sakhi_demo_runtime` as NOLOGIN until provisioning succeeds, and transfers the `public` schema to the migration role. Managed PostgreSQL permissions may prohibit these operations; stop if any role, ownership, or extension operation fails. Do not use the owner role as a workaround. Partial role creation must be inspected by an administrator before retrying.
2. On the workstation, install the existing backend migration requirements in a dedicated environment. Set `DATABASE_MIGRATION_URL` to the migration-role URL and `DATABASE_RUNTIME_ROLE` to the restricted runtime role name. From `backend`, run `python -m alembic upgrade head` and `python -m alembic current`; confirm the expected head. The web process deliberately cannot run migrations.
3. Verify the runtime role cannot create schema objects, change `alembic_version`, update/delete/truncate consent history, or delete accounts. Verify expected table grants and owner isolation. Then set `DATABASE_URL` to the runtime role and set the other required application settings, including demo mode. From `backend`, run `python -c "import getpass, subprocess, sys; subprocess.run([sys.executable, '-m', 'app.demo_seed'], input=getpass.getpass('New demo password: '), text=True, check=True)"`. The password is passed through standard input, not a command argument. The seed refuses a non-empty account table and creates only fixed synthetic records. Store the demo credentials securely.
4. Remove the temporary external database allowlist entry. Set the Render web service's required secrets and verify the `DATABASE_URL` uses the restricted runtime role. Never deploy if the permissions cannot be verified.

## Deploy and validate

After independent security review and merge of a reviewed commit, connect this repository and reviewed branch in Render, create the `render.yaml` Blueprint, and select only the free plans. The database and web service must be in the same region. The current Blueprint creates resources; initial provisioning may require a staged setup because the restricted runtime connection does not exist until the database is created. Pause the service until provisioning is complete. Restart it only after all required secrets are configured.

At the HTTPS URL, verify: unauthenticated application requests return 401; authorized tester login works; the demo account can see fictional records; registration, write requests and internal paths are denied; the session cookie is Secure, HttpOnly and SameSite; logout works; chat is only a local preview; and process memory stays within 512 MB under the intended tester load. Inspect Render, proxy, database and browser telemetry for sensitive values.

### Startup and readiness diagnostics

Caddy configuration is checked before starting Next.js or FastAPI, avoiding concurrent application cold starts during validation. After successful validation it binds `0.0.0.0:$PORT` while the applications start on loopback. The public port does not wait for application readiness. The supervisor exits if any child exits and identifies the component using a fixed diagnostic.

The proxy preflight requires an unquoted numeric port, a single-token tester username (`A-Z`, `a-z`, digits, underscore, dot, at sign or hyphen; maximum 64 characters), and exactly one unquoted 60-character bcrypt hash. Do not double dollar signs, include terminal output, or paste line breaks in Render fields. Configuration and data directories must be writable by the non-root image user. The preflight checks actual file access, logs the numeric Caddy version and UID, then captures Caddy validation output privately. It never prints the raw substituted error. On a validation subprocess failure it prints the exit code and a fixed classification.

| Diagnostic status | Action |
| --- | --- |
| `port_invalid` / `port_conflicts_with_local_listener` | Use Render's numeric port without quotes; do not use local ports 3000/8000. |
| `tester_username_invalid` | Use a single supported username such as `sakhi-tester`. |
| `tester_bcrypt_format_invalid` | Supply only the raw Caddy bcrypt hash, without quotes, doubled dollars or whitespace. |
| `caddyfile_unreadable` / `state_directory_unwritable` | Inspect non-root file ownership and image XDG defaults; do not run the service as root. |
| `unsupported_config_directive_or_module` / `caddyfile_syntax_invalid` | Compare the reported Caddy version and image revision with the tested build. |
| `caddy_validation_terminated_by_signal` | Inspect the numeric signal and Render resource/termination events. |
| `caddy_validation_timeout` / `caddy_execution_failed` / `caddy_binary_start_failed` | Inspect runtime compatibility and resource pressure. |
| `caddy_validation_failed` | Unrecognized captured Caddy error; requires a focused secure investigation, not a guessed credential reset. |

The original `configuration_invalid` message does not identify a root cause. Do not claim a hosted cause solely from a local malformed-input reproduction. If expected formats pass but validation still fails remotely, collect only the fixed diagnostics, Caddy version, exit code and deployment revision for review. Never post hashes, database URLs or raw substituted Caddy errors.

### Caddy executable packaging on restricted hosts

The upstream Caddy 2.10.2 Alpine image attaches an effective `CAP_NET_BIND_SERVICE` file capability to its binary. Copying that file directly preserved the capability in our Debian-based final image. Linux can reject execution with EPERM when the effective file capability cannot be satisfied by the container's capability bounding set; mode 0755 alone does not prevent that failure. This reproduced the exact `caddy_binary_not_executable` status with the old image under `--cap-drop=ALL --security-opt=no-new-privileges`. The inspected x86-64 binary is statically linked and has no ELF interpreter, so a missing Alpine/musl loader was not the cause.

The Dockerfile now installs a fresh mode-0755 executable without inherited file capabilities and checks both `caddy version` and absence of `security.capability` after switching to the final `app` user. Startup and validation use `/usr/local/bin/caddy` explicitly. Port 10000 is unprivileged: do not add capabilities, run as root or weaken the host sandbox to work around the old image. A non-cache build and a final-runtime test with dropped capabilities are required when changing the proxy packaging. Database migration and provisioning procedures are unchanged; this executable fix requires no database migration or reseeding.

Set Render's health check to `/health`. Caddy forwards that path to the backend's `/ready` handler. Before the backend starts this can return a proxy error; after startup, it returns 503 with a fixed backend-configuration, database, or frontend component until ready, and 200 only when all checks succeed. The database check uses the restricted runtime credentials, a three-second connection timeout and two-second statement timeout, checks required tables and `btree_gist`, and rejects elevated role permissions. The frontend request has a five-second timeout. Probe exceptions and connection details are never logged; only component/status transitions are logged. These checks do not replace running Alembic and checking the migration revision through the migration role, nor do they constitute clinical or deployment approval.

For `backend/configuration_invalid`, check the required environment names, exact synthetic database name, HTTPS origin and cursor-key format privately. For `database/unavailable_or_incompatible`, check the internal hostname, credential encoding, role grants, extension and completed migrations. For `frontend/unavailable`, inspect frontend process startup and resource pressure. Preserve the tester gate and read-only settings while investigating. Do not increase probe frequency or replace readiness with a static success response to hide failures.

The free PostgreSQL instance expires after 30 days and does not provide managed backups; free web services may spin down. Included bandwidth and build minutes are limited and overages may incur charges depending on workspace billing. The one-time role/extension setup, role isolation on Render, full HTTPS smoke test, memory under load, service limits, and restricted deployment on a real Render account remain unverified until explicitly tested there. Free tier is not approved for real-user or clinical use.
