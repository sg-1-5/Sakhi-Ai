# Database design

Logical target schema. Phase 0 creates no database, tables or migrations. Authentication and core cycle tables enter Phase 1.

```mermaid
erDiagram
  ACCOUNT ||--|| PROFILE : has
  ACCOUNT ||--o{ SESSION : owns
  ACCOUNT ||--o{ CONSENT_EVENT : grants
  ACCOUNT ||--o{ PERIOD : records
  ACCOUNT ||--o{ SYMPTOM : reports
  ACCOUNT ||--o{ BLEEDING_EVENT : reports
  ACCOUNT ||--o{ NOTIFICATION_PREF : configures
  ACCOUNT ||--o{ REPORT_JOB : requests
  ACCOUNT ||--o{ IDEMPOTENCY_RECORD : scopes
  ACCOUNT ||--o{ CONVERSATION : "maps by opaque subject"
  CONVERSATION ||--o{ MESSAGE : retains
  CONVERSATION ||--o{ CHECKPOINT : checkpoints
  ACCOUNT ||--o{ SEMANTIC_ITEM : "maps by opaque subject"
```

| Area | Constraints and indexes |
| --- | --- |
| Account and session | UUID account PK, unique normalized email, salted password hash, hashed session token, expiry and revocation. Profile stores IANA timezone and locale. |
| Period | Owner, reported start and optional inclusive end as SQL dates, IANA timezone, source and revision. Unique owner/start, no overlapping intervals and at most one open period per owner. Serialize mutations per account and enforce DB guards. |
| Symptom and bleeding | Account and local event date with timezone. Optional link to owned period. Store severity, flow, leakage and product counts separately. Preserve unknowns as null. Use owner/date indexes and composite ownership checks for links. |
| Consent and notifications | Append consent events with policy version. Check effective consent on each use. Store notification preferences per owner and kind. Future outbox has a unique occurrence key. |
| Reports and idempotency | Owner-scoped job and expiration. Store account, operation, key, payload fingerprint and outcome for replay. Keep response metadata minimal and purge on deletion. |
| AI data | AI-owned conversations, messages, checkpoints and semantic items. Scope all operations by delegated subject. Use logical references across services and track purge completion. |

Store audit timestamps in UTC. Derive cycle length as days between consecutive observed start dates and bleed duration as end minus start plus one. Unknown endpoints yield unknown durations. Corrections invalidate dependent predictions, reports or memories. PostgreSQL roles, separate migration revisions, TLS outside isolated local development, and account-scoped queries are required before introducing persistence.
