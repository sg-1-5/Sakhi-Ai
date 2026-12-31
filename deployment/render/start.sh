#!/bin/bash
set -euo pipefail
: "${PORT:?PORT required}" "${DATABASE_URL:?restricted runtime URL required}"
: "${AUTH_SECRET_KEY:?AUTH_SECRET_KEY required}" "${AUTH_ALLOWED_ORIGINS:?AUTH_ALLOWED_ORIGINS required}"
: "${CYCLE_HISTORY_CURSOR_KEYS_JSON:?cursor keys required}" "${CYCLE_HISTORY_ACTIVE_KEY_ID:?cursor key ID required}"
: "${DEMO_BASIC_USER:?tester user required}" "${DEMO_BASIC_HASH:?tester password hash required}"
# These are fixed here, rather than trusting mutable deployment environment values.
export SAKHI_DEMO_MODE=true ENVIRONMENT=production BACKEND_INTERNAL_URL=http://127.0.0.1:8000
export AUTH_PASSWORD_MAX_CONCURRENCY=1
cd /app/backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log & backend=$!
cd /app/frontend
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000 & frontend=$!
cleanup() { kill "$backend" "$frontend" "${proxy:-}" 2>/dev/null || true; wait || true; }
trap cleanup EXIT TERM INT
if ! caddy validate --config /app/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    echo 'startup component=proxy status=configuration_invalid' >&2
    exit 1
fi
caddy run --config /app/Caddyfile --adapter caddyfile & proxy=$!
echo 'startup component=proxy status=starting'
wait -n "$backend" "$frontend" "$proxy" || true
for component in backend frontend proxy; do
    pid="${!component}"
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "startup component=$component status=process_exited" >&2
    fi
done
exit 1
