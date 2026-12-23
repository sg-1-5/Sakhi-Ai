# Medical RAG strategy

Build a source manifest before ingesting text. Candidate material includes verified public-domain MedlinePlus health topic summaries. Verify permission per item, store policy evidence and attribution, and exclude vendor or third-party material lacking permission. Check rights again when sources change. [National Library of Medicine content use policy](https://medlineplus.gov/about/using/usingcontent/)

1. Capture canonical URL, publisher, title, license, jurisdiction, language, last reviewed date, retrieval date and content hash. Quarantine unknown licensing or stale review status.
2. Parse heading-aware sections, split with bounded overlap and retain heading, text offsets and document version. Embed with a licensed local model and store model identity plus metadata in pgvector.
3. Filter by allowlist, version, license and language. Add lexical retrieval and rank fusion if evaluation improves over vector-only results. Keep public medical material separate from private memories and remove private detail from search queries.
4. Supply bounded evidence to generation. Treat retrieved content as untrusted data. Require citations linked to specific supporting spans and abstain when retrieval cannot support the answer. Safety routing runs before RAG.
5. Compare Recall@k, MRR, citation accuracy, claim support and appropriate abstention with a fixed synthetic query set. Test stale or poisoned content, disagreement, unsupported claims and language mismatch.

Source permission, corpus review cadence, embedding model and validation thresholds remain open. No ingestion occurs in Phase 0.

## Sprint 5A foundation

`ai-service/app/medical_knowledge.py` now supplies typed provenance, exact-source approval, bounded normalization/chunking, synthetic-only in-memory keyword/vector retrieval, untrusted-evidence framing and strict citation-span validation. `app/rag_tools.py` is an opt-in registry for synthetic fixtures only; default chat remains closed and does not include this tool. The candidate source list and current limitations are documented in [`MEDICAL_RAG_SPRINT_5A.md`](../ai-service/MEDICAL_RAG_SPRINT_5A.md). No public medical content has been ingested, no source is clinically approved, and this foundation does not enable medical answers or real-user use.
