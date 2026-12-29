# Sprint 6B — Deterministic monitoring experiment

`app/monitoring.py` compares synthetic recorded start intervals, completed duration and explicitly recorded symptom sets. It reports relative comparisons only, with structured codes, explanations, certainty and priority. It does not introduce medical thresholds. `None` means unavailable/unknown; empty symptom tuple means explicitly observed none. A separately classified urgent signal is returned first and suppresses routine comparisons. The process-local deduplicator is demonstration-only and is not a persistence contract.

There is no approved real observation integration. The module accepts only the `synthetic_fixture` source marker and must not be connected to backend records until observation semantics and consent are jointly approved.
