#!/bin/sh
set -eu

case "${AI_REPLAY_USER:-}" in
  ''|*[!A-Za-z0-9_]*|[0-9]*)
    echo "invalid AI replay role name" >&2
    exit 1
    ;;
esac
if [ "${#AI_REPLAY_USER}" -gt 63 ] || [ "${#AI_REPLAY_PASSWORD}" -lt 32 ]; then
  echo "invalid AI replay role configuration" >&2
  exit 1
fi

psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$PGUSER" --dbname "$PGDATABASE" \
  --set=ai_user="$AI_REPLAY_USER" \
  --set=ai_password="$AI_REPLAY_PASSWORD" \
  --set=database_name="$PGDATABASE" <<'SQL'
SELECT format(
    'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
    :'ai_user', :'ai_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'ai_user')
\gexec
ALTER ROLE :"ai_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'ai_password';
SELECT format('REVOKE %I FROM %I', parent.rolname, :'ai_user')
FROM pg_auth_members AS membership
JOIN pg_roles AS parent ON parent.oid = membership.roleid
WHERE membership.member = (SELECT oid FROM pg_roles WHERE rolname = :'ai_user')
\gexec
REVOKE ALL PRIVILEGES ON DATABASE :"database_name" FROM :"ai_user";
GRANT CONNECT ON DATABASE :"database_name" TO :"ai_user";
REVOKE ALL PRIVILEGES ON SCHEMA public FROM :"ai_user";
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM :"ai_user";
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM :"ai_user";
SQL
