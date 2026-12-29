#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE to an absolute private environment file}"
case "$SAKHI_ENV_FILE" in /*) ;; *) echo 'SAKHI_ENV_FILE must be absolute' >&2; exit 1;; esac
compose() { docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml "$@"; }
compose config --quiet
compose up -d --wait postgres
compose --profile migrations run --rm --build backend-migrate
compose up -d --build --wait
