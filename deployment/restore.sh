#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE to the isolated private env file}"
: "${SAKHI_BACKUP_FILE:?Set SAKHI_BACKUP_FILE to a decrypted custom-format dump}"
: "${SAKHI_RESTORE_PROJECT:?Set SAKHI_RESTORE_PROJECT to the isolated Compose project}"
: "${SAKHI_RESTORE_DB:?Set SAKHI_RESTORE_DB to a new database ending in _restore}"
case "$SAKHI_ENV_FILE" in /*) ;; *) echo 'Environment file path must be absolute.' >&2; exit 1;; esac
case "$SAKHI_BACKUP_FILE" in /*) ;; *) echo 'Backup path must be absolute.' >&2; exit 1;; esac
case "$SAKHI_RESTORE_PROJECT" in sakhi-deployment|sakhi_deployment|*[!a-z0-9_-]*|'') echo 'Choose a separate isolated Compose project.' >&2; exit 1;; esac
case "$SAKHI_RESTORE_DB" in *[!a-z0-9_]*|'') echo 'Invalid restore database name.' >&2; exit 1;; esac
case "$SAKHI_RESTORE_DB" in *_restore) ;; *) echo 'Restore database name must end in _restore.' >&2; exit 1;; esac
[ "${#SAKHI_RESTORE_DB}" -le 63 ] || { echo 'Restore database name is too long.' >&2; exit 1; }
[ -f "$SAKHI_BACKUP_FILE" ] && [ -r "$SAKHI_BACKUP_FILE" ] || { echo 'Backup file is not readable.' >&2; exit 1; }
compose() { docker compose --env-file "$SAKHI_ENV_FILE" -p "$SAKHI_RESTORE_PROJECT" -f docker-compose.deploy.yml "$@"; }
# Read and validate the archive before creating anything. No database is dropped.
compose exec -T postgres pg_restore --list < "$SAKHI_BACKUP_FILE" > /dev/null
if ! compose exec -T -e SAKHI_RESTORE_DB="$SAKHI_RESTORE_DB" postgres sh -c 'exec createdb -U "$POSTGRES_USER" -- "$SAKHI_RESTORE_DB"'; then
  echo 'Database creation failed; an existing target is never overwritten.' >&2
  exit 1
fi
if ! compose exec -T -e SAKHI_RESTORE_DB="$SAKHI_RESTORE_DB" postgres sh -c 'exec pg_restore -U "$POSTGRES_USER" --no-owner --exit-on-error -d "$SAKHI_RESTORE_DB"' < "$SAKHI_BACKUP_FILE"; then
  echo 'Restore failed; the newly created database may be partial. Inspect it before any manual cleanup.' >&2
  exit 1
fi
echo 'Restore completed in the new isolated database. Verify data, grants, schema ownership and migrations before any cutover.'
