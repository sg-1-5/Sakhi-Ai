import pytest
from pydantic import ValidationError

from app.provider_config import OllamaSettings, ProviderSettings


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("base_url", "http://example.test:11434"),
        ("base_url", "http://0.0.0.0:11434"),
        ("base_url", "http://admin:synthetic-secret@127.0.0.1:11434"),
        ("base_url", "http://127.0.0.1:11434/api/chat"),
        ("base_url", "http://127.0.0.1:11434?x=1"),
        ("base_url", "http://127.0.0.1:65536"),
        ("base_url", "http://127.0.0.1:0"),
        ("model", "qwen:cloud"),
        ("model", "qwen-remote-cloud"),
        ("model", ""),
        ("temperature", float("nan")),
        ("temperature", 5),
        ("max_output_tokens", -1),
        ("max_output_tokens", True),
        ("context_limit", 100),
        ("timeout_seconds", 0),
        ("timeout_seconds", 121),
    ],
)
def test_rejects_invalid_ollama_settings(field, value):
    values = {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:1.5b"}
    values[field] = value
    with pytest.raises(ValidationError) as caught:
        OllamaSettings.model_validate(values)
    assert "synthetic-secret" not in str(caught.value)


def test_output_budget_must_leave_context_for_input():
    with pytest.raises(ValidationError, match="smaller than the context"):
        OllamaSettings(
            base_url="http://127.0.0.1:11434",
            model="qwen2.5:1.5b",
            max_output_tokens=512,
            context_limit=512,
        )


def test_mock_default_and_invalid_provider_selection(monkeypatch):
    monkeypatch.delenv("SAKHI_AI_PROVIDER", raising=False)
    assert ProviderSettings.from_env() == ProviderSettings()
    with pytest.raises(ValidationError):
        ProviderSettings(provider="ollama")
    monkeypatch.setenv("SAKHI_AI_PROVIDER", "other")
    with pytest.raises(ValidationError):
        ProviderSettings.from_env()


def test_ollama_configuration_requires_explicit_url_and_model(monkeypatch):
    monkeypatch.setenv("SAKHI_AI_PROVIDER", "ollama")
    monkeypatch.delenv("SAKHI_OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("SAKHI_OLLAMA_MODEL", raising=False)
    with pytest.raises(ValidationError):
        ProviderSettings.from_env()


def test_environment_selects_and_validates_options(monkeypatch):
    monkeypatch.setenv("SAKHI_AI_PROVIDER", "ollama")
    monkeypatch.setenv("SAKHI_OLLAMA_BASE_URL", "http://localhost:11434/")
    monkeypatch.setenv("SAKHI_OLLAMA_MODEL", "qwen2.5:1.5b")
    monkeypatch.setenv("SAKHI_OLLAMA_TEMPERATURE", "0.1")
    monkeypatch.setenv("SAKHI_OLLAMA_MAX_OUTPUT_TOKENS", "128")
    monkeypatch.setenv("SAKHI_OLLAMA_CONTEXT_LIMIT", "2048")
    monkeypatch.setenv("SAKHI_OLLAMA_TIMEOUT_SECONDS", "12")
    assert ProviderSettings.from_env() == ProviderSettings(
        provider="ollama",
        ollama=OllamaSettings(
            base_url="http://127.0.0.1:11434",
            model="qwen2.5:1.5b",
            temperature=0.1,
            max_output_tokens=128,
            context_limit=2048,
            timeout_seconds=12.0,
        ),
    )
