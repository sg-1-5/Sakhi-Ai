# Synthetic tester deployment preparation

This configuration is a rehearsal and requires both developers' review before any deployment. It does not authorize real health records, clinical use, or external AI/notification services. **Restricted mode:** the backend accepts sign-in only for the provisioned synthetic account, rejects registration and all data mutations except login/logout, and uses a dedicated database named `sakhi_synthetic_demo`. The proxy blocks chat and notification pages. The UI displays a synthetic notice and hides editing controls. Use a fresh dedicated database and the fixed seed only; database administrator access and infrastructure configuration remain trusted. Independent security and operations review is still required before exposure.

Use a dedicated Linux VPS with Docker Engine and Compose v2.24 or later, at least 4 GiB RAM and 2 CPUs for a small synthetic test; measure before increasing users. A DNS name must point to the server and TCP 80/443 must reach Caddy for HTTPS. Firewall all other inbound ports and restrict SSH separately. AI is isolated on its own internal network and remains mock-only; chat and reminders remain browser previews. No external notifications are configured.

Copy `deployment/env.example` to a private absolute path outside the repository, set mode 600, and fill every field. Supply distinct random URI-safe database passwords, an authentication secret of at least 32 random characters, and a dedicated cursor key ring. Set `DEMO_HOST` to the exact DNS name; the allowed origin is derived as `https://<host>`. The backend's production setting enables Secure session cookies. Generate a Caddy basic-auth hash offline with `docker run --rm -it caddy:2.10-alpine caddy hash-password`; do not pass the plaintext as a command argument. In the Compose env file escape each `$` in that hash as `$$`. Share tester credentials through an approved private channel; rotate and revoke them as needed. Do not use example credentials.

From the repository root on Linux after approval:

```sh
export SAKHI_ENV_FILE=/secure/path/sakhi-demo.env
sh deployment/start.sh
export SYNTHETIC_DEMO_PASSWORD='set-through-a-private-prompt'
sh deployment/seed.sh
unset SYNTHETIC_DEMO_PASSWORD
```

The seed creates only `demo@example.test`, three fixed synthetic period records and one fixed symptom. The backend requires demo mode and an empty account table; the proxy and backend block public registration. Start the seed only on a fresh dedicated demo database; a repeat fails safely. Set the password through a private prompt rather than shell history. Give authorized testers the URL and credentials securely and instruct them to enter synthetic data only.

Validate without publishing secrets: `docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml config --quiet`. Check unauthenticated HTTPS returns 401, approved tester access succeeds, `/register` returns 403, cookies carry Secure/HttpOnly/SameSite, and backend/database/AI have no published ports. `/health` is liveness, not a migration or readiness guarantee. Verify migration version with the migration role. Avoid logging URLs, query strings or request bodies at the proxy, gateway and APM. Caddy access logging is not enabled here; verify all upstream and host logs before use.

For an encrypted, access-controlled backup, set `SAKHI_BACKUP_FILE` to a new absolute location and run `sh deployment/backup.sh`; encrypt the resulting dump immediately and test restore into a disposable database. Protect and separately retain backup encryption keys. `sh deployment/rollback.sh` explains the manual rollback gate; it does not overwrite data or downgrade schemas. Stop with `docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml down` (no `-v`).

### Restore verification

Stop and investigate an incident before considering a cutover. Provision a **separate Compose project and PostgreSQL volume** with the same required roles and extensions; never point the restore project at the running deployment's volume. Decrypt the custom-format dump into a protected temporary file and restrict its permissions. From the repository root on Linux, after starting only the isolated project's PostgreSQL service:

```sh
export SAKHI_ENV_FILE=/secure/path/isolated-restore.env
export SAKHI_BACKUP_FILE=/secure/path/decrypted-backup.dump
export SAKHI_RESTORE_PROJECT=sakhi-restore-check
export SAKHI_RESTORE_DB=sakhi_check_restore
docker compose --env-file "$SAKHI_ENV_FILE" -p "$SAKHI_RESTORE_PROJECT" -f docker-compose.deploy.yml up -d --wait postgres
sh deployment/restore.sh
```

The script validates the archive, creates a **new** database ending in `_restore`, and runs `pg_restore --exit-on-error --no-owner`. Restore only trusted archives: a PostgreSQL dump can contain executable SQL. It refuses an existing target and never drops a database. A failed restore can leave a partial new database for authorized inspection. Because `--no-owner` restores objects under the restore administrator, verify and explicitly repair schema/object ownership, grants and migration-role access before any future cutover; verify Alembic revision, role restrictions and application behavior separately. Restoring into a new database is a rehearsal, not a live cutover or an automatic replacement of the development database. Protect the decrypted dump and remove it using the approved retention process after verification.

Before deployment, independently review TLS, host firewall, tester authorization, distributed rate limits, Argon2 memory limits, log redaction, secret rotation, backup encryption/restoration, retention, restricted-mode configuration and administrator access. Observation receipt and product-constraint fixes are included from develop; inventory legacy rows and validate the constraint as described in the database design before cutover. No real-user processing or production readiness is established by this rehearsal.
