#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE}"
: "${SYNTHETIC_DEMO_PASSWORD:?Set a synthetic demo account password}"
printf '%s' "$SYNTHETIC_DEMO_PASSWORD" | docker compose --env-file "$SAKHI_ENV_FILE" -p sakhi-deployment -f docker-compose.deploy.yml exec -T backend python -m app.demo_seed
