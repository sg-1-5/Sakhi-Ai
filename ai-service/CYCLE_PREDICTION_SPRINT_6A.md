# Sprint 6A — Synthetic cycle baseline

The existing `cycle_analytics.py` remains the deterministic baseline: it reports observed interval statistics and an explicitly uncalibrated median window only with at least three clean historical intervals. `cycle_evaluation.py` adds a reproducible invented-date set and chronological one-step evaluation. Each prediction uses only earlier intervals; the target interval is held out. Metrics include MAE, RMSE, empirical range coverage and abstention rate.

The current synthetic dataset is intentionally tiny and regular. A lightweight ML comparison is not justified: it cannot provide meaningful independent evidence at this sample size. No clinical, fertility or contraceptive interpretation is supported. Missing starts, incomplete observations and irregular history remain unknown or abstain according to the baseline rules.

Run from `ai-service/`: `python -c 'from app.cycle_evaluation import evaluate_chronologically; print(evaluate_chronologically())'`.
