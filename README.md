# Sakhi AI

**Your Intelligent Companion for Menstrual Health and Everyday Comfort.**

Sakhi AI is a privacy-first educational research prototype for adults. The project explores conversational tracking, personal cycle forecasts with uncertainty, consent-based memory, and grounded menstrual health education. Phase 0 runs a landing page and two independent liveness endpoints. Product APIs are draft contracts with synthetic fixtures.

## Run locally

Use Python 3.12, Node.js 22 and npm. For containers, install Docker and Compose v2 or later and make sure your account can access the Docker daemon.

```sh
cp .env.example .env
docker compose up --build --wait
docker compose --profile migrations run --rm backend-migrate
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8001/health
```

Open http://127.0.0.1:3000, then use `docker compose down` when finished. Port overrides in `.env` apply to Compose host mappings. Both Python containers listen on port 8000 internally.

For persistence, set non-empty local-only PostgreSQL credentials in `.env` from the blank fields in `.env.example`. Compose constructs database URLs from these values, so local Compose passwords must use URI-safe characters (`A-Z`, `a-z`, `0-9`, `.`, `_`, `-`, `~`); deployment URLs must percent-encode reserved password characters. The PostgreSQL service has no host port mapping. Start it with Compose, then run the migration profile explicitly; application startup deliberately never performs schema changes. Use a disposable database ending in `_test` with `TEST_DATABASE_MIGRATION_URL`, `TEST_DATABASE_URL` and `TEST_DATABASE_RUNTIME_ROLE` to run database integration tests.

To run without Docker, start one command block per terminal from the repository root.

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8000
```

```sh
cd ai-service
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8001
```

```sh
cd frontend
export NEXT_TELEMETRY_DISABLED=1
npm ci
npm run dev -- --hostname 127.0.0.1
```

## Checks

Run `.venv/bin/python -m ruff check .` and `.venv/bin/python -m pytest -q` from each Python service directory. Run `npm run lint` and `npm run build` from `frontend/`. Install `contracts/requirements-dev.txt` in your test environment, then run `python3 -m unittest discover -s contracts -v` and `docker compose config --quiet` from the root. The two Python services use independent import roots, so run their suites separately.

## Project map

| Directory | Responsibility |
| --- | --- |
| `ai-service/` | AI API and future orchestration, memory, medical RAG and AI evaluation |
| `backend/` | Platform API and future accounts, canonical records, predictions and scheduling |
| `frontend/` | Next.js interface |
| `contracts/v1/` | Versioned API draft and synthetic mocks |
| `data/synthetic/` | Synthetic data policy |
| `infrastructure/`, `.github/` | Development infrastructure, CI and ownership |
| `docs/` | Requirements, architecture, policies and implementation prompts |

Start with the [requirements](docs/PRODUCT_REQUIREMENTS.md), [architecture](docs/SYSTEM_ARCHITECTURE.md), [contracts](docs/API_CONTRACTS.md) and [roadmap](docs/DEVELOPMENT_ROADMAP.md). See [contributing](CONTRIBUTING.md), [security](SECURITY.md) and the [AI](docs/phases/PHASE_01_AI.md) and [platform](docs/phases/PHASE_01_PLATFORM.md) implementation prompts.
