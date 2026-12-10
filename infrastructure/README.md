# Infrastructure

The root Compose file runs the three Phase 0 applications on loopback. Each runs independently. PostgreSQL, pgvector, Redis and Celery enter when a feature needs them. Add platform-owned deployment assets here as approved. Compose has no persistent services or configured providers.
