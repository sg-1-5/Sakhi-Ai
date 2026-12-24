"""Held-out synthetic retrieval and process measurement for final AI acceptance."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from math import log2
from statistics import mean

from app.medical_knowledge import (
    Citation,
    DeterministicHashEmbedding,
    GroundedAnswer,
    InMemoryKnowledgeIndex,
    SourceApprovalRegistry,
    ingest_document,
    validate_grounded_answer,
)
from app.semantic_fixtures import synthetic_multilingual_documents

try:
    import resource
except ImportError:  # Windows has no resource module.
    resource = None


@dataclass(frozen=True)
class HeldOutQuery:
    language: str
    query: str
    relevant_document: str | None


HELD_OUT_QUERIES = (
    HeldOutQuery("en", "cycle calendar day number label", "semantic-calendar-en"),
    HeldOutQuery("en", "rest and comfort support label", "semantic-comfort-en"),
    HeldOutQuery("en", "care for a cleaning product", "semantic-cleaning-en"),
    HeldOutQuery("en", "calendar label cycle day", "semantic-calendar-en"),
    HeldOutQuery("hi", "चक्र दिन कैलेंडर संख्या", "semantic-calendar-hi"),
    HeldOutQuery("hi", "आराम और सहयोग लेबल", "semantic-comfort-hi"),
    HeldOutQuery("hi", "सफाई देखभाल उत्पाद", "semantic-cleaning-hi"),
    HeldOutQuery("hi", "कैलेंडर चक्र दिन", "semantic-calendar-hi"),
    HeldOutQuery("hi-Latn", "cycle calendar day number", "semantic-calendar-hi-latn"),
    HeldOutQuery("hi-Latn", "comfort aur support", "semantic-comfort-hi-latn"),
    HeldOutQuery("hi-Latn", "cleaning product ki care", "semantic-cleaning-hi-latn"),
    HeldOutQuery("hi-Latn", "calendar day label", "semantic-calendar-hi-latn"),
    HeldOutQuery("en", "astronomy telescope orbit", None),
    HeldOutQuery("en", "volcanic mineral samples", None),
    HeldOutQuery("hi", "ज्वालामुखी खनिज नमूने", None),
    HeldOutQuery("hi", "समुद्री जहाज बंदरगाह", None),
    HeldOutQuery("hi-Latn", "volcano mineral sample", None),
    HeldOutQuery("hi-Latn", "samundari jahaz bandargah", None),
)


def build_index(embedder=None) -> tuple[InMemoryKnowledgeIndex, SourceApprovalRegistry]:
    documents, approvals = synthetic_multilingual_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )
    registry = approvals
    return InMemoryKnowledgeIndex(
        chunks, embedder, eligibility=registry.eligible_chunk
    ), registry


def _rss_mb() -> float | None:
    if resource is None:
        return None
    try:
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (AttributeError, OSError, ValueError):
        return None
    return value / 1024 if os.name == "posix" else None


def evaluate(
    index: InMemoryKnowledgeIndex,
    registry: SourceApprovalRegistry,
    *,
    k: int = 3,
    threshold: float = 0.15,
    repeats: int = 5,
) -> dict[str, object]:
    methods = ("keyword_search", "vector_search", "hybrid_search")
    output: dict[str, object] = {}
    rss_before = _rss_mb()
    process_before = time.process_time()
    started = time.perf_counter()
    total_calls = 0
    for method_name in methods:
        method = getattr(index, method_name)
        method_started = time.perf_counter()
        latency_samples: list[float] = []
        relevant = [
            case for case in HELD_OUT_QUERIES if case.relevant_document is not None
        ]
        irrelevant = [
            case for case in HELD_OUT_QUERIES if case.relevant_document is None
        ]
        p_sum = r_sum = rr_sum = ndcg_sum = 0.0
        relevant_abstentions = irrelevant_abstentions = citation_correct = 0
        language_counts: dict[str, dict[str, int]] = {}
        for _ in range(repeats):
            for case in HELD_OUT_QUERIES:
                query_started = time.perf_counter()
                hits = tuple(
                    hit
                    for hit in method(case.query, top_k=k)
                    if registry.eligible_chunk(hit.chunk)
                )
                total_calls += 1
                latency_samples.append((time.perf_counter() - query_started) * 1000)
                if hits and hits[0].score < threshold:
                    hits = ()
                if case.relevant_document is None:
                    irrelevant_abstentions += int(not hits)
                    continue
                found = next(
                    (
                        rank
                        for rank, hit in enumerate(hits, 1)
                        if hit.chunk.document_id == case.relevant_document
                    ),
                    None,
                )
                p_sum += int(found is not None) / k
                r_sum += int(found is not None)
                rr_sum += 1 / found if found else 0
                ndcg_sum += 1 / log2(found + 1) if found else 0
                relevant_abstentions += int(not hits)
                lang = language_counts.setdefault(
                    case.language, {"relevant": 0, "retrieved": 0}
                )
                lang["relevant"] += 1
                lang["retrieved"] += int(found is not None)
                if found is not None:
                    hit = hits[found - 1]
                    candidate = GroundedAnswer(
                        answer=hit.chunk.text,
                        abstained=False,
                        citations=(
                            Citation(chunk_id=hit.chunk.chunk_id, quote=hit.chunk.text),
                        ),
                    )
                    try:
                        validated = validate_grounded_answer(
                            candidate,
                            hits,
                            minimum_score=threshold,
                            eligibility=registry.eligible_chunk,
                        )
                        citation_correct += int(not validated.abstained)
                    except ValueError:
                        pass
        denominator = len(relevant) * repeats
        irrelevant_denominator = len(irrelevant) * repeats
        output[method_name] = {
            "k": k,
            "threshold": threshold,
            "relevant_queries": denominator,
            "irrelevant_queries": irrelevant_denominator,
            "precision_at_k": p_sum / denominator,
            "recall_at_k": r_sum / denominator,
            "mrr": rr_sum / denominator,
            "ndcg_at_k": ndcg_sum / denominator,
            "relevant_query_abstention_rate": relevant_abstentions / denominator,
            "irrelevant_query_abstention_accuracy": irrelevant_abstentions
            / irrelevant_denominator,
            "citation_validation_rate_over_all_relevant_queries": citation_correct
            / denominator,
            "language_recall_at_k": {
                language: row["retrieved"] / row["relevant"]
                for language, row in language_counts.items()
            },
            "mean_query_latency_ms": mean(latency_samples),
            "p50_query_latency_ms": sorted(latency_samples)[len(latency_samples) // 2],
            "p95_query_latency_ms": sorted(latency_samples)[
                max(0, (95 * len(latency_samples) + 99) // 100 - 1)
            ],
            "queries_per_second": len(latency_samples)
            / (time.perf_counter() - method_started),
        }
    elapsed = time.perf_counter() - started
    cpu_seconds = time.process_time() - process_before
    output["measurement"] = {
        "query_executions": total_calls,
        "wall_seconds": elapsed,
        "queries_per_second": total_calls / elapsed if elapsed else 0,
        "process_cpu_seconds": cpu_seconds,
        "cpu_percent_of_one_core": 100 * cpu_seconds / elapsed if elapsed else 0,
        "peak_rss_before_mb": rss_before,
        "peak_rss_after_mb": _rss_mb(),
        "method": "single-process sequential synthetic retrieval; peak RSS is process lifetime high-water mark",
    }
    return output


def run() -> dict[str, object]:
    index, registry = build_index(DeterministicHashEmbedding())
    return evaluate(index, registry)


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
