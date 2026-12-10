# Prediction and anomaly strategy

```mermaid
flowchart LR
  R[Confirmed start dates] --> V[Validate and order as of cutoff]
  V --> C[Consecutive observed intervals]
  C --> S[Chronological train, calibration and test]
  S --> B[Last interval and personal median baselines]
  B --> I[Calibrate residual intervals]
  I --> E[Evaluate error, coverage and width]
  E --> P[Versioned prediction or insufficient history]
```

Compute cycle length from consecutive confirmed start dates. Treat gaps suspected to include unobserved cycles as uncertain and run sensitivity analysis with and without those intervals. Use only data available at forecast time, including corrections known at the cutoff. Start with last interval and rolling personal median. Add a pooled statistical baseline when useful for cold start. Calibrate intervals using past out-of-sample residuals only and report empirical coverage and interval width. Abstain when data cannot support an estimate. Candidate window sizes, history requirements and coverage target need evaluation.

Use rolling-origin splits by calendar time, participant grouping for unseen-account analyses, and a held-out final sample. Fit preprocessing, imputers, hyperparameters and intervals before test evaluation. Report MAE and median absolute error in days, coverage, width, count and abstention rate by history length and missingness. Compare richer features or XGBoost only after reproducible baselines. Link symptoms to observed periods and compare repeated within-person patterns descriptively. Flag deviations with robust within-person statistics and publish false-positive and abstention rates. A passed estimate with no recorded start supports a check-in and does not establish late onset.

Use synthetic fixtures with known date ranges, variation and missing-data mechanisms. Synthetic evaluation measures behavior on those scenarios and cannot establish clinical validity.
