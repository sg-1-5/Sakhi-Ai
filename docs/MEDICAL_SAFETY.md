# Medical safety

The following is provisional workflow design for a synthetic research environment. Qualified clinical reviewers must approve intended scope, rules, text, locales and escalation guidance before any real-world clinical decision rules are enabled. This document defines no medical thresholds.

```mermaid
flowchart TD
  I[Incoming message] --> P{Approved safety policy available}
  P -->|Unavailable| F[Static safety fallback]
  P -->|Available| R{Deterministic safety decision}
  R -->|Urgent| U[Approved immediate escalation copy]
  R -->|Ambiguous| A[Approved focused question or escalation]
  R -->|Routine| W[Routine agent workflow]
  W --> G{Output policy}
  G -->|Allowed| D[Answer with fact and estimate labels]
  G -->|Blocked| F
```

Evaluate safety before model calls, semantic retrieval or mutations. Clinically reviewed triggers control escalation. Uncertain safety inputs follow an approved fail-safe pathway. Urgent output bypasses routine chat, writes and jobs. Input screening must account for supported languages and structured observations. Validate any follow-up output independently of model routing.

Ask separately about leakage, flow, product saturation and timing when needed under the approved protocol. Leakage alone cannot establish excessive bleeding. Capture additional symptoms only when appropriate and avoid delaying urgent guidance. Never diagnose, prescribe or give contraceptive or fertility assurances. Label model estimates, personal observations and general education distinctly. Track policy version, reviewer sign-off, cases and decision rationale with synthetic test IDs. Release gates include verification of localized wording, fallback behavior and urgent routing.
