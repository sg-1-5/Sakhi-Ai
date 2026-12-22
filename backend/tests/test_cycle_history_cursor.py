"""Synthetic key rotation and cursor boundary regressions."""

import base64
import json
from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app import cycle_history
from app.config import Settings, SettingsConfigurationError
from app.cycle_history import (
    InvalidHistoryCursor,
    decode_history_cursor,
    encode_history_cursor,
)


def configured(
    active: str = "new", include_old: bool = True, ttl: int = 60
) -> Settings:
    keys = {"new": base64.urlsafe_b64encode(b"n" * 32).decode().rstrip("=")}
    if include_old:
        keys["old"] = base64.urlsafe_b64encode(b"o" * 32).decode().rstrip("=")
    return Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
        cycle_history_cursor_keys_json=json.dumps(keys),
        cycle_history_active_key_id=active,
        cycle_history_cursor_ttl_seconds=ttl,
    )


def test_cursor_issuance_rotation_retirement_and_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cycle_history.time, "time", lambda: 1000)
    account, record = uuid4(), uuid4()
    day = date(2026, 1, 2)
    token = encode_history_cursor(
        configured("old"), account, None, day, 20, day, record
    )
    assert token.startswith("old.")
    assert decode_history_cursor(token, configured(), account, None, day, 20) == (
        day,
        record,
    )
    changed_auth_secret = configured().model_copy(update={"auth_secret_key": "x" * 32})
    assert decode_history_cursor(
        token, changed_auth_secret, account, None, day, 20
    ) == (
        day,
        record,
    )
    with pytest.raises(InvalidHistoryCursor, match="invalid_cursor"):
        decode_history_cursor(
            token, configured(include_old=False), account, None, day, 20
        )
    monkeypatch.setattr(cycle_history.time, "time", lambda: 1060)
    with pytest.raises(InvalidHistoryCursor, match="invalid_cursor"):
        decode_history_cursor(token, configured(), account, None, day, 20)


def test_cursor_tampering_and_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cycle_history.time, "time", lambda: 1000)
    account, record = uuid4(), uuid4()
    day = date(2026, 1, 2)
    token = encode_history_cursor(configured(), account, None, day, 20, day, record)
    assert token.startswith("new.")
    assert decode_history_cursor(token, configured(), account, None, day, 20) == (
        day,
        record,
    )
    for changed, other_account, lower, upper, limit in (
        ("old." + token.split(".", 1)[1], account, None, day, 20),
        (token[:-2] + "AA", account, None, day, 20),
        (token, uuid4(), None, day, 20),
        (token, account, day, day, 20),
        (token, account, None, None, 20),
        (token, account, None, day, 21),
        ("unknown." + token.split(".", 1)[1], account, None, day, 20),
    ):
        with pytest.raises(InvalidHistoryCursor, match="invalid_cursor"):
            decode_history_cursor(
                changed, configured(), other_account, lower, upper, limit
            )


def test_cursor_configuration_fails_closed() -> None:
    empty_ring = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
        auth_secret_key="s" * 32,
    )
    with pytest.raises(SettingsConfigurationError):
        encode_history_cursor(
            empty_ring, uuid4(), None, None, 20, date(2026, 1, 2), uuid4()
        )
    with pytest.raises(SettingsConfigurationError):
        encode_history_cursor(
            configured(active="new", include_old=False).model_copy(
                update={"cycle_history_active_key_id": "retired"}
            ),
            uuid4(),
            None,
            None,
            20,
            date(2026, 1, 2),
            uuid4(),
        )
    for keys, active in (
        ("{", "new"),
        (json.dumps({"new": "bad"}), "new"),
        (
            '{"new":"'
            + base64.urlsafe_b64encode(b"n" * 32).decode().rstrip("=")
            + '","new":"'
            + base64.urlsafe_b64encode(b"o" * 32).decode().rstrip("=")
            + '"}',
            "new",
        ),
        ("{}", "new"),
        (
            json.dumps(
                {"new": base64.urlsafe_b64encode(b"n" * 32).decode().rstrip("=")}
            ),
            "",
        ),
    ):
        with pytest.raises(ValidationError):
            Settings(
                database_url="postgresql+psycopg://synthetic:synthetic@localhost:5432/sakhi_test",
                auth_secret_key="s" * 32,
                cycle_history_cursor_keys_json=keys,
                cycle_history_active_key_id=active,
            )
