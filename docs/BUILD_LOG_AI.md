# AI build log

## Phase 0 · 2026-12-10

Repository inspection found a heading-only README and no AI implementation. Added the FastAPI liveness service, a typed response and an ASGI smoke test. AI diagrams and the Phase 1 prompt describe the future workflow. Product-contract examples are synthetic. There is no provider client, graph, storage, retrieval or clinical policy implementation.

| Command | Outcome |
| --- | --- |
| `python3.12 -m venv /tmp/sakhi-phase0-venv` and `python -m pip install -r backend/requirements-dev.txt` using that environment | Installed Python test dependencies after using approved package-index access. Both services use identical Phase 0 requirements. |
| `python -m ruff check .` from `ai-service/` | Passed. |
| `python -m pytest -q` from `ai-service/` | 1 passed with HTTPX ASGI transport. The original blocking test client stalled, so the smoke test now sends the request on one event loop. |
| `python3 -m unittest discover -s contracts -v` | 2 passed, including the internal synthetic reply and proposed-action fixture. |

Next authorized phase starts with typed mock chat and delegation validation, as defined in the [AI implementation prompt](phases/PHASE_01_AI.md).
