#!/bin/bash
set -euo pipefail
: "${DATABASE_URL:?restricted runtime URL required}"
: "${AUTH_SECRET_KEY:?AUTH_SECRET_KEY required}" "${AUTH_ALLOWED_ORIGINS:?AUTH_ALLOWED_ORIGINS required}"
: "${CYCLE_HISTORY_CURSOR_KEYS_JSON:?cursor keys required}" "${CYCLE_HISTORY_ACTIVE_KEY_ID:?cursor key ID required}"
# These are fixed here, rather than trusting mutable deployment environment values.
export ENVIRONMENT=production BACKEND_INTERNAL_URL=http://127.0.0.1:8000
export AUTH_PASSWORD_MAX_CONCURRENCY=1
proxy_args=()
case "$(cat /app/render-mode)" in
    restricted)
        export SAKHI_DEMO_MODE=true SAKHI_PUBLIC_PROTOTYPE=false
        config=/app/Caddyfile ;;
    public)
        export SAKHI_DEMO_MODE=false SAKHI_PUBLIC_PROTOTYPE=true
        proxy_args=(--no-proxy-headers)
        config=/app/Caddyfile.public ;;
    *) exit 1 ;;
esac
python /app/proxy_preflight.py "$config"
cd /app/backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log "${proxy_args[@]}" & backend=$!
cd /app/frontend
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000 & frontend=$!
cleanup() { kill "$backend" "$frontend" "${proxy:-}" 2>/dev/null || true; wait || true; }
trap cleanup EXIT TERM INT
/usr/local/bin/caddy run --config "$config" --adapter caddyfile & proxy=$!
echo 'startup component=proxy status=starting'
wait -n "$backend" "$frontend" "$proxy" || true
for component in backend frontend proxy; do
    pid="${!component}"
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "startup component=$component status=process_exited" >&2
    fi
done
exit 1
