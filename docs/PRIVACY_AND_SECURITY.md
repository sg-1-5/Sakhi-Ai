# Privacy and security design

Phase 0 binds local services to loopback and handles synthetic data. The controls below are implementation requirements for later phases.

| Risk | Control |
| --- | --- |
| Account takeover | Use Argon2id password hashes and opaque session tokens stored as hashes, with rotation, expiry, server-side revocation and rate limits. Use Secure, HttpOnly, host-only cookies with SameSite=Lax, explicit Origin checks and CSRF tokens on writes. Require fresh authentication for export and deletion. |
| Cross-account reads or writes | Derive identity from verified session or delegated JWT. Include account predicates in queries and index by owner. Test mismatched resource IDs on every operation. Apply least privilege and add roles only when actually needed. |
| Service impersonation | Use asymmetric signed JWTs over TLS outside isolated development. Pin algorithms and known issuers and keys. Validate `iss`, `aud`, account `sub`, service actor, `scope`, `iat`, `exp` and `jti`. Limit lifetimes to at most 60 seconds initially and authenticate both directions with distinct trust grants. Recheck account and consent where relevant. Rotate keys through configured key IDs. |
| Prompt injection and unauthorized tools | Treat chat, memories and documents as untrusted. Tool dispatch allowlists schema and operation. Sensitive writes require a single-use grant from the backend bound to account, operation, validated payload and idempotency key. Consume the grant transactionally with the write. An authorized replay returns the recorded result without another mutation. |
| Infrastructure exposure | Encrypt transport and storage including backups. Separate database schemas, runtime roles and migration roles. Keep private routes off public ingress, use managed secrets on deployment and scope local credentials to synthetic use. |
| Logs and providers | Emit request IDs, timing and coarse outcomes only. Keep prompts, transcripts, identifiers and record data out of ordinary logs, metrics dimensions and external tracing. Disable external tracing by default. Require explicit approval before transmitting private information or using a paid provider. |
| Retention and notification exposure | Use opt-in semantic memory and notifications. Gate every job or read on current consent. Use discreet copy and avoid sensitive subject lines, push bodies and URLs. Give users correction, scoped export and deletion. |

Deletion must disable access, schedule an idempotent cross-store purge, cancel pending jobs, invalidate derivatives and expire backups under approved policy. Keep acknowledgement data minimal. Verify restore procedures reapply deletions before reopening access. Document incident response, appropriate legal review for target regions and independent privacy and safety review before release. Private health conversations are excluded from training by default.
