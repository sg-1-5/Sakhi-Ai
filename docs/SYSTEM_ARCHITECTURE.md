# System architecture

Phase 0 provides a Next.js App Router shell and two independently runnable FastAPI processes. The diagram shows the intended system. Browser traffic goes through a same-origin deployment route for the backend. The application backend handles account identity and canonical records. The AI service receives a constrained delegation and reads or writes records via allowlisted backend APIs.

```mermaid
flowchart LR
  U[Browser] --> F[Next.js]
  F --> B[Application FastAPI]
  B --> P[(Platform PostgreSQL schema)]
  B --> A[AI FastAPI]
  A --> B
  A --> M[(AI PostgreSQL schema and pgvector)]
  A --> L[Optional approved model provider]
  B --> Q[Redis queue]
  Q --> W[Celery worker]
  W --> B
```

## Service communication

```mermaid
sequenceDiagram
  participant Browser
  participant App as Application API
  participant AI as AI service
  Browser->>App: Same-origin session and write CSRF proof
  App->>App: Resolve account and authorize operation
  App->>AI: Scoped signed delegation and idempotency key
  AI->>AI: Verify issuer, audience, scope and subject
  opt Approved canonical tool action
    AI->>App: Narrow tool request with bound grant
    App->>App: Recheck ownership, permission and grant
    App-->>AI: Minimal result
  end
  AI-->>App: Typed result
  App-->>Browser: Account-scoped response
```

PostgreSQL can share one local server with independent migration and runtime roles for the platform and AI schemas. A shared instance reduces setup overhead and creates a shared availability boundary. Redis and Celery enter with notifications. No orchestration packages, data services, providers or UI component kit are needed for liveness. Use versioned adapters and mocks to keep the services independently developable. See [decisions](DECISIONS.md) and [integration](INTEGRATION_PLAN.md).
