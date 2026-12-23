from app.final_acceptance_eval import HELD_OUT_QUERIES, run


def test_independent_held_out_retrieval_metrics_and_citations():
    assert len(HELD_OUT_QUERIES) == 18
    assert {case.language for case in HELD_OUT_QUERIES} == {"en", "hi", "hi-Latn"}
    result = run()
    for method in ("keyword_search", "vector_search", "hybrid_search"):
        metrics = result[method]
        assert metrics["relevant_queries"] == 60
        assert metrics["irrelevant_queries"] == 30
        assert metrics["recall_at_k"] == 1
        assert metrics["citation_validation_rate_over_all_relevant_queries"] == 1
        assert metrics["mean_query_latency_ms"] > 0
        assert metrics["queries_per_second"] > 0
    assert result["measurement"]["query_executions"] == 270
    assert result["measurement"]["process_cpu_seconds"] > 0
