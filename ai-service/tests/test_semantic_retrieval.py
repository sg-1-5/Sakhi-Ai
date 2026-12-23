from __future__ import annotations

import pytest

from app.medical_knowledge import InMemoryKnowledgeIndex, _terms, ingest_document
from app.rag_tools import synthetic_rag_registry
from app.semantic_fixtures import (
    SEMANTIC_EVALUATION_CASES,
    synthetic_multilingual_documents,
)


class FixtureSemanticEmbedder:
    """Small direct semantic fake; deterministic hash embeddings are not used."""

    def __init__(self):
        self.dimensions = 384

    @staticmethod
    def _vector(text):
        lowered = text.casefold()
        vector = [0.0] * 384
        if any(word in lowered for word in ("calendar", "कैलेंडर", "चक्र", "cycle")):
            vector[0] = 1.0
        elif any(word in lowered for word in ("cleaning", "सफाई", "product", "care")):
            vector[1] = 1.0
        elif any(word in lowered for word in ("comfort", "आराम", "rest", "support")):
            vector[2] = 1.0
        else:
            vector[3] = 1.0
        return tuple(vector)

    def embed(self, text):
        return self._vector(text)

    def embed_passages(self, texts):
        return tuple(self._vector(text) for text in texts)

    def embed_query(self, text):
        return self._vector(text)


def _index(embedder=None):
    documents, approvals = synthetic_multilingual_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )
    return InMemoryKnowledgeIndex(chunks, embedder), chunks


def test_multilingual_fixture_is_approved_synthetic_and_covers_three_scripts():
    index, chunks = _index(FixtureSemanticEmbedder())
    assert len(chunks) == 9
    assert {chunk.language for chunk in chunks} == {"en", "hi", "hi-Latn"}
    assert len(SEMANTIC_EVALUATION_CASES) == 12
    assert all("example.invalid" in chunk.source_url for chunk in chunks)
    assert index.vector_search("calendar cycle", top_k=3)


def test_semantic_search_deduplicates_chunks_at_document_level():
    index, _ = _index(FixtureSemanticEmbedder())
    hits = index.vector_search("calendar cycle", top_k=10)
    ids = [hit.chunk.document_id for hit in hits]
    assert len(ids) == len(set(ids))


def test_hybrid_retrieval_fuses_rankings_and_returns_one_hit_per_document():
    index, _ = _index(FixtureSemanticEmbedder())
    hits = index.hybrid_search("calendar cycle day", top_k=6)
    assert hits
    assert hits[0].chunk.document_id == "semantic-calendar-en"
    assert all(0 <= hit.score <= 1 for hit in hits)
    assert len({hit.chunk.document_id for hit in hits}) == len(hits)


def test_keyword_only_index_does_not_fall_back_to_hash_or_semantic_vectors():
    index, _ = _index()
    assert index.keyword_search("calendar cycle", top_k=3)
    with pytest.raises(RuntimeError, match="explicit embedding provider"):
        index.vector_search("calendar cycle")
    with pytest.raises(RuntimeError, match="explicit embedding provider"):
        index.hybrid_search("calendar cycle")


def test_keyword_tokenizer_preserves_devanagari_marks_and_avoids_single_letter_noise():
    query = _terms("दूरबीन क्वांटम अंतरिक्ष")
    assert query == ("दूरबीन", "क्वांटम", "अंतरिक्ष")
    index, _ = _index()
    assert not index.keyword_search("दूरबीन क्वांटम अंतरिक्ष", top_k=3)


def test_rag_registry_uses_configurable_abstention_and_method():
    index, _ = _index(FixtureSemanticEmbedder())
    with pytest.raises(ValueError, match="Unknown retrieval"):
        synthetic_rag_registry(
            index, source_registry=object(), retrieval_method="magical"
        )
    with pytest.raises(ValueError, match="Abstention"):
        synthetic_rag_registry(index, source_registry=object(), minimum_score=1.1)
    registry = synthetic_rag_registry(
        index,
        source_registry=object(),
        retrieval_method="hybrid_search",
        minimum_score=0.9,
    )
    tool = registry.get("medical_knowledge_search")
    assert tool is not None


def test_evaluator_reports_ranking_metrics_latency_and_irrelevant_abstention():
    from evaluate_rag import evaluate

    index, _ = _index(FixtureSemanticEmbedder())
    metrics = evaluate(
        index,
        method_names=("keyword_search", "vector_search", "hybrid_search"),
        minimum_score=0.15,
        k=3,
    )
    assert set(metrics) == {"keyword_search", "vector_search", "hybrid_search"}
    for result in metrics.values():
        assert 0 <= result["precision_at_k"] <= 1
        assert 0 <= result["recall_at_k"] <= 1
        assert 0 <= result["mrr"] <= 1
        assert 0 <= result["ndcg_at_k"] <= 1
        assert 0 <= result["irrelevant_abstention_accuracy"] <= 1
        assert result["mean_query_latency_ms"] >= 0
        assert set(result["by_language"]) == {"en", "hi", "hi-Latn"}
