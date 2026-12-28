#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
generated="$repo_root/infrastructure/mtls/generated"
env_file="$repo_root/.env.private-integration"

if ! command -v openssl >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
  echo "openssl and python3 are required" >&2
  exit 1
fi
if [ -e "$generated" ] || [ -e "$env_file" ]; then
  echo "private integration files already exist; remove them deliberately before regenerating" >&2
  exit 1
fi

umask 077
mkdir -p "$generated/delegation"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM

openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 30 \
  -subj "/CN=Sakhi Synthetic Local Integration CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout "$generated/ca.key" -out "$generated/ca.crt" >/dev/null 2>&1

openssl req -new -newkey rsa:2048 -nodes -sha256 \
  -subj "/CN=backend-private" \
  -keyout "$generated/backend-server.key" -out "$work/backend-server.csr" >/dev/null 2>&1
cat >"$work/server.ext" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:backend-private,DNS:localhost,IP:127.0.0.1
EOF
openssl x509 -req -sha256 -days 30 -in "$work/backend-server.csr" \
  -CA "$generated/ca.crt" -CAkey "$generated/ca.key" -CAcreateserial \
  -extfile "$work/server.ext" -out "$generated/backend-server.crt" >/dev/null 2>&1

create_client_certificate() {
  name=$1
  ca_cert=$2
  ca_key=$3
  openssl req -new -newkey rsa:2048 -nodes -sha256 \
    -subj "/CN=$name" \
    -keyout "$generated/$name.key" -out "$work/$name.csr" >/dev/null 2>&1
  cat >"$work/$name.ext" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=clientAuth
EOF
  openssl x509 -req -sha256 -days 30 -in "$work/$name.csr" \
    -CA "$ca_cert" -CAkey "$ca_key" -CAcreateserial \
    -extfile "$work/$name.ext" -out "$generated/$name.crt" >/dev/null 2>&1
}

create_client_certificate ai-client "$generated/ca.crt" "$generated/ca.key"
create_client_certificate ai-healthcheck "$generated/ca.crt" "$generated/ca.key"

openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 30 \
  -subj "/CN=Sakhi Untrusted Test CA" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout "$generated/untrusted-ca.key" -out "$generated/untrusted-ca.crt" >/dev/null 2>&1
create_client_certificate invalid-client "$generated/untrusted-ca.crt" "$generated/untrusted-ca.key"

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
  -out "$generated/delegation-private.pem" >/dev/null 2>&1
openssl pkey -in "$generated/delegation-private.pem" -pubout \
  -out "$generated/delegation/synthetic-dev-2026.pem" >/dev/null 2>&1

openssl verify -CAfile "$generated/ca.crt" \
  "$generated/backend-server.crt" "$generated/ai-client.crt" "$generated/ai-healthcheck.crt" >/dev/null
if openssl verify -CAfile "$generated/ca.crt" "$generated/invalid-client.crt" >/dev/null 2>&1; then
  echo "untrusted test certificate unexpectedly chains to the private CA" >&2
  exit 1
fi

local_group_id=$(id -g)
python3 - "$env_file" "$local_group_id" <<'PY'
import json
import secrets
import sys
from pathlib import Path

path = Path(sys.argv[1])
scopes = (
    "authorization:lease",
    "authorization:recheck",
    "chat:read",
    "chat:write",
    "context:read",
    "memory:read",
    "memory:write",
    "purge:run",
    "sources:validate",
)
tokens = {scope: secrets.token_urlsafe(48) for scope in scopes}
quoted_tokens = "'" + json.dumps(tokens, separators=(",", ":")) + "'"
values = (
    ("POSTGRES_AI_REPLAY_USER", "sakhi_ai_replay"),
    ("POSTGRES_AI_REPLAY_PASSWORD", secrets.token_hex(32)),
    ("LOCAL_MTLS_GROUP_ID", sys.argv[2]),
    ("DATABASE_AI_REPLAY_ROLE", "sakhi_ai_replay"),
    ("SAKHI_PLATFORM_SERVICE_TOKENS_JSON", quoted_tokens),
    ("SAKHI_BACKEND_SERVICE_TOKENS_JSON", quoted_tokens),
)
path.write_text("".join(f"{key}={value}\n" for key, value in values), encoding="utf-8")
path.chmod(0o600)
PY

chmod 0644 "$generated"/*.crt "$generated"/delegation/*.pem
chmod 0750 "$generated" "$generated/delegation"
chmod 0640 "$generated"/*.key

echo "Created local synthetic private integration credentials and certificates."
echo "Use only with a disposable PostgreSQL database whose name ends in _test."
echo "Private files are ignored by Git and were not printed."
