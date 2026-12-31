import subprocess
from types import SimpleNamespace

import proxy_preflight as module
import pytest


@pytest.fixture
def env(tmp_path):
    return {
        "PORT": "10000",
        "DEMO_BASIC_USER": "sakhi-tester",
        "DEMO_BASIC_HASH": "$2a$12$" + "a" * 53,
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
    }


@pytest.mark.parametrize(
    "key,value,error",
    [
        ("PORT", '"10000"', "port_invalid"),
        ("PORT", "", "port_invalid"),
        ("PORT", "65536", "port_invalid"),
        ("PORT", "3000", "port_conflicts_with_local_listener"),
        ("DEMO_BASIC_USER", "Sakhi Tester", "tester_username_invalid"),
        ("DEMO_BASIC_USER", "tester\n", "tester_username_invalid"),
        ("DEMO_BASIC_HASH", "", "tester_bcrypt_format_invalid"),
        ("DEMO_BASIC_HASH", "$$2a$$12$$" + "a" * 53, "tester_bcrypt_format_invalid"),
        (
            "DEMO_BASIC_HASH",
            '"$2a$12$' + "a" * 53 + '"',
            "tester_bcrypt_format_invalid",
        ),
        (
            "DEMO_BASIC_HASH",
            "$2a$12$" + "a" * 53 + "\r\n",
            "tester_bcrypt_format_invalid",
        ),
    ],
)
def test_malformed_environment(env, key, value, error):
    env[key] = value
    assert module.input_error(env) == error


@pytest.mark.parametrize(
    "message,error",
    [
        ("permission denied private-secret", "filesystem_permission_denied"),
        (
            "unrecognized directive private-secret",
            "unsupported_config_directive_or_module",
        ),
        ("invalid port private-secret", "listen_address_invalid"),
        ("parsing basic_auth private-secret", "tester_auth_configuration_invalid"),
        ("adapting config private-secret", "caddyfile_syntax_invalid"),
        ("unknown private-secret", "caddy_validation_failed"),
    ],
)
def test_diagnostic_never_returns_error_text(message, error):
    assert module.caddy_error(message) == error
    assert "private-secret" not in module.caddy_error(message)


def test_valid_config_is_actually_validated(env, tmp_path, monkeypatch):
    config = tmp_path / "Caddyfile"
    config.write_text("synthetic fixture")
    calls = []

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module.subprocess, "run", run)
    assert module.validate(env, config) is None
    assert calls[-1][0][0][1] == "validate"
    assert calls[-1][0][0][0] == "/usr/local/bin/caddy"
    assert calls[-1][1]["capture_output"] is True


def test_missing_config(env, tmp_path):
    assert module.validate(env, tmp_path / "absent") == "caddyfile_unreadable"


def test_unwritable_state_directory(env, tmp_path):
    config = tmp_path / "Caddyfile"
    config.write_text("fixture")
    env["XDG_DATA_HOME"] = str(config)
    assert module.validate(env, config) == "state_directory_unwritable"


def test_validation_timeout_is_sanitized(env, tmp_path, monkeypatch):
    config = tmp_path / "Caddyfile"
    config.write_text("fixture")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("private-secret", 90)

    monkeypatch.setattr(module.subprocess, "run", timeout)
    assert module.validate(env, config) == "caddy_validation_timeout"


def test_validation_signal_is_identified_without_stderr(
    env, tmp_path, monkeypatch, capsys
):
    config = tmp_path / "Caddyfile"
    config.write_text("fixture")
    results = iter(
        [
            SimpleNamespace(returncode=0, stdout="v2.10.2 synthetic-build", stderr=""),
            SimpleNamespace(returncode=-9, stdout="", stderr="private-secret"),
        ]
    )
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: next(results))
    assert module.validate(env, config) == "caddy_validation_terminated_by_signal"
    captured = capsys.readouterr().err
    assert "exit_code=-9" in captured
    assert "caddy_version=v2.10.2" in captured
    assert "private-secret" not in captured
