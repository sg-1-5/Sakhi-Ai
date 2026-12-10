# Platform build log

## Phase 0 · 2026-12-10

Initial `main` tracked a heading-only README. The environment had Python 3.14 by default, Python 3.12 available, Node 22, npm 10, Docker 29 and Compose v5. Chose Python 3.12 and Node 22 as shared development targets. The new runtime has a static Next.js page and two standalone FastAPI liveness routes.

| Command | Actual outcome |
| --- | --- |
| `git status --short --branch`, `git ls-files`, `git log -4 --oneline`, tool version checks | Initial repository clean with one commit. |
| `npm install --no-audit --no-fund --cache /tmp/sakhi-phase0-npm` | Generated the frontend lockfile. Docker also completed `npm ci` against it. npm reported the ESLint 9 deprecation warning. |
| `python3.12 -m venv /tmp/sakhi-phase0-venv` and venv `python -m pip install -r backend/requirements-dev.txt` | Passed after approved network access to the package index. |
| Venv `python -m ruff check .` and `python -m pytest -q` from `backend/` | Ruff clean, 1 test passed. |
| `npm run lint` from `frontend/` | Passed without lint findings. |
| `docker compose exec -T frontend npm run build` | Production build and TypeScript passed. Host sandbox retries hit a Turbopack worker-port restriction. |
| `python3 -m unittest discover -s contracts -v` | 2 passed, covering fixtures for 44 operations and shared error responses. |
| `docker compose config --quiet`, `docker compose up --build --wait --wait-timeout 120` | Configuration parsed and all three apps reached healthy. After the ASGI smoke-test change, the two Python images were rebuilt and became healthy again. |
| HTTP requests to `127.0.0.1` on 8000, 8001 and 3000 | Both health replies matched status and service. The homepage returned HTTP 200 with the expected title. |
| Workflow YAML parse, `git diff --check`, local Markdown link and whitespace checks | Passed locally. Hosted workflow execution is pending an authorized push. |

## File inventory

- Updated root `README.md`. Added `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`, `.gitignore`, `.env.example` and `docker-compose.yml`.
- Added `.github/CODEOWNERS` and `.github/workflows/ci.yml`, plus `data/synthetic/README.md` and `infrastructure/README.md`.
- In each of `backend/` and `ai-service/`, added `app/main.py`, `tests/test_health.py`, `Dockerfile`, `.dockerignore`, `requirements.txt` and `requirements-dev.txt`.
- In `frontend/`, added `app/page.tsx`, `app/layout.tsx`, `app/globals.css`, `Dockerfile`, `.dockerignore`, `package.json`, `package-lock.json`, `tsconfig.json`, `next.config.ts`, `eslint.config.mjs` and `postcss.config.mjs`.
- In `contracts/`, added `v1/openapi.json`, `v1/mocks.json`, `test_contract.py` and `requirements-dev.txt`.
- In `docs/`, added `PRODUCT_REQUIREMENTS.md`, `SYSTEM_ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `AGENT_ARCHITECTURE.md`, `MEMORY_DESIGN.md`, `API_CONTRACTS.md`, `ML_STRATEGY.md`, `RAG_STRATEGY.md`, `MEDICAL_SAFETY.md`, `PRIVACY_AND_SECURITY.md`, `EVALUATION_STRATEGY.md`, `TEAM_RESPONSIBILITIES.md`, `DEVELOPMENT_ROADMAP.md`, `TASK_BOARD.md`, `INTEGRATION_PLAN.md`, `DECISIONS.md`, both build logs and both `phases/PHASE_01_*.md` prompts.

Next phase begins with the local PostgreSQL and account/cycle slice in the [Platform implementation prompt](phases/PHASE_01_PLATFORM.md). The [decision record](DECISIONS.md) lists pending trust, retention, clinical and release choices.
