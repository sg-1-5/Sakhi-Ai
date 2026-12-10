# Team responsibilities

| Owner | Scope |
| --- | --- |
| Developer 1 | `ai-service/`, agent routing, LLM abstraction, extraction, tools, checkpointing and memory, medical RAG, AI safety implementation, fine-tuning and AI evaluation |
| Developer 2 | `backend/`, `frontend/`, platform infrastructure, accounts and authorization, canonical storage, cycle and symptom features, ML, background jobs, notifications and reports |
| Both | `contracts/`, integration, privacy, medical safety policy, architecture, release readiness, documentation and cross-review |

Use the versioned mocks when the other component is pending. An owning developer reviews changes to their module. Both developers review changes to shared security boundaries and contracts. The AI service may use a scoped HTTP client for platform operations. Developer 2 owns the endpoints and their authorization. Qualified clinicians approve decision rules and urgent copy before any real-world use.
