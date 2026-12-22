"""Offline retrieval benchmark; all records and labels are invented."""

from time import perf_counter

from app.medical_knowledge import (
    Citation,
    DeterministicHashEmbedding,
    GroundedAnswer,
    InMemoryKnowledgeIndex,
    ingest_document,
    validate_grounded_answer,
)
from app.rag_fixtures import RAG_EVALUATION_CASES, synthetic_documents


def evaluate():
    documents, approvals = synthetic_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(
            document, approvals, chunk_chars=240, overlap_chars=20
        )
    )
    index = InMemoryKnowledgeIndex(chunks, DeterministicHashEmbedding())
    results = {}
    for method in ("keyword_search", "vector_search"):
        p = r = reciprocal = valid = abstain_correct = relevant_abstentions = 0
        elapsed = 0.0
        for case in RAG_EVALUATION_CASES:
            started = perf_counter()
            hits = getattr(index, method)(case["query"], top_k=3)
            hits = hits if hits and hits[0].score >= 0.15 else ()
            elapsed += perf_counter() - started
            relevant = case["relevant"]
            ids = [hit.chunk.document_id for hit in hits]
            if relevant is None:
                abstain_correct += not hits
                continue
            if not hits:
                relevant_abstentions += 1
            p += sum(item == relevant for item in ids) / 3
            r += int(relevant in ids)
            reciprocal += 1 / (ids.index(relevant) + 1) if relevant in ids else 0
            if hits:
                quote = hits[0].chunk.text[: min(80, len(hits[0].chunk.text))]
                candidate = GroundedAnswer(
                    answer=quote,
                    abstained=False,
                    citations=(Citation(chunk_id=hits[0].chunk.chunk_id, quote=quote),),
                )
                try:
                    validate_grounded_answer(candidate, hits)
                except ValueError:
                    pass
                else:
                    valid += 1
        n = len(RAG_EVALUATION_CASES) - 1
        results[method] = {
            "precision_at_3": round(p / n, 4),
            "recall_at_3": round(r / n, 4),
            "mrr": round(reciprocal / n, 4),
            "citation_provenance_valid_rate": round(valid / n, 4),
            "irrelevant_abstention_correct": bool(abstain_correct),
            "relevant_query_abstentions": relevant_abstentions,
            "mean_query_latency_ms": round(
                elapsed * 1000 / len(RAG_EVALUATION_CASES), 4
            ),
            "inference_attempts": 0,
            "tokens": "not applicable",
            "simulated_external_cost_usd": 0,
            "actual_external_cost_usd": 0,
        }
    return results


if __name__ == "__main__":
    print(
        "Synthetic retrieval mechanics only; not embedding-model or medical-quality results."
    )
    for name, metrics in evaluate().items():
        print(name, metrics)
