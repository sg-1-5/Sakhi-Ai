# Task board

| ID | Owner | State | Deliverable |
| --- | --- | --- | --- |
| F0-AI | Developer 1 | Delivered | FastAPI liveness, smoke test, architecture and evaluation designs |
| F0-P | Developer 2 | Delivered | Backend and frontend scaffold, liveness, Compose and CI |
| F0-S | Both | Delivered | Requirements, contracts, mocks, roadmap, security design and next-phase prompts |
| P1-S | Both | Awaiting authorization | Ratify Phase 1 operation subset, trusted token claims and key handling. Replace CODEOWNERS handles and establish `develop` with explicit remote approval. |
| P1-A1 | Developer 1 | Awaiting authorization | Strict AI chat request/reply DTOs and deterministic fake adapter |
| P1-A2 | Developer 1 | Awaiting authorization | Verify service delegation and scope, add fail-closed tests, timeout and dependency-error mapping |
| P1-A3 | Developer 1 | Awaiting authorization | Document how platform tests can inject mocks and how AI can test with a fake signer |
| P1-P1 | Developer 2 | Delivered; local PostgreSQL verification passed | Local PostgreSQL, SQLAlchemy/Alembic and initial schema with runtime permissions |
| P1-P2 | Developer 2 | Awaiting authorization | Accounts, sessions, profile/consent and cycle write/history endpoints |
| P1-P3 | Developer 2 | Awaiting authorization | Next.js account/cycle UI, backend AI proxy and fake AI transport |
| P1-P4 | Developer 2 | Awaiting authorization | PostgreSQL migration and concurrent write tests, account isolation, frontend verification |
| P1-I | Both | Awaiting authorization | Signed synthetic chat smoke test and shared contract reconciliation |

Phase 1 exact tasks, dependencies and gates are in the [AI prompt](phases/PHASE_01_AI.md) and [platform prompt](phases/PHASE_01_PLATFORM.md).
