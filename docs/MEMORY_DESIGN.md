# Memory design

```mermaid
flowchart LR
  U[Authorized conversation] --> S[Bounded recent context]
  U --> G{Policy and scope}
  G --> H[Canonical health API]
  G --> P[Platform preferences]
  G --> C{Semantic consent active}
  C -->|Yes| V[Subject-filtered semantic retrieval]
  C -->|No| A[Skip semantic lookup]
  U --> T{History retention permitted}
  T -->|Yes| K[Minimal checkpoint and transcript]
  H --> R[Assemble typed evidence]
  P --> R
  V --> R
  S --> R
```

Use a bounded turn buffer and request scope by default. Optional retention stores AI-owned transcripts and minimal checkpoints under an opaque subject and thread ID. Always authorize thread access before checkpoint lookup. Read structured histories through canonical APIs. Semantic memory requires active consent and user confirmation of a proposed item. Store source reference, confirmation timestamp, revision and retention expiry with each entry. Filter by subject before ranking.

Use labels for user reports, confirmed actions, preferences, assumptions, retrieved medical evidence and predictions. Source corrections invalidate derived summaries and embeddings. Revocation blocks reads and queued writes immediately through current policy checks, then triggers resumable deletion of derivatives. Export and account deletion reconcile across stores. Retention duration and backup expiry require review. Checkpoint mechanics reference [LangGraph checkpointing](https://reference.langchain.com/python/langgraph/checkpoints).
