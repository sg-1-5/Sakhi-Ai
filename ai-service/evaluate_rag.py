"""Offline synthetic multilingual retrieval and CPU resource benchmark."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from time import perf_counter

from app.medical_knowledge import InMemoryKnowledgeIndex, ingest_document
from app.semantic_embeddings import MODEL_SPECS, SentenceTransformerEmbeddingProvider
from app.semantic_fixtures import (
    SEMANTIC_EVALUATION_CASES,
    synthetic_multilingual_documents,
)


def _load_resource():
    try:
        import resource
    except ImportError:
        return None
    return resource


_resource = _load_resource()


def _metrics(index, method_name, *, cases, k, minimum_score):
    method = getattr(index, method_name)
    relevant_total = sum(case["relevant"] is not None for case in cases)
    precision = recall = reciprocal = ndcg = irrelevant_correct = 0.0
    relevant_abstentions = 0
    latencies_ms = []
    by_language = {}
    for case in cases:
        started = perf_counter()
        hits = method(case["query"], top_k=k)
        elapsed_ms = (perf_counter() - started) * 1000
        latencies_ms.append(elapsed_ms)
        hits = hits if hits and hits[0].score >= minimum_score else ()
        target = case["relevant"]
        ids = [hit.chunk.document_id for hit in hits]
        language = by_language.setdefault(
            case["language"],
            {"queries": 0, "relevant_queries": 0, "relevant_hits": 0, "mrr_sum": 0.0},
        )
        language["queries"] += 1
        if target is None:
            irrelevant_correct += not hits
            continue
        found = target in ids
        language["relevant_queries"] += 1
        language["relevant_hits"] += int(found)
        if not hits:
            relevant_abstentions += 1
        precision += int(found) / k
        recall += int(found)
        if found:
            rank = ids.index(target) + 1
            reciprocal += 1 / rank
            language["mrr_sum"] += 1 / rank
            ndcg += 1 / __import__("math").log2(rank + 1)
    for language in by_language.values():
        denominator = language.pop("relevant_queries")
        mrr_sum = language.pop("mrr_sum")
        language["recall_at_k"] = round(language["relevant_hits"] / denominator, 4)
        language["mrr"] = round(mrr_sum / denominator, 4)
    irrelevant_count = sum(case["relevant"] is None for case in cases)
    ordered = sorted(latencies_ms)
    p95 = ordered[max(0, math_ceil_95(len(ordered)) - 1)]
    return {
        "precision_at_k": round(precision / relevant_total, 4),
        "recall_at_k": round(recall / relevant_total, 4),
        "mrr": round(reciprocal / relevant_total, 4),
        "ndcg_at_k": round(ndcg / relevant_total, 4),
        "irrelevant_abstention_accuracy": round(
            irrelevant_correct / irrelevant_count, 4
        ),
        "relevant_query_abstentions": relevant_abstentions,
        "mean_query_latency_ms": round(statistics.mean(latencies_ms), 4),
        "p95_query_latency_ms": round(p95, 4),
        "queries_per_second": round(1000 / statistics.mean(latencies_ms), 2),
        "by_language": by_language,
        "synthetic_query_count": len(cases),
        "minimum_score": minimum_score,
    }


def math_ceil_95(length: int) -> int:
    return max(1, (95 * length + 99) // 100)


def _windows_rss_mb() -> tuple[float, float] | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = (
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            )

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_current_process = ctypes.windll.kernel32.GetCurrentProcess
        get_current_process.restype = wintypes.HANDLE
        get_process_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        get_process_memory_info.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        )
        get_process_memory_info.restype = wintypes.BOOL
        succeeded = get_process_memory_info(
            get_current_process(), ctypes.byref(counters), counters.cb
        )
        if not succeeded:
            return None
        megabyte = 1024 * 1024
        return (
            counters.WorkingSetSize / megabyte,
            counters.PeakWorkingSetSize / megabyte,
        )
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _current_rss_mb() -> float | None:
    if sys.platform == "win32":
        values = _windows_rss_mb()
        return None if values is None else values[0]
    if not sys.platform.startswith("linux"):
        return None
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _peak_rss_mb() -> float | None:
    if sys.platform == "win32":
        values = _windows_rss_mb()
        return None if values is None else values[1]
    if _resource is None:
        return None
    try:
        value = _resource.getrusage(_resource.RUSAGE_SELF).ru_maxrss
    except (AttributeError, OSError, ValueError):
        return None
    # getrusage reports bytes on macOS and KiB on Linux and the BSDs.
    return value / (1024 * 1024 if sys.platform == "darwin" else 1024)


def _memory_snapshot() -> dict[str, float | str | None]:
    current = _current_rss_mb()
    peak = _peak_rss_mb()
    if current is not None and peak is not None:
        # The observed current working set is itself a lower bound on peak RSS.
        peak = max(current, peak)
    return {
        "current_rss_mb": None if current is None else round(current, 2),
        "current_rss_status": "available" if current is not None else "unavailable",
        "peak_rss_mb": None if peak is None else round(peak, 2),
        "peak_rss_status": "available" if peak is not None else "unavailable",
    }


def evaluate(index, *, method_names, minimum_score=0.15, k=3):
    if not 1 <= k <= 10 or not 0 <= minimum_score <= 1:
        raise ValueError("Evaluation bounds are invalid.")
    return {
        name: _metrics(
            index,
            name,
            cases=SEMANTIC_EVALUATION_CASES,
            k=k,
            minimum_score=minimum_score,
        )
        for name in method_names
    }


def _chunks():
    documents, approvals = synthetic_multilingual_documents()
    return tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=tuple(MODEL_SPECS))
    parser.add_argument("--local-model-path")
    parser.add_argument("--minimum-score", type=float, default=0.15)
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args()
    if bool(args.model) != bool(args.local_model_path):
        parser.error("--model and --local-model-path must be supplied together.")
    chunks = _chunks()
    memory_before = _memory_snapshot()
    started = perf_counter()
    if args.model:
        spec = MODEL_SPECS[args.model]
        provider = SentenceTransformerEmbeddingProvider(spec, args.local_model_path)
        methods = ("keyword_search", "vector_search", "hybrid_search")
        label = f"{spec.model_id}@{spec.revision}"
    else:
        provider = None
        methods = ("keyword_search",)
        label = "keyword-only baseline (no embedding model loaded)"
    index = InMemoryKnowledgeIndex(chunks, provider)
    build_seconds = perf_counter() - started
    results = evaluate(
        index, method_names=methods, minimum_score=args.minimum_score, k=args.k
    )
    print("Synthetic multilingual retrieval mechanics; no medical-quality claim.")
    print(
        json.dumps(
            {
                "model": label,
                "device": "cpu" if args.model else None,
                "embedding_dimensions": provider.spec.dimensions if provider else None,
                "chunk_count": len(chunks),
                "index_build_seconds": round(build_seconds, 4),
                "embedding_passages_per_second": round(len(chunks) / build_seconds, 2)
                if args.model and build_seconds
                else None,
                "memory_before_indexing": memory_before,
                "memory_after_evaluation": _memory_snapshot(),
                "methods": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
