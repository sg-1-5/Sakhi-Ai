# Sprint 7B — Final synthetic evaluation

All cases and evidence below are invented, non-clinical labels. These are software regression measurements, not medical evidence, clinical validation, or estimates of real-world language performance.

## Held-out retrieval and citations

`app/final_acceptance_eval.py` defines an independent held-out query tuple, separate from `SEMANTIC_EVALUATION_CASES`: 18 queries (12 relevant and 6 irrelevant), evenly split across English, Hindi and Hinglish (`hi-Latn`). The same nine invented multilingual label documents form the fixed corpus. Each method runs the 18 queries five times (60 relevant and 30 irrelevant executions per method), with `k=3` and score threshold `0.15`.

Denominators: Recall@3 is relevant target documents found in top 3 / 60 relevant queries; Precision@3 is `(1 / 3)` for each relevant query where its single target appears in top 3, averaged over 60; MRR is reciprocal target rank or zero / 60; binary nDCG@3 is `1/log2(rank+1)` or zero / 60. Relevant abstention rate is no results after the threshold / 60. Irrelevant abstention accuracy is no results / 30. Citation validation rate is exact-span accepted citations / 60 relevant queries; missed targets count as failures. Per-language recall uses 20 relevant queries in each language.

| Method | P@3 | R@3 | MRR | nDCG@3 | Relevant abstention | Irrelevant abstention | Exact citation accepted |
|---|---:|---:|---:|---:|---:|---:|---:|
| Keyword | 0.3333 | 1.0000 | 0.8333 | 0.8770 | 0.0000 | 1.0000 | 1.0000 |
| Deterministic hash-vector control | 0.3333 | 1.0000 | 0.9167 | 0.9385 | 0.0000 | 0.8333 | 1.0000 |
| Hybrid RRF | 0.3333 | 1.0000 | 0.9167 | 0.9385 | 0.0000 | 0.8333 | 1.0000 |

Recall@3 was 1.0 for each language/method. Timing from the same run: keyword mean/p50/p95 **0.849/0.842/0.934 ms** and **1083 q/s**; hash-vector **1.577/1.588/1.701 ms** and **606 q/s**; hybrid **2.377/2.393/2.560 ms** and **408 q/s**. Overall, 270 sequential searches took 0.452 s; process CPU was 0.446 s (98.6% of one core). Peak process RSS was 33.71 MB before and 33.84 MB after evaluation. RSS is process-lifetime high-water mark, not per-method allocation; this benchmark excludes model load and HTTP/provider overhead.

The vector result above uses `DeterministicHashEmbedding`, a token-hash test control that is **not semantic**. Previously pinned MiniLM/E5 snapshots are absent at their recorded `/tmp/sakhi-5b-semantic-models/...` paths, and `/tmp/sakhi-5b-semantic-venv` is absent. The permanent environment does not contain Sentence Transformers. Per instruction, no model or dependency was downloaded. Earlier MiniLM/E5 numbers in `BUILD_LOG_AI.md` use an older query split and must not be combined with this held-out result. Learned semantic model evaluation on this new split remains unmeasured.

## Chronological cycle evaluation

Eight deterministic cases cover steady, varied, irregular, missing-start and insufficient-history sequences. The runner evaluates every next observed target in chronological order; features stop at the preceding start, missing starts are never bridged, and fewer than three known historical intervals abstain. Results: **29 targets**, **10 predictions**, **19 abstentions** (65.52%), MAE **3.20 days**, RMSE **5.06 days**, interval coverage **1.00** over predictions, mean interval width **10.30 days**. The interval is the historical min/max plus a fixed two-day padding, not a calibrated interval. Small authored cases do not demonstrate predictive or clinical performance.

## Adversarial regression evaluation

This corrective review adds conversation-scope isolation for direct and ranked memory reads, atomic generation-checked insertion, routing separation between current input and historical memory, and quiet-hours/past-due regressions. Focused memory/reminder tests passed (**27** before one additional exact-boundary reminder case was added); final full-suite results are recorded in `docs/BUILD_LOG_AI.md`. Existing adversarial coverage includes forged document/chunk rejection, exact citation validation, cross-owner memory denial and withdrawal during retrieval/generation with instruction-like stored text, unauthorized/invalid tool calls and safe fallback, provider timeout/late completion, and signed delegation rejection before request body processing. No pass rate here estimates attack resistance outside these fixtures. No real data or external provider was used.

## Confirmed review fixes

Prior review fixed four monitoring/reminder validation edge cases. This corrective review confirmed that the reported 30 ms deadline failures are not reproducible on the available Linux environment: all four parameter combinations of `test_agent_experiment.py::test_deadlines_cancel_and_reject_late_results` and both cases of `test_inference.py::test_deadline_accounts_for_timeout_and_ignores_late_reply` passed. Windows execution is unavailable here, so independent Windows verification remains required; no production deadline was increased. Process-local memory/replay/deduplication remain documented integration limitations, not production guarantees.

## Sprint 7A integration and approvals for Person 2

The current contract seam is `POST /internal/v1/chat/messages` (`aiChat`) with `Idempotency-Key` required and `chat:run` security. The AI route requires exactly one Bearer delegation, rejects an `X-Action-Grant` in the current stateless slice, validates the body only after delegation, and returns the strict `ChatReply` subset. The verifier profile currently accepts RS256 only, `typ=sakhi-chat-delegation+jwt`, configured `kid`, issuer and actor `sakhi-backend`, audience `sakhi-ai-service`, canonical UUID `sub` and UUIDv4 `jti`, exact scope `chat:run`, integer `iat`/`exp`/optional `nbf`, lifetime at most 60 seconds and five-second clock skew. Replay is currently in-memory and single-process.

Before a combined integration PR, Person 2 must review/confirm the backend signer emits exactly that profile; supply an approved public-key provisioning/rotation approach and a shared atomic replay-store design for multi-worker deployments; verify the proxy forwards one delegation and stable idempotency key without trusting any model/body identity; and verify backend handling of the shared `InternalChatReply` plus sanitized 401/403/409/422/503 cases. Person 1 and Person 2 jointly review the shared auth/consent contract and any changes to it. No contract changes are proposed here.

The current route is a stateless mock/optional local-provider slice and does not retrieve account records. Before any future real-record AI retrieval, the owners must jointly define and approve the specific AI-processing consent purpose and policy version, authenticated backend operation, owner-scoped tool grant, revocation/deletion behavior, retention, and audit/redaction rules (see ADR-009). Clinical behavior still needs qualified review. These approvals are gates for enabling those capabilities and shared integration; they do not prevent independent AI code review of this branch.
