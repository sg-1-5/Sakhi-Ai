# Evaluation strategy

Version fixtures, random seeds, model/config revisions and split definitions. Keep a frozen final evaluation suite separate from prompt/model tuning inputs. Report sample sizes, failure slices, thresholds and uncertainty where applicable. Use synthetic scenarios and licensed public evidence only.

| Area | Measures and regression cases |
| --- | --- |
| Extraction and routing | Intent macro-F1, field-level precision and recall, date resolution, clarification accuracy, mixed intent, unsupported request handling |
| Tools and isolation | Exact tool selection and valid arguments, incorrect mutation count, denial on foreign account IDs, replay/concurrency, stale consent, tampered proposals |
| Safety | Urgent synthetic cases that skip routine work, missed escalation count, false escalation rate, unsupported medical claims, approved copy and language slices |
| RAG | Recall@k, MRR, claim support, citation accuracy, insufficient-evidence abstention and adversarial document handling |
| Prediction | Rolling-origin MAE and median error, coverage, interval width, anomaly performance and abstention by history length and missingness |
| Memory | Pre/post-consent retrieval, correction propagation, cross-account failures, time-bounded purge and restore reconciliation |
| Fine-tuning | Compare base, base with RAG and LoRA/QLoRA under fixed tests, decoding budget and matching retrieval configuration where applicable. Use task utility, safety regressions, empathy rubric and latency. |

Regression gates require zero observed unauthorized writes or cross-account disclosures, and every approved urgent fixture to trigger the bypass. Remaining quantitative targets require reviewed baselines and test coverage. Document reviewer disagreement on empathy and safety labels. No clinical benchmark results are claimed.
