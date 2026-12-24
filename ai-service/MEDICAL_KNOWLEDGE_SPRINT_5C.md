# Sprint 5C: governed medical knowledge (infrastructure only)

## Scope

This sprint adds typed source/document lifecycle metadata, hash-bound approval, an injectable trusted clock, expiry/withdrawal/supersession states, and dynamic eligibility checks for retrieval and context assembly. It extends the in-memory Sprint 5A/5B RAG path. It does not add a persistent index, clinical content, model serving, live chat, or real-user capability.

`MedicalSourceRegistry` is an in-process lifecycle authority. Deployment must supply it from a reviewed, access-controlled source of governance records. `GovernedDocument.state=approved` is not an approval workflow or identity proof by itself. An approved version requires separate reuse evidence, qualified-review provenance and scope, expiry, and exact normalized content hash. The existing `SourceApprovalRegistry` remains the ingestion gate for backward-compatible RAG fixtures; the optional lifecycle registry adds live state checks to the index and tool. Unapproved or absent records fail closed when a governed index is constructed.

## Candidate catalog

`app.medical_knowledge.METADATA_CANDIDATE_CATALOG` stores URLs/topics/rights notes only. No articles were fetched into fixtures or indexed. URLs checked on 2026-12-23 include the [WHO menstrual health fact sheet](https://www.who.int/news-room/fact-sheets/detail/menstrual-health), [NHS period problems](https://www.nhs.uk/conditions/periods/period-problems/), [MedlinePlus reuse policy](https://medlineplus.gov/about/using/usingcontent/), [NICHD menstruation](https://www.nichd.nih.gov/health/topics/menstruation), and [NHM Menstrual Hygiene Scheme](https://nhm.gov.in/images/pdf/guidelines/nrhm-guidelines/family-planning/index1.php?lang=1&level=3&lid=391&sublinkid=1021). MedlinePlus states that health-topic summaries are public domain while other content can be licensed and attribution is required. WHO says reuse terms depend on the item and its copyright notice; its general publication license cannot be assumed to cover every asset. NHS, ACOG and Indian government item-level reuse permissions were not established. The ACOG and MoHFW portal URLs are discovery candidates, not item approvals. Link existence does not confer reuse permission.

Topics cover menstrual education, cycle variability, hygiene, bleeding/leakage, cramps/discomfort, reported symptoms, and when professional help may be appropriate. Rights, attribution, translation and clinical review must be recorded per exact item and version. Candidate catalog entries are never ingestible approvals.

## Lifecycle and retrieval controls

States are candidate, pending, approved, rejected, expired, withdrawn and superseded. Approval evidence is bound to source-qualified identity, version, URL, publisher and normalized content digest. Licensing and clinical review are independent gates. Ingestion retains bounded chunks with source-qualified IDs and whole-document hashes. The eligibility callback checks lifecycle state, trusted-clock expiry, document hash, URL and publisher at retrieval; context assembly and citation validation can recheck it after a state change. Withdrawal/expiry therefore removes stale entries from query results without waiting for physical index compaction. Version replacement should register and approve the new version, then supersede the old version; no broad identity collision is allowed across sources.

No medical content has a real approval. The only “approved” registry fixture used by the offline demo is explicitly synthetic test provenance and does not represent a clinician or real approval.

## Evaluation

`evaluate_sprint5c.py` has disjoint calibration, prior held-out, and newly authored prospective evaluation sets (9 queries each) in English, Hindi and Hinglish. The threshold grid was expanded from 0–0.30 to 0–1.00 by 0.05 after inspecting calibration-only candidate scores; evaluation-only selection remains calibration-only and chose 0.95 for deterministic, MiniLM, and E5. No threshold was selected using either held-out set, and this evaluator threshold was not applied to the RAG tool default (0.15), so runtime retrieval behavior was not tuned. These are invented labels and queries. The pinned MiniLM and E5 snapshots were found outside the repository under `/tmp/sakhi-5b-semantic-models`; they were reused locally with the existing `/tmp/sakhi-5b-semantic-venv` environment. No weights or dependencies were downloaded or installed.

| Model/split | Relevant / irrelevant | P@3 | R@3 | MRR | nDCG@3 | Relevant abstention | Irrelevant abstention | Citation provenance | Mean latency ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Deterministic calibration | 6 / 3 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 1.1434 |
| Deterministic prior held-out | 6 / 3 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 1.2704 |
| Deterministic prospective | 6 / 3 | 0.2778 | 0.8333 | 0.8333 | 0.8333 | 0.1667 | 1.0000 | 0.8333 | 1.1268 |
| MiniLM calibration | 6 / 3 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 19.8194 |
| MiniLM prior held-out | 6 / 3 | 0.3333 | 1.0000 | 0.9167 | 0.9385 | 0.0000 | 1.0000 | 1.0000 | 19.9748 |
| MiniLM prospective | 6 / 3 | 0.2778 | 0.8333 | 0.7500 | 0.7718 | 0.1667 | 1.0000 | 0.8333 | 20.7593 |
| E5 calibration | 6 / 3 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 20.7720 |
| E5 prior held-out | 6 / 3 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 21.2961 |
| E5 prospective | 6 / 3 | 0.2778 | 0.8333 | 0.8333 | 0.8333 | 0.1667 | 1.0000 | 0.8333 | 21.0495 |

At the formerly used 0.30 threshold, the deterministic evaluator had 0.6667 irrelevant abstention accuracy: the Hinglish “quantum orbit telescope” case retrieved three unrelated English labels at 0.4918, 0.4839 and 0.4762. Those values arise from the RRF normalization of a result present in only one ranking (e.g. `60/(61*2) = 0.4918` under the implementation's scaling); they are not calibrated probabilities. At the same cutoff, MiniLM and E5 returned unrelated hits for all three old held-out irrelevant queries (0.0 accuracy). Raising the threshold based only on calibration removed these old-query false positives, but on the separate prospective set all models missed one of six relevant queries (R@3 0.8333 and relevant abstention 0.1667). This shows the small fixture does not support a reliable operating threshold.

Precision divides by k=3 including empty slots. Recall, MRR, nDCG and relevant abstention use six relevant cases; irrelevant abstention uses three irrelevant cases. Citation validity was checked with the strict exact-span validator; it does not measure medical entailment. The splits do not contain governance-invalid documents, so ineligible-document exclusion is exercised by lifecycle tests rather than this score table. Latency is a local small-fixture single-process observation, not a performance claim. Memory was not measured. Scores are not evidence of medical correctness, clinical safety, or useful multilingual semantic retrieval.

## Architecture, security and limitations

- Existing keyword, cosine, hybrid RRF, source-qualified document deduplication, pinned-model local-only loading, inference budgets, deadlines, urgent-first routing, application fallback, mock-provider defaults and disabled live HTTP chat remain in place.
- Model weights, network content ingestion, provider access, persistent storage, account data, diagnosis, prescriptions, contraceptive claims and conversational memory remain out of scope.
- RAG tool construction now requires an explicit source registry. The legacy exact-hash approval registry supports immutable fixture approvals; the lifecycle registry supports dynamic expiry, withdrawal and supersession. Search, context serialization, and final rendering recheck eligibility and verify serialized citation ID, text, publisher, URL, and version against the indexed chunk. Registry persistence, operator authorization, concurrent transaction semantics and atomic external index invalidation need a later storage design.
- In-flight expiry/withdrawal tests now verify that revocation after context assembly prevents dispatch, and that revocation/expiry during provider execution causes final citation validation to abstain. Provider execution cannot be recalled once dispatched; any content already sent to a provider remains in that call's context. Production use must continue to avoid external providers until a separate data and provider review.
- Prompt-injection detection remains heuristic. Exact citation spans establish provenance, not clinical entailment. No source rights or clinical approvals are claimed.
- pgvector is deferred. A future adapter should retain source-qualified keys, exact approved version/hash, transactional state changes, tombstones or filtered views, and eligibility rechecks at retrieval and context assembly. Embeddings should be local/pinned or separately privacy-reviewed.

## Interview concepts

Explain why source-qualified identity prevents collisions; why an approval binds content hash and version; why copyright permission and clinical review are separate; why eligibility must be checked after ANN retrieval; why tombstones alone need a query-time state filter; why RRF combines rankings without treating scores as calibrated probabilities; why abstention thresholds require held-out evaluation; and why synthetic retrieval metrics cannot establish clinical quality.

### Forged-chunk integrity correction · 2026-12-23

Chunk trust is now checked against the registry-owned normalized approved document body. `MedicalSourceRegistry` checks source/document/version and metadata identity, document digest, exact body slice at the declared offsets, chunk digest and derived chunk ID. `SourceApprovalRegistry` binds a candidate body's content only after its exact approved hash and metadata pass, then applies the same integrity checks to chunks. Governed index insertion rejects ineligible chunks and direct lookup rechecks eligibility; retrieval, context construction and final grounded citation validation continue to apply the registry check. Synthetic regressions cover forged text with recomputed chunk hash/ID, changed offsets, both registries, index admission, context assembly and citation validation.

#### Verification follow-up

The approved isolated environment `/tmp/sakhi-sprint5c-verify` was created with Python 3.12.13, but dependency installation could not reach the configured package index (DNS/network unavailable). No embedding model or model weights were installed or downloaded. Read-only local environments supplied pytest and Ruff for the supported checks.

| Check | Actual result |
|---|---|
| Forged-chunk governance regression: `pytest ... tests/test_medical_knowledge.py -k forged_chunk` | **2 passed**. |
| Full medical knowledge module: `pytest ... tests/test_medical_knowledge.py` | **24 passed**. |
| Full AI suite: `pytest ...` | **Blocked at collection** (exit 2): unavailable `langchain_core`, `jsonschema`, `jwt` and `cryptography` dependencies. |
| Shared contracts: `python -m unittest discover -s contracts -v` | **4 passed**. |
| Offline RAG and Sprint 5C demos | Both passed using synthetic data only. |
| Forged RAG smoke check | Passed: a rehashed/reidentified forged chunk was rejected by approval, omitted from retrieval and rejected by the final renderer. |
| Ruff lint: `ruff check .` | Passed. |
| Ruff format on the four changed Python files | Passed; all four are formatted. |
| Ruff format across the full AI service | Reports two pre-existing files to reformat: `app/history_adapter.py` and `tests/test_health.py`. |
| `pip check` in the available local test environment | No broken installed requirements found; declared AI dependencies remain incomplete because installation was network-blocked. |
| `git diff --check` | Passed. |

The requested full AI suite and collected `test_rag_tools.py` regressions remain unverified in pytest because their LangChain dependencies are unavailable. The runtime RAG forged-chunk smoke check and both offline demonstrations passed.
