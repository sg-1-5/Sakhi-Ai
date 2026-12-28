# Local private service integration

This setup is for synthetic development data only. Use a disposable PostgreSQL
database whose name ends in `_test`. The private listener is on an internal
Compose network, has no host port mapping, and is not reachable through the
public backend or frontend services.

## Create local credentials

Start from a local `.env` copied from `.env.example`. Set unique, URI-safe
PostgreSQL passwords and a local `AUTH_SECRET_KEY`. Set `POSTGRES_DB` to a
disposable name ending in `_test`, for example `sakhi_private_test`, and keep
`ENVIRONMENT=development`.

Run once from the repository root:

```sh
scripts/setup-local-private-integration.sh
```

The script creates a 30-day private CA, a backend server certificate with
`backend-private` DNS SAN, AI client certificates, a deliberately untrusted
client certificate for negative testing, and a local RS256 delegation key
pair. It writes random scoped service credentials and an isolated PostgreSQL
replay password to `.env.private-integration`. Private keys and that env file
are ignored by Git. The AI container receives only the public delegation key;
the delegation private key is not mounted into either service.

## Start the isolated services

Provision the restricted AI replay role once for the selected local database.
The administrative credential is used only by this short-lived bootstrap
container. The Alembic migration grants that role access only to the replay
reservation table.

```sh
docker compose --env-file .env --env-file .env.private-integration \
  -f docker-compose.yml -f docker-compose.private.yml \
  --profile integration run --rm ai-replay-role

docker compose --env-file .env --env-file .env.private-integration \
  -f docker-compose.yml -f docker-compose.private.yml \
  --profile migrations run --rm backend-migrate

docker compose --env-file .env --env-file .env.private-integration \
  -f docker-compose.yml -f docker-compose.private.yml \
  up --build --wait
```

The private listener runs Uvicorn with certificate verification required and
proxy-header handling disabled. Its ASGI wrapper sets trusted
`sakhi.mtls_verified` metadata only when Uvicorn reports an HTTPS transport.
No request header can set or override that value. The public backend continues
to run `app.main:app` without the private app mounted.

## Verify actual HTTPS client authentication

Run the AI-side probe inside the configured AI container:

```sh
docker compose --env-file .env --env-file .env.private-integration \
  -f docker-compose.yml -f docker-compose.private.yml \
  exec ai-service python -m scripts.verify_private_mtls
```

The probe uses the AI service's configured `BackendServiceClient` and verifies
that a valid client certificate plus the `authorization:lease` service token
reaches the protected transport check. It expects a wrong service token to get
HTTP 403, and expects both a missing certificate and a certificate from an
untrusted CA to fail during the TLS handshake. It also sends plaintext with
forged forwarded/client-certificate headers and expects the TLS listener to
reject it.

To verify the listener is not published on the host, inspect:

```sh
docker compose --env-file .env --env-file .env.private-integration \
  -f docker-compose.yml -f docker-compose.private.yml ps
```

`backend-private` must have no host port mapping. Do not add a `ports` entry to
that service. The internal AI routes still require both verified mTLS and
their separate scoped bearer token, and all existing authorization and
synthetic-mode checks remain active.

## If Docker access is unavailable

The environment must permit access to the Docker daemon before network checks
can run. A command such as `docker info` must return the server version. After
access is restored, run the role provisioning, migration, Compose startup, and
AI-side probe commands above. `docker compose config` alone checks YAML and
interpolation; it does not prove an HTTPS handshake.
