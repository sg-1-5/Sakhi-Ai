from app.cycle_evaluation import evaluate_chronologically, synthetic_cases
from app.evaluation_suite import CASES, coverage_report


def test_synthetic_cycle_evaluation_is_repeatable_and_reports_uncertainty_metrics():
    assert evaluate_chronologically() == evaluate_chronologically(synthetic_cases())
    result = evaluate_chronologically()
    assert (
        result["predictions"] > 0
        and "mae_days" in result
        and "interval_coverage" in result
    )
    assert result["cases"] == 8
    assert result["abstentions"] > 0
    assert result["mean_interval_width_days"] > 0


def test_evaluation_inventory_covers_required_security_and_language_axes():
    categories = {case.category for case in CASES}
    assert {
        "multilingual",
        "injection",
        "governance",
        "memory",
        "consent",
        "authorization",
        "provider",
        "missing_data",
    } <= categories
    assert coverage_report()["retrieval"] == 1
