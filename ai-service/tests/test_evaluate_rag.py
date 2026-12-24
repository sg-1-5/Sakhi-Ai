from __future__ import annotations

import builtins

from evaluate_rag import _load_resource, _memory_snapshot


def test_resource_measurement_import_is_optional(monkeypatch):
    original_import = builtins.__import__

    def without_resource(name, *args, **kwargs):
        if name == "resource":
            raise ImportError("simulated Windows standard library")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_resource)
    assert _load_resource() is None


def test_unavailable_rss_measurements_are_reported_as_unavailable(monkeypatch):
    import evaluate_rag

    monkeypatch.setattr(evaluate_rag, "_resource", None)
    monkeypatch.setattr(evaluate_rag, "_current_rss_mb", lambda: None)
    monkeypatch.setattr(evaluate_rag.sys, "platform", "win32")
    monkeypatch.setattr(evaluate_rag, "_windows_rss_mb", lambda: None)

    snapshot = _memory_snapshot()
    assert snapshot == {
        "current_rss_mb": None,
        "current_rss_status": "unavailable",
        "peak_rss_mb": None,
        "peak_rss_status": "unavailable",
    }


def test_peak_and_current_rss_have_separate_fields(monkeypatch):
    import evaluate_rag

    monkeypatch.setattr(evaluate_rag, "_current_rss_mb", lambda: 12.5)
    monkeypatch.setattr(evaluate_rag, "_peak_rss_mb", lambda: 20.0)
    snapshot = _memory_snapshot()
    assert snapshot["current_rss_mb"] == 12.5
    assert snapshot["peak_rss_mb"] == 20.0
    assert snapshot["current_rss_status"] == "available"
    assert snapshot["peak_rss_status"] == "available"
