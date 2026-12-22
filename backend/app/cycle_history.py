"""Private, authenticated keyset cursors for a user's own period history."""

import base64
import binascii
import hmac
import json
import re
import secrets
import time
from datetime import date
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import Settings, SettingsConfigurationError

_AAD = b"sakhi-cycle-history-cursor-v2\x00"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{1,16}\.[A-Za-z0-9_-]{1,495}\Z")


class InvalidHistoryCursor(ValueError):
    """Public callers receive a single sanitized invalid-cursor error."""


def _keys(settings: Settings) -> dict[str, bytes]:
    keys = settings.cursor_keys
    if not keys or settings.cycle_history_active_key_id not in keys:
        raise SettingsConfigurationError("invalid server configuration")
    return keys


def encode_history_cursor(
    settings: Settings,
    account_id: UUID,
    from_date: date | None,
    through_date: date | None,
    limit: int,
    last_date: date,
    last_id: UUID,
) -> str:
    keys = _keys(settings)
    key_id = settings.cycle_history_active_key_id
    payload = {
        "v": 2,
        "q": int(time.time()),
        "a": str(account_id),
        "f": from_date.isoformat() if from_date else None,
        "t": through_date.isoformat() if through_date else None,
        "n": limit,
        "d": last_date.isoformat(),
        "i": str(last_id),
    }
    nonce = secrets.token_bytes(12)
    plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ciphertext = AESGCM(keys[key_id]).encrypt(
        nonce, plaintext, _AAD + key_id.encode("ascii")
    )
    return (
        key_id
        + "."
        + base64.urlsafe_b64encode(nonce + ciphertext).rstrip(b"=").decode("ascii")
    )


def decode_history_cursor(
    token: str,
    settings: Settings,
    account_id: UUID,
    from_date: date | None,
    through_date: date | None,
    limit: int,
) -> tuple[date, UUID]:
    keys = _keys(settings)
    try:
        if not _TOKEN_RE.fullmatch(token) or len(token) > 512:
            raise InvalidHistoryCursor
        key_id, encoded = token.split(".", 1)
        key = keys.get(key_id)
        if key is None:
            raise InvalidHistoryCursor
        raw = base64.b64decode(
            encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
        )
        if (
            len(raw) < 29
            or base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != encoded
        ):
            raise InvalidHistoryCursor
        payload = json.loads(
            AESGCM(key).decrypt(raw[:12], raw[12:], _AAD + key_id.encode("ascii"))
        )
        if not isinstance(payload, dict) or set(payload) != {
            "v",
            "q",
            "a",
            "f",
            "t",
            "n",
            "d",
            "i",
        }:
            raise InvalidHistoryCursor
        now = int(time.time())
        issued = payload["q"]
        expected = (
            type(payload["v"]) is int
            and payload["v"] == 2
            and type(issued) is int
            and issued <= now < issued + settings.cycle_history_cursor_ttl_seconds
            and isinstance(payload["a"], str)
            and hmac.compare_digest(payload["a"], str(account_id))
            and payload["f"] == (from_date.isoformat() if from_date else None)
            and payload["t"] == (through_date.isoformat() if through_date else None)
            and type(payload["n"]) is int
            and payload["n"] == limit
        )
        if not expected:
            raise InvalidHistoryCursor
        last_date = date.fromisoformat(payload["d"])
        last_id = UUID(payload["i"])
        if last_date.isoformat() != payload["d"] or str(last_id) != payload["i"]:
            raise InvalidHistoryCursor
        return last_date, last_id
    except (
        binascii.Error,
        InvalidTag,
        InvalidHistoryCursor,
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
    ):
        raise InvalidHistoryCursor("invalid_cursor") from None
