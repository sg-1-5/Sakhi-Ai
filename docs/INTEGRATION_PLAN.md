# Integration plan

1. Both developers agree on the Phase 1 contract subset and review compatibility changes in shared PRs. Use JSON fixtures as data in test transports or frontend development adapters without mounting public synthetic auth bypasses.
2. Developer 1 implements signed delegation verification and a stateless synthetic chat adapter against a fake signer/transport. Developer 2 independently tests backend proxy handling with a fake AI transport and accounts/cycles using a local migrated PostgreSQL database.
3. Connect sandbox services and run a signed synthetic chat request. Verify malformed tokens, wrong audience, expired tokens and mismatched identity fail. Independently verify record writes, owner isolation and idempotency against PostgreSQL.
4. Add cross-service tests for confirmed agent writes in Phase 2, for revocation/deletion in Phase 3 and for retrieval/monitoring later. Check version compatibility and dependency-down behavior before each integration PR.

## Background monitoring

```mermaid
flowchart LR
  S[Scheduler using user timezone] --> C{Current consent and quiet time}
  C -->|Blocked| X[Skip or defer]
  C -->|Allowed| O[Read observed history and estimate]
  O --> D{Eligible check-in or follow-up}
  D -->|No| X
  D -->|Yes| Q[Insert unique occurrence and outbox job]
  Q --> W[Worker rechecks consent and authorization]
  W -->|Eligible| N[Discreet delivery]
  W -->|Revoked| X
  N --> A[Record sanitized delivery status]
```

Store scheduling intent as a local clock, IANA zone and next UTC instant. Specify DST folds and gaps before implementation. Use a stable occurrence key for reruns, bounded retry, duplicate-safe delivery behavior where supported and no retry after revocation. A due prediction without a logged start is a check-in for confirmation. Event classification uses received observations only.
