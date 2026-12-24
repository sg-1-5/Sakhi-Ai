# Sprint 7C — Production preparation (not deployment approval)

## Defaults and checks

The API defaults to the deterministic mock provider. Optional Ollama configuration requires explicit loopback URL, local model name, bounded context/output/timeouts, and it is not enabled unless `SAKHI_AI_PROVIDER=ollama`. `/health` is liveness; `/readyz` reports the selected mock/configured mode without claiming provider health. Inference has per-request duration/call/token/cost budgets. Production deployment must add environment-specific secret/key configuration and cross-process replay storage before accepting signed traffic.

## Reproducibility and operations

Use Python 3.12 and install `requirements-dev.txt`; runtime dependencies are in `requirements.txt`, optional local embeddings in `requirements-embeddings.txt`. Pinning is partial: LangChain components are exact-pinned, other ranges are not lockfile reproducibility. Run Ruff and pytest from `ai-service/`. Logs and provider failures must not include prompt bodies, health records, tokens, keys or raw exception details. Existing exception paths use fixed error codes; deployment logging/trace exporters still require operator review.

## Runbook

1. Validate `ProviderSettings.from_env()` before service startup; leave `SAKHI_AI_PROVIDER` unset for mock mode.
2. Check `/health` for process liveness and `/readyz` for configuration readiness.
3. Confirm local synthetic chat and evaluation only. Never set a real backend delegation verifier until shared token/key and consent contracts are approved.
4. On provider failure, return the existing safe fallback, inspect sanitized counters, and disable the optional provider by reverting to mock configuration.
5. Roll back by restoring the prior image/config and draining in-flight work. Do not enable database, messaging or persistent memory paths.

## Security and limitations

Before production, require joint review of service delegation, key rotation/storage, durable replay protection, purpose-specific consent, deletion/withdrawal, account isolation, observation contracts, scheduler/outbox idempotency, rate limits, audit policy, retention and deployment topology. Clinical behavior remains provisional and disabled for real users pending qualified review. No diagnostic, prescribing, fertility or contraceptive claims. No deployment is performed by this milestone.

## MVP demonstration

From `ai-service/`, run `python demonstrate_conversational_memory.py`; run `python -c 'from app.cycle_evaluation import evaluate_chronologically; print(evaluate_chronologically())'`; then run `python -m pytest -q -p no:cacheprovider` and `python -m ruff check .`. All examples use synthetic inputs and local-only paths.
