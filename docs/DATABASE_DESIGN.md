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

### Sprint 2E observation migration plan (contract ratified; migration not implemented)

The [Sprint 2E observation decisions](OBSERVATION_RATIFICATION_PROPOSAL.md) are jointly approved
for the shared contract. This section is a migration plan, not an implemented schema. No
observation table or migration is added in the contract-only PR.

Create separate `symptom_observations` and `bleeding_observations` tables after the migration review. Each needs a UUID primary key, non-null `account_id`, local `date`, IANA `timezone`, server-owned `source`, positive `revision`, and UTC audit timestamps. Symptom kind and nullable severity (0–10) stay distinct. Bleeding flow, nullable overflow, nullable leakage and product counts, product type, offset-bearing window start instant, positive elapsed duration and `window_complete` stay separate. Database checks should enforce ranges, a reported bleeding measure, and all three anchored-window fields with `window_complete=true` for leakage counts, product-change counts and overflow. Never convert missing values to zero or false.

Allow multiple observations on one local date. Index `(account_id, date DESC, id DESC)` for owner-scoped lists; a window-start index needs a measured query-plan reason before addition. An optional `period_id` must reference a period owned by the same account. A composite foreign key needs a matching unique `(account_id, id)` key on `periods`. On period deletion, clear **only `period_id`**; never null or change `account_id`, and never cascade-delete observations. Implement and test this behavior explicitly, including loaded and unloaded ORM relationships. The precise historical-link retention rule still needs joint approval.

Give the restricted runtime role explicit grants for new tables and no schema ownership or consent-history mutation rights. An account-erasure path remains separately authorized. An observation mutation and its minimal idempotency receipt must commit or roll back together. A receipt keeps only keyed request fingerprint, minimal outcome/resource/revision metadata and UTC recorded/expiry timestamps; no health response snapshots or free-text notes. Expiry is exactly 604800 seconds after the trusted server UTC timestamp sampled at the end of mutation processing immediately before atomic commit; commit latency can shorten the post-commit replay window. Deletion and stale-resource replay must follow ADR-010 without exposing old health values. Separate policies are still needed for any future notes and wider retention/erasure.

Store audit timestamps in UTC. Derive cycle length as days between consecutive observed start dates and bleed duration as end minus start plus one. Unknown endpoints yield unknown durations. Corrections invalidate dependent predictions, reports or memories. PostgreSQL roles, separate migration revisions, TLS outside isolated local development, and account-scoped queries are required before introducing persistence.


### Sprint 2F implemented persistence ? 2026-12-24

Revision `20261224_05` implements `symptom_observations`, `bleeding_observations` and `observation_receipts` with the owner-scoped constraints and indexes above. The optional composite `(account_id, period_id)` foreign keys point to `(account_id, id)` on `periods` and use PostgreSQL `ON DELETE SET NULL (period_id)`. Deleting a period keeps the observation and account owner. The runtime role receives explicit table grants; the receipt table allows SELECT, INSERT and DELETE, but not UPDATE or TRUNCATE. The migration was exercised from empty schema, downgraded to `20261212_04` and reapplied on an isolated `_test` database.

Receipt replay expires after exactly 604800 seconds. Ordinary mutations remove an expired row when that specific key is reused. To bound physical retention of dormant keys, operations must run `python -m app.observation_retention` daily with restricted runtime database credentials. It deletes expired receipts in batches of at most 500 and does not emit keys, record IDs or health values. Until that job is scheduled, inactive expired rows can remain; this is a deployment gate. Existing authentication and period idempotency tables follow their older retention design and are not changed by this observation migration.


### Legacy product-count remediation

Revision `20261224_06` adds the named-product check as PostgreSQL `NOT VALID`: existing observations are preserved without inventing a product or dropping a count. PostgreSQL enforces the check on every new or updated row, so a legacy invalid observation cannot be corrected through an unrelated update until its product/count ambiguity is resolved. Authorized operators must inventory affected rows privately using `product_change_count IS NOT NULL AND product_type IS NULL`, protect identifiers and health values, and obtain both developers' approval of any data or product-policy change before remediation. Do not silently delete or rewrite observations. Once approved remediation is complete, an authorized migration role can run `ALTER TABLE bleeding_observations VALIDATE CONSTRAINT ck_bleeding_named_product_count` during a planned operation; validation fails until every legacy row complies. The constraint remains unvalidated even on fresh installs until that explicit validation.
