import json
from contextlib import contextmanager
from types import SimpleNamespace

import psycopg
import pytest

from app import readiness as module
from app.config import SettingsConfigurationError


@pytest.mark.parametrize(
    "component", ["backend", "database", "frontend", "application"]
)
def test_readiness_components_are_sanitized(monkeypatch, caplog, component):
    def failure(*args, **kwargs):
        raise {
            "backend": SettingsConfigurationError,
            "database": psycopg.OperationalError,
            "frontend": OSError,
        }[component]("private-password-and-database-url")

    @contextmanager
    def frontend(*args, **kwargs):
        yield SimpleNamespace(status=200)

    monkeypatch.setattr(module, "_previous", None)
    monkeypatch.setattr(
        module, "get_settings", failure if component == "backend" else lambda: object()
    )
    monkeypatch.setattr(
        module, "database_ready", failure if component == "database" else lambda _: True
    )
    monkeypatch.setattr(
        module, "urlopen", failure if component == "frontend" else frontend
    )
    with caplog.at_level("INFO", logger="uvicorn.error"):
        response = module.readiness()
    assert response.status_code == (200 if component == "application" else 503)
    assert json.loads(response.body)["component"] == component
    assert response.headers["cache-control"] == "no-store"
    assert "private-password" not in caplog.text + response.body.decode()


def test_unsafe_database_role_never_becomes_ready(monkeypatch):
    monkeypatch.setattr(module, "get_settings", lambda: object())
    monkeypatch.setattr(module, "database_ready", lambda _: False)
    response = module.readiness()
    assert response.status_code == 503
    assert json.loads(response.body)["component"] == "database"
