# Infrastructure

The root Compose file runs the applications on loopback and a PostgreSQL 16 development service on the internal Compose network only (no host database port). `postgres/init-roles.sh` creates distinct migration and runtime roles on first volume initialization. `backend-migrate` is an explicit profile so the running API never changes schema. PostgreSQL is local synthetic development infrastructure; pgvector, Redis and Celery remain out of scope.
