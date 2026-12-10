# Agent architecture

Design for one LangGraph workflow with specialized nodes and typed state. Start with a fake provider in Phase 1. Model-assisted routing and extraction enter Phase 2. Keep prediction, authorization, scheduling, safety decisions and record writes deterministic.

```mermaid
flowchart TD
  I[Verified request] --> S{Deterministic intake safety}
  S -->|Urgent| E[Approved safety response]
  S -->|May need clarification| F[Focused clarification]
  S -->|Proceed| R[Supervisor intent routing]
  R --> C[Cycle tracking]
  R --> Y[Symptom tracking]
  R --> M[Memory lookup]
  R --> P[Prediction lookup]
  R --> K[Medical RAG]
  R --> G[Report generation]
  R --> O[Monitoring preferences]
  C --> T[Typed tool proposal or read]
  Y --> T
  M --> T
  P --> T
  K --> T
  G --> T
  O --> T
  T --> A{Policy and permission check}
  A -->|Authorized| X[Allowlisted tool execution]
  A -->|Confirmation needed| V[Pause for confirmation]
  A -->|Denied or unavailable| B[Safe fallback]
  X --> H{Deterministic output policy}
  H -->|Allowed| D[Typed reply]
  H -->|Blocked| B
  J[Backend scheduler] --> N[Proactive monitoring via approved policy]
```

State carries authorized subject outside model input, conversation ID, message ID, validated intent, pending proposal, allowed tool names, minimal evidence and typed safety decision. Tag facts as reported, confirmed or predicted. Validate model output with Pydantic, ignore unrecognized tool calls, and prevent model arguments from choosing subject or broadening permissions. Checkpoint only permitted fields, serialize conflicting conversation writes, and keep proposal confirmation account-bound.

Use timeouts and one bounded retry for transient reads or provider errors within a request deadline. Retry writes only through the original idempotency key. After uncertainty about a write, reconcile using the persisted operation outcome before stating that it succeeded. Report and monitoring actions remain deterministic jobs.

## Chatbot request lifecycle

```mermaid
sequenceDiagram
  participant U as Browser
  participant B as Backend
  participant A as AI workflow
  U->>B: Send message with idempotency key
  B->>A: Submit message in verified account context
  A->>A: Safety check, validate intent and stage proposal
  A-->>B: Typed proposal with exact mutation and expiry
  B->>B: Validate and register pending proposal
  B-->>U: Ask for confirmation
  U->>B: Confirm proposal with new idempotency key
  B->>B: Check proposal owner, scope, payload and expiry
  B->>A: Resume with bound authorization
  A->>B: Execute the authorized tool
  B->>B: Commit record and idempotent result
  B-->>A: Confirm committed result
  A-->>B: Typed response
  B-->>U: Acknowledge saved record
```
