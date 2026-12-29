# Sprint 2E observation contract ratification

**Status: observation semantics jointly approved by both developers on 2026-12-24.**
The user supplied their explicit joint approval of the rules below after Person 1's
PR #23 review. This decision ratifies the shared observation contract only. It does
not authorize observation persistence, public endpoint deployment, a new AI consent
purpose, real-record AI retrieval or notification delivery.

## Approved observation rules

| Topic | Joint decision |
| --- | --- |
| Missing values | An omitted measure is unknown. Explicit `0` and `false` are observed answers; `flow: "unknown"` is an explicit answer distinct from omission. Symptom severity `0` is an observed subjective score, with no clinical threshold. |
| Window | Leakage counts, product-change counts and overflow answers require `window_start`, positive elapsed `observation_minutes` and `window_complete: true`. A reported interval may cover only part of a day if that entire interval was observed. `window_complete: false` may accompany a flow-only report but cannot support a count or overflow answer. Windows are start-inclusive and end-exclusive. |
| Leakage | Count distinct user-reported incidents within the complete window. Zero reports explicitly none. Never sum overlapping windows or infer that two reports describe distinct incidents. |
| Overflow | `true` reports at least one overflow, and `false` reports none, solely within the complete stated window. Neither answer describes an unobserved part of the day. |
| Product changes | Count actual replacement events for one named product type within the complete window. Cup/disc emptying without replacement is excluded. Mixed or unclassified use cannot yield a comparable count. The existing `other` category may be reported without a count; a count requires a named pad, tampon, cup or disc. |
| Time and order | Validate the offset-bearing start instant against the declared IANA zone at that instant and require its local start date to equal `date`. Duration is elapsed time through midnight and daylight-saving transitions. Multiple same-day observations are allowed. Only validated instants establish within-day chronology; IDs and insertion timestamps are pagination tie-breakers, not occurrence times. |
| Ownership and periods | Account identity comes from the verified session. A period link is optional, explicit and same-owner; never infer it from a date. Deleting a period preserves observations and account ownership while clearing the current `period_id`. |
| Notes | Free-text notes are excluded from the initial observation contract, records and receipts. |
| Revisions and deletion | Corrections require a strict positive integer `expected_revision`; deletions require a quoted positive integer `If-Match`. Stale revisions conflict. Owner authorization and CSRF/Origin checks apply before mutation. |
| Receipts | Commit each mutation and a minimal receipt atomically. Store keyed non-reversible request fingerprints and minimal outcome metadata, never plaintext health payloads or response snapshots. Recheck session and owner authorization on every replay. |

## Receipt lifetime and replay

Both developers approved this amendment: a receipt expires exactly **604800 seconds after a trusted server UTC timestamp sampled at the end of mutation processing, immediately before the atomic transaction commits**. Commit latency can shorten the effective post-commit replay window. During that interval, the key is scoped to the authenticated account
and exact operation/resource. Reusing it for an incompatible request returns a sanitized
`409`. An unchanged, still-owned resource may be reconstructed and returned with the
original create or correction success status. If its revision or current content has
changed, return sanitized `409`. If it was deleted, return sanitized `410` with
`error.code: "result_unavailable"`. An authorized replay of the original deletion
returns bodyless `204`. No replay reveals a previous health value or deleted link.

After expiry, the server removes the receipt and cannot recognize the old key as a
replay. Reusing it is a **new attempt**; clients must generate a fresh key for each new
operation. A repeated create after expiry can create another observation. The seven-day
deduplication window must be visible to clients and tested. Receipt identifiers and
fingerprints remain private and must not enter logs or telemetry.

## Boundaries and remaining decisions

Owner-scoped record management is separate from AI processing. AI chat, cycle-history
processing, observation processing, semantic memory and reminders still need their own
jointly approved purposes, policy versions and authorization interfaces. See the
[shared integration proposal](SHARED_INTEGRATION_DECISION_PROPOSAL.md). Retention,
export, erasure, backup handling, any future notes, and any historical period-link
retention beyond the current nullable association remain unapproved. The current
contract does not add an occurrence timestamp to date-only symptom or flow reports,
so their within-day chronology remains unknown. No clinical interpretation follows
from these observations.

Implementers must add restricted-role PostgreSQL ownership, rollback, unlink,
permission, concurrency, seven-day expiry, and replay tests before persistence or
public APIs are enabled.
