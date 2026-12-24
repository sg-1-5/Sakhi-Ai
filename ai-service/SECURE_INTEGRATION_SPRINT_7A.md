# Sprint 7A — AI-owned secure integration preparation

The current signed chat DTOs, strict delegation verifier, replay reservation and mock provider remain the integration seam. Verification is fail-closed and derives owner context only from signed claims. `create_app` receives a verifier only for isolated synthetic tests; normal startup does not enable signed delegation or real account access. Inference work uses bounded per-session budgets and deadlines, while adapters map failures to sanitized outcomes.

The shared Phase 1 operation subset, token claims/key handling, consent purpose and account retrieval are not ratified in the task board/decision record. No shared contract is changed here. Person 2 must review the adapter and mock shape, and both owners must approve shared security/consent contracts before wiring real identity or records. Existing synthetic HTTP tests are the adapter contract checks.
