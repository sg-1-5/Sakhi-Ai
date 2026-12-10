# Sakhi AI contributor instructions

Start with [README](README.md), [task board](docs/TASK_BOARD.md), [decisions](docs/DECISIONS.md), and the relevant [Phase 1 prompt](docs/phases/). Inspect existing code and preserve working behavior. Stop at the explicitly authorized phase.

- Developer 1 owns `ai-service/` and AI design. Developer 2 owns `backend/`, `frontend/`, and platform operations. Coordinate cross-owned edits and obtain review from the other developer. Shared contracts, integration, architecture, security and safety require both developers' review.
- Branch from `develop` using `feature/ai-*` or `feature/platform-*`. Use reviewed PRs and passing CI. Never push without explicit approval, force push, fabricate history, or commit secrets or health records.
- Use synthetic data only. Keep private information out of logs, traces, fixtures, prompts pasted into issues, and training datasets. Paid services and deployment require explicit approval.
- The backend owns canonical records. Derive identity from verified auth context on every operation. Prevent model-supplied identities from influencing authorization. Use narrow validated tools, explicit consent, bounded retries and deterministic policy checks.
- Clinical behavior is provisional and disabled for real users until qualified review. Make no diagnostic, prescribing, or contraceptive claims. Missing observations stay unknown.
- Update the appropriate developer build log, contracts and decision record when applicable. Run relevant tests, record actual commands and outcomes, and document gaps. Use official references for uncertain technical behavior.
