# Sprint 5A · Privacy-aware RAG and knowledge base foundation

This is an offline engineering experiment, not a medical answer service. Only invented retrieval labels are indexed. No public source text was downloaded or copied, and no user record can enter the index through the provided schema or optional tool.

## Source and knowledge organization

The proposed catalog below is a discovery list, not source approval. URLs were checked on 2026-12-23. Rights vary by item and must be verified again before each ingestion. `APPROVED` clinical status requires named qualified review evidence; the implementation does not infer it from publisher or license. The taxonomy contains menstrual cycles, irregular periods, bleeding, leakage, cramps, menstrual hygiene, PMS, PCOS awareness and general wellness.

| Source | Candidate material | Reuse gate |
| --- | --- | --- |
| NHS | [Periods](https://www.nhs.uk/conditions/periods/) | Verify page terms and permission before copying. |
| MedlinePlus / NLM | [Content use policy](https://medlineplus.gov/about/using/usingcontent/) and health topic summaries | Some health topic summaries are public domain and require attribution; other items are copyrighted/licensed. Check every item. |
| NIH / NICHD | [Menstruation and menstrual problems](https://www.nichd.nih.gov/health/topics/menstruation) | Check item-level status and attribution. NIH branding does not by itself establish reuse rights for all linked material. |
| WHO | [Menstrual health fact sheet](https://www.who.int/news-room/fact-sheets/detail/menstrual-health) | Verify license/permission per item. |
| ACOG | [Women’s health](https://www.acog.org/womens-health) | Treat as permission-required unless the specific page's reuse terms are verified. |
| National Health Mission, India | [Menstrual Hygiene Scheme](https://nhm.gov.in/images/pdf/guidelines/nrhm-guidelines/family-planning/index1.php?lang=1&level=3&lid=391&sublinkid=1021) | Verify document copyright, currentness and permission per item. |

The catalog is represented in `app.medical_knowledge.PROPOSED_SOURCE_CATALOG`. The source approval registry binds source IDs, exact URLs, license evidence, title, publisher, version, language, retrieval date, topic, clinical review provenance and the normalized content hash. A source registry is trusted application configuration, never user-supplied document metadata. A source cannot be marked clinically approved without review evidence and the explicit `qualified_clinician` reviewer role; this is provenance validation, not credential verification. Ingestion rejects missing approval, unverified reuse, invalid HTTPS metadata and instruction-like content. The synthetic evaluation source is explicitly a one-purpose fixture and cannot authorize real-source IDs or URLs.

## Implemented pipeline

- Strict immutable Pydantic reference-document and chunk DTOs include URL, publisher, version, license/evidence, retrieval date, language, topic and clinical review. Normalization applies Unicode NFKC, newline and whitespace cleanup. Character chunk sizes and overlap are bounded; chunk IDs are stable per document/version/content, and identical content chunks deduplicate.
- `EmbeddingProvider` has a deterministic signed feature-hash implementation for tests. It is **not** a semantic embedding model. In-memory vector search uses cosine similarity; keyword overlap is a baseline. Both use deterministic score and ID tie ordering and bounded top-k. These interfaces do not depend on LangChain, a database or pgvector.
- Context assembly has a hard character bound and fences evidence as untrusted data. Inference runs through `InferenceSession.dispatch`, preserving the caller’s shared attempt, token, cost and deadline limits. Missing input bounds fail closed where configured by the existing ledger. Structured output is strict; citations must identify retrieved chunks and exact source spans. Empty/low-scoring retrieval or malformed, unsupported output abstains.
- The optional `synthetic_rag_registry` binds an index in trusted code. The only tool argument is a bounded query; model arguments cannot choose source, account, index or permissions. A trusted final renderer emits retrieved evidence and attribution, not model-authored medical claims. It is not registered in the default HTTP workflow and does not enable signed chat.
- Retrieved text that matches a small instruction-like pattern is quarantined at ingestion. Context framing and system instructions also mark passages as untrusted. Pattern screening cannot prove arbitrary text is safe; production needs source review, stronger isolated prompt construction and adversarial evaluation.

Public education and private health records are separate by construction: `ReferenceDocument` has no account/record fields, the tool closes over an immutable public index, and no backend adapter or persistent store exists. This is defense in depth, not a production privacy certification.

## Synthetic evaluation

Run `python demonstrate_rag.py` for example output or `python evaluate_rag.py` for the benchmark from `ai-service/`. Ten invented cases cover nine topic labels and one irrelevant query. Precision@3 counts relevant document results over the three returned chunk slots; duplicate chunks from the same document can occupy slots. Recall@3 is whether the single labeled relevant document was retrieved. MRR uses its first rank. Citation metadata validity checks source URL and chunk ID shape, not clinical entailment. Retrieval-only work uses zero inference calls/tokens; its simulated external cost and actual external cost are both USD 0. Latencies are local single-process observations, not a performance claim.

| Method | Precision@3 | Recall@3 | MRR | Citation metadata valid | Irrelevant abstention | Mean query latency (ms) | Attempts / tokens | Simulated / actual external cost |
| --- | ---: | ---: | ---: | ---: | --- | ---: | --- | --- |
| Keyword | 0.3333 | 1.0000 | 1.0000 | 1.0000 | Yes; 0 relevant abstentions | 0.3612 | 0 / n/a | USD 0 / USD 0 |
| Deterministic hash vector | 0.3333 | 1.0000 | 1.0000 | 1.0000 | Yes; 0 relevant abstentions | 1.0955 | 0 / n/a | USD 0 / USD 0 |

These results measure only mechanics on the hand-authored fixture. Citation provenance validity is measured by constructing a citation to the top retrieved passage and running the strict ID/span validator; it does not measure claim entailment. They say nothing about semantic retrieval quality, medical correctness, citation entailment, production latency or real embedding models. No clinician reviewed the fixture.

## Future production work

Obtain per-item license evidence and qualified clinical review; version approvals and expiry/review dates; ingest reviewed material with section-aware parsing, language and offset preservation; evaluate sentence-transformer models with licensed model weights; compare lexical/vector/hybrid retrieval on frozen reviewed queries; then implement an isolated pgvector repository with tenant-free public knowledge and explicit data retention. Add multilingual recall, citation entailment, stale/poisoned source, prompt-injection, disagreement, abstention and urgent-route cases. Clinical reviewers must approve content, safety rules, localization and escalation text. A separately reviewed backend integration would be required before considering any private-record retrieval; no such integration is part of this sprint.

## Interview concepts

- **RAG:** retrieves source passages and supplies them as bounded context; it does not make the generator authoritative.
- **Chunking:** trades passage coherence against retrieval granularity. Overlap preserves boundary context but can produce duplicate hits, so document-aware ranking/deduplication needs evaluation.
- **Embeddings and cosine:** embeddings map text to vectors; cosine compares vector direction. The deterministic hash vectors here are intentionally lexical-like test doubles, not learned semantics.
- **Keyword baseline:** transparent lexical overlap is inexpensive and useful as a reproducible comparison; hybrid retrieval should be justified by measured gains.
- **Citation validation:** schema-valid IDs alone are insufficient. This experiment requires exact quote membership in a retrieved span; actual claim-to-source entailment still needs review and evaluation.
- **Prompt injection:** retrieved passages are untrusted data. Screening is only a heuristic; trust boundaries, constrained generation, output validation and adversarial tests remain necessary.
- **Abstention:** no sufficiently relevant evidence or invalid citations produce a bounded abstention, not a guessed answer.
- **Privacy boundary:** index only approved public sources, keep identity and private records outside retrieval queries, minimize context and avoid persistence/telemetry of user content.
