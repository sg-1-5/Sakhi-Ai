# Sprint 2E observation contract ratification proposal

**Status: joint decision pending.** This document is a review packet, not a change to the
normative OpenAPI contract, a storage authorization, or a consent policy. The merged Sprint 2E
contract (PR #20) records draft shapes. ADR-010 still says proposal only. Person 1 approved
principles for drafting, not the product semantics below. Both developers must approve an exact
set of rules and update ADR-010 before persistence or public observation APIs are implemented.

## Existing accepted boundaries

ADR-002 assigns canonical health records and identity to the platform backend. ADR-003 accepts
local SQL observation dates interpreted with an IANA timezone, UTC audit timestamps, and unknown
for missing observations. The existing authentication and privacy rules derive account identity
from a verified session, require owner-scoped access, and keep real-data AI processing separate.
These accepted boundaries do not settle the meanings of bleeding counts or retention.

## Exact decisions requested from both developers

The following are **proposals**, not approved requirements. Each row must be accepted or replaced
with precise wording before ADR-010 is marked approved. No clinical threshold, hourly rate, or
inferred diagnosis is implied.

| Topic | Proposed rule to ratify | Contract or storage consequence |
| --- | --- | --- |
| Leakage count | Count distinct leakage incidents that the user explicitly reports within one anchored elapsed-time window. A second report of the same incident must not be inferred to be a new incident. Zero means the user affirmatively observed none in that window; omitted means unknown. The application does not deduplicate reports across windows. | Define the user-facing meaning of an incident; retain nullable `leakage_count`. Overlapping windows cannot be summed. |
| Overflow | `true` means the user reports at least one overflow in the stated local-date context; `false` means the user explicitly reports none in that context. An omitted field is unknown. A date-only answer makes no claim about an entire unobserved day. | Decide whether overflow also needs a required observation window. The current schema permits date-only overflow. |
| Product changes | Count user-reported replacements or changes of the named product type whose change instant falls within `[window_start, window_end)`. The product present at the start is not counted merely because it was already in use. Cup/disc emptying, reinsertion, and mixed-product changes require explicit product wording before comparison. | Keep count and product type separate and nullable. `other` may be stored but is not a compatible comparison category. Decide the meaning for cup/disc and mixed use before enabling comparisons. |
| Complete window | A count describes the whole supplied continuous interval, measured as elapsed minutes. A partial day is valid if the *reported interval itself* is completely observed. The timestamp has an explicit offset matching the named IANA zone; its local date equals `date`. The interval is start-inclusive and end-exclusive, so adjacent intervals do not overlap. | The current contract enforces an anchor and 1–1440 elapsed minutes but has no field proving completeness. Decide whether to add an explicit completeness assertion before accepting counts. |
| Incomplete window | If observation of the supplied interval is incomplete, counts remain unknown; do not store a partial count as if it covered the full interval. Flow or overflow may be reported independently without inventing a count. | Decide whether the API needs an explicit incomplete-window state and whether partial counts are ever retained as non-comparable raw reports. Do not implement either behavior by assumption. |
| Same-day order | Multiple records on the same local date are valid. An ID is a pagination tie-breaker, not occurrence time. Order bleeding records by validated window start when supplied; records without a start have unknown within-day order. Symptom records have no within-day occurrence order. | Keep deterministic list pagination. Do not infer chronology or score trends from IDs or insertion timestamps. |
| Owner and period link | `account_id` comes only from the verified session. `period_id` is an explicit optional link to a period with the same owner; dates do not auto-link. A foreign period ID and a missing ID receive the same sanitized response. | Enforce the owner relationship in database constraints and in each read/write. No model-supplied identity grants access. |
| Period deletion | Keep the observation and its owner; clear the current `period_id` when its period is deleted. Do not infer a replacement period. | Decide whether any separate historical association is retained, and how a pre-deletion idempotent receipt treats the old link. The draft response exposes only the current nullable link. |
| Notes | Do not accept or persist free-text symptom notes until retention, export, erasure, logging and replay rules are approved. The draft OpenAPI omits `note`. | Decide whether notes will be introduced later and for how long they and backups are retained. No note belongs in an idempotency fingerprint or receipt in plaintext. |
| Idempotency privacy | Scope a key to the authenticated account and exact operation/resource. A request fingerprint must be keyed and non-reversible, with no raw health payload or note. Mutation and receipt commit together; replay rechecks authorization. | Decide the receipt lifetime, at-rest protection, and whether exact replay after correction/deletion may expose prior health values or a removed period link. The current exact-body replay convention and deletion privacy cannot be reconciled by schema alone. |

## Unchanged privacy and authorization boundary

Public record management concerns only the authenticated user's canonical records. It does not
grant AI access. Real-data AI retrieval or processing needs a separately approved purpose-specific
consent policy, verified delegation, and an applicable internal tool grant. No new consent purpose,
direct AI database access, or external disclosure is approved by this proposal.

## Contract changes after ratification

The existing OpenAPI draft already represents nullable severity and measures, anchored count
windows, optional period links, revision fields, account-scoped pagination, no-store responses,
and the removal of notes. It does **not** represent an explicit completeness assertion, an
overflow observation context, product-specific count definitions, receipt lifetime, or historical
link handling. Update those schemas, descriptions and synthetic fixtures only after the exact
rules above are jointly settled. Add contract regressions for each accepted rule; then write
PostgreSQL ownership, constraint, deletion, rollback, permission and migration tests before API
implementation. Until then, the draft must not be described as ratified.
