import json

import pytest

from app.integration_config import RuntimeIntegrationSettings


@pytest.fixture
def integration_environment(monkeypatch, tmp_path):
    for name in (
        "SAKHI_AI_REPLAY_DATABASE_URL",
        "SAKHI_DELEGATION_PUBLIC_KEYS_JSON",
        "SAKHI_DELEGATION_PUBLIC_KEYS_DIR",
        "SAKHI_BACKEND_SERVICE_URL",
        "SAKHI_BACKEND_SERVICE_TOKENS_JSON",
        "SAKHI_BACKEND_CA_BUNDLE",
        "SAKHI_BACKEND_CLIENT_CERT",
        "SAKHI_BACKEND_CLIENT_KEY",
        "SAKHI_BACKEND_ALLOW_PRIVATE_HTTP",
    ):
        monkeypatch.delenv(name, raising=False)

    key_directory = tmp_path / "delegation"
    key_directory.mkdir()
    (key_directory / "synthetic-test.pem").write_bytes(b"synthetic-public-key")
    tokens = {
        scope: f"synthetic-service-token-{scope.replace(':', '-')}-long-enough"
        for scope in (
            "authorization:lease",
            "authorization:recheck",
            "chat:read",
            "chat:write",
            "context:read",
            "memory:read",
            "memory:write",
            "purge:run",
            "sources:validate",
        )
    }
    monkeypatch.setenv(
        "SAKHI_AI_REPLAY_DATABASE_URL",
        "postgresql://sakhi_ai_replay:synthetic@postgres/sakhi_test",
    )
    monkeypatch.setenv("SAKHI_DELEGATION_PUBLIC_KEYS_DIR", str(key_directory))
    monkeypatch.setenv("SAKHI_BACKEND_SERVICE_URL", "https://backend-private:8443")
    monkeypatch.setenv("SAKHI_BACKEND_SERVICE_TOKENS_JSON", json.dumps(tokens))
    monkeypatch.setenv("SAKHI_BACKEND_CA_BUNDLE", str(tmp_path / "ca.crt"))
    monkeypatch.setenv("SAKHI_BACKEND_CLIENT_CERT", str(tmp_path / "ai.crt"))
    monkeypatch.setenv("SAKHI_BACKEND_CLIENT_KEY", str(tmp_path / "ai.key"))
    return key_directory


def test_loads_bounded_delegation_key_directory(integration_environment):
    settings = RuntimeIntegrationSettings.from_env()

    assert settings is not None
    assert settings.delegation_public_keys == {
        "synthetic-test": b"synthetic-public-key"
    }
    assert settings.backend.base_url == "https://backend-private:8443"


def test_rejects_symlinked_delegation_key(integration_environment):
    key_directory = integration_environment
    key_path = key_directory / "synthetic-test.pem"
    key_path.unlink()
    key_path.symlink_to(key_directory.parent / "outside.pem")
    (key_directory.parent / "outside.pem").write_bytes(b"synthetic-public-key")

    with pytest.raises(ValueError, match="Invalid AI runtime integration"):
        RuntimeIntegrationSettings.from_env()


def test_rejects_both_delegation_key_sources(integration_environment, monkeypatch):
    monkeypatch.setenv("SAKHI_DELEGATION_PUBLIC_KEYS_JSON", '{"other":"pem"}')

    with pytest.raises(ValueError, match="Incomplete AI runtime integration"):
        RuntimeIntegrationSettings.from_env()
