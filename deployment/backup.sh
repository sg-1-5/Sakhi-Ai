#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE}"
: "${SAKHI_BACKUP_FILE:?Set SAKHI_BACKUP_FILE to a new absolute file path}"
case "$SAKHI_BACKUP_FILE" in /*) ;; *) echo 'Backup path must be absolute' >&2; exit 1;; esac
umask 077
(set -C; : > "$SAKHI_BACKUP_FILE") || { echo 'Backup path already exists' >&2; exit 1; }
if ! docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml exec -T postgres sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$SAKHI_BACKUP_FILE"; then
  echo 'Backup failed; inspect the partial file before deleting it.' >&2
  exit 1
fi
printf '%s\n' 'Backup created. Encrypt it and verify a restore in an isolated environment.'
