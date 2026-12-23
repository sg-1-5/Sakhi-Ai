"""Independent synthetic calibration and held-out retrieval mechanics evaluation."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from time import perf_counter

from app.medical_knowledge import (
    Citation,
    DeterministicHashEmbedding,
    GroundedAnswer,
    InMemoryKnowledgeIndex,
    ingest_document,
    validate_grounded_answer,
)
from app.semantic_embeddings import MODEL_SPECS, SentenceTransformerEmbeddingProvider
from app.semantic_fixtures import synthetic_multilingual_documents

CALIBRATION = (
    {
        "language": "en",
        "query": "calendar cycle day label",
        "target": "semantic-calendar-en",
    },
    {
        "language": "hi",
        "query": "चक्र कैलेंडर दिन संख्या लेबल",
        "target": "semantic-calendar-hi",
    },
    {
        "language": "hi-Latn",
        "query": "cycle ka calendar aur day count label",
        "target": "semantic-calendar-hi-latn",
    },
    {
        "language": "en",
        "query": "cleaning product care label",
        "target": "semantic-cleaning-en",
    },
    {
        "language": "hi",
        "query": "सफाई उत्पाद देखभाल लेबल",
        "target": "semantic-cleaning-hi",
    },
    {
        "language": "hi-Latn",
        "query": "product ki cleaning aur care label",
        "target": "semantic-cleaning-hi-latn",
    },
    {"language": "en", "query": "astronomy telescope orbital", "target": None},
    {"language": "hi", "query": "दूरबीन ग्रह आकाश", "target": None},
    {"language": "hi-Latn", "query": "telescope grah aakash", "target": None},
)
HELD_OUT = (
    {
        "language": "en",
        "query": "calender cycle-day labels",
        "target": "semantic-calendar-en",
    },
    {"language": "hi", "query": "चक्र के दिन और कैलेंडर", "target": "semantic-calendar-hi"},
    {
        "language": "hi-Latn",
        "query": "cycle ka calender day count",
        "target": "semantic-calendar-hi-latn",
    },
    {
        "language": "en",
        "query": "comfort rest support label",
        "target": "semantic-comfort-en",
    },
    {
        "language": "hi",
        "query": "आराम विश्राम सहयोग लेबल",
        "target": "semantic-comfort-hi",
    },
    {
        "language": "hi-Latn",
        "query": "comfort rest aur support label",
        "target": "semantic-comfort-hi-latn",
    },
    {"language": "en", "query": "quantum telescope orbital", "target": None},
    {"language": "hi", "query": "दूरबीन क्वांटम अंतरिक्ष", "target": None},
    {"language": "hi-Latn", "query": "quantum orbit telescope", "target": None},
)
PROSPECTIVE_EVALUATION = (
    {
        "language": "en",
        "query": "date of first bleeding logged",
        "target": "semantic-calendar-en",
    },
    {
        "language": "hi",
        "query": "मासिक चक्र की तारीख दर्ज करना",
        "target": "semantic-calendar-hi",
    },
    {
        "language": "hi-Latn",
        "query": "period date track karne ka label",
        "target": "semantic-calendar-hi-latn",
    },
    {
        "language": "en",
        "query": "take care of reusable product",
        "target": "semantic-cleaning-en",
    },
    {
        "language": "hi",
        "query": "उत्पाद की सफाई और देखभाल",
        "target": "semantic-cleaning-hi",
    },
    {
        "language": "hi-Latn",
        "query": "product ko saaf rakhne ki care",
        "target": "semantic-cleaning-hi-latn",
    },
    {"language": "en", "query": "volcano astronomy spacecraft", "target": None},
    {"language": "hi", "query": "ज्वालामुखी अंतरिक्ष यान", "target": None},
    {"language": "hi-Latn", "query": "volcano spacecraft astronomy", "target": None},
)


def measure(index, cases, threshold, k=3):
    relevant = [case for case in cases if case["target"]]
    irrelevant = [case for case in cases if not case["target"]]
    p = r = mrr = ndcg = 0.0
    rel_abstain = 0
    valid_citations = irrelevant_abstained = 0
    latencies = []
    abstention_failures = []
    for case in cases:
        start = perf_counter()
        hits = index.hybrid_search(case["query"], top_k=k)
        latencies.append((perf_counter() - start) * 1000)
        hits = tuple(hit for hit in hits if hit.score >= threshold)
        ids = [hit.chunk.document_id for hit in hits]
        if case["target"] is None:
            abstained = not hits
            irrelevant_abstained += int(abstained)
            if not abstained:
                abstention_failures.append(
                    {
                        "language": case["language"],
                        "query": case["query"],
                        "top_hits": [
                            {
                                "document_id": hit.chunk.document_id,
                                "score": round(hit.score, 4),
                            }
                            for hit in hits
                        ],
                    }
                )
            continue
        found = case["target"] in ids
        p += int(found) / k
        r += int(found)
        if not hits:
            rel_abstain += 1
        if found:
            rank = ids.index(case["target"]) + 1
            mrr += 1 / rank
            ndcg += 1 / math.log2(rank + 1)
            supporting = next(
                hit for hit in hits if hit.chunk.document_id == case["target"]
            )
            quote = supporting.chunk.text[:600]
            try:
                validate_grounded_answer(
                    GroundedAnswer(
                        answer=quote[: min(20, len(quote))],
                        abstained=False,
                        citations=(
                            Citation(chunk_id=supporting.chunk.chunk_id, quote=quote),
                        ),
                    ),
                    (supporting,),
                    minimum_score=threshold,
                )
            except ValueError:
                pass
            else:
                valid_citations += 1
    rel_den = len(relevant)
    return {
        "queries": len(cases),
        "relevant_queries": rel_den,
        "irrelevant_queries": len(irrelevant),
        "precision_at_k": round(p / rel_den, 4),
        "recall_at_k": round(r / rel_den, 4),
        "mrr": round(mrr / rel_den, 4),
        "ndcg_at_k": round(ndcg / rel_den, 4),
        "relevant_query_abstention_rate": round(rel_abstain / rel_den, 4),
        "irrelevant_query_abstention_accuracy": round(
            irrelevant_abstained / max(1, len(irrelevant)), 4
        ),
        "irrelevant_abstention_failures": abstention_failures,
        "citation_validity": round(valid_citations / rel_den, 4),
        "ineligible_document_exclusion": "not exercised in this retrieval split; covered by lifecycle regression tests",
        "mean_query_latency_ms": round(sum(latencies) / len(latencies), 4),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model", choices=("deterministic", *MODEL_SPECS), default="deterministic"
    )
    args = parser.parse_args()
    docs, approvals = synthetic_multilingual_documents()
    chunks = tuple(chunk for doc in docs for chunk in ingest_document(doc, approvals))
    if args.model == "deterministic":
        provider = DeterministicHashEmbedding()
        model_label = "deterministic hash fixture (not learned semantic retrieval)"
    else:
        spec = MODEL_SPECS[args.model]
        snapshots = {
            "multilingual-e5-small": Path(
                "/tmp/sakhi-5b-semantic-models/multilingual-e5-small"
            )
            / spec.revision,
            "paraphrase-multilingual-MiniLM-L12-v2": Path(
                "/tmp/sakhi-5b-semantic-models/paraphrase-multilingual-MiniLM-L12-v2"
            )
            / spec.revision,
        }
        provider = SentenceTransformerEmbeddingProvider(spec, snapshots[args.model])
        model_label = f"{spec.model_id}@{spec.revision} (local CPU snapshot)"
    index = InMemoryKnowledgeIndex(chunks, provider)
    thresholds = tuple(value / 100 for value in range(0, 101, 5))
    # Calibration selects the highest threshold with best relevant recall and full irrelevant abstention.
    selected = max(
        thresholds,
        key=lambda t: (
            measure(index, CALIBRATION, t)["recall_at_k"],
            measure(index, CALIBRATION, t)["irrelevant_query_abstention_accuracy"],
            t,
        ),
    )
    result = {
        "synthetic_only": True,
        "medical_correctness_claim": False,
        "retrieval": "hybrid RRF keyword plus selected local embedding provider",
        "model": model_label,
        "threshold_selection": {
            "dataset": "calibration",
            "threshold": selected,
            "queries": len(CALIBRATION),
            "held_out_used": False,
        },
        "calibration": measure(index, CALIBRATION, selected),
        "held_out": measure(index, HELD_OUT, selected),
        "prior_0_30_threshold_diagnostic": measure(index, HELD_OUT, 0.30),
        "prospective_previously_unseen_evaluation": measure(
            index, PROSPECTIVE_EVALUATION, selected
        ),
        "pinned_real_model_evaluation": "completed locally"
        if args.model != "deterministic"
        else "not run in this invocation; use --model with a locally pinned snapshot",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
