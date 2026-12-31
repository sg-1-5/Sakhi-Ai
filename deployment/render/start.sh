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
ready=false
for _ in {1..60}; do
    kill -0 "$backend" "$frontend" 2>/dev/null || exit 1
    if python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=1).close(); urlopen('http://127.0.0.1:3000/', timeout=1).close()" 2>/dev/null; then
        ready=true
        break
    fi
    sleep 1
done
"$ready" || exit 1
caddy run --config /app/Caddyfile --adapter caddyfile & proxy=$!
wait -n "$backend" "$frontend" "$proxy"
exit 1
