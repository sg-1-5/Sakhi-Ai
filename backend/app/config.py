import base64
import binascii
import json
import re
from functools import lru_cache

from pydantic import Field, PositiveInt, PostgresDsn, model_validator
from pydantic_core import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration supplied by the environment, never source control."""

    model_config = SettingsConfigDict(
        env_file=None, extra="ignore", hide_input_in_errors=True
    )

    database_url: PostgresDsn
    database_pool_size: PositiveInt = 5
    database_max_overflow: int = 5
    database_pool_timeout_seconds: PositiveInt = 30
    auth_secret_key: str = Field(min_length=32)
    cycle_history_cursor_keys_json: str = Field(default="{}", repr=False)
    cycle_history_active_key_id: str = ""
    cycle_history_cursor_ttl_seconds: int = Field(default=3600, ge=1, le=86400)
    auth_session_hours: PositiveInt = 168
    auth_password_max_concurrency: PositiveInt = 4
    auth_rate_limit_requests: PositiveInt = 10
    auth_rate_limit_window_seconds: PositiveInt = 60
    consent_lock_timeout_seconds: PositiveInt = 5
    auth_allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000"
    environment: str = "development"
    sakhi_demo_mode: bool = False
    sakhi_public_prototype: bool = False

    @property
    def allowed_origins(self) -> set[str]:
        return {
            origin.strip()
            for origin in self.auth_allowed_origins.split(",")
            if origin.strip()
        }

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"

    @property
    def cursor_keys(self) -> dict[str, bytes]:
        """Decode only validated dedicated 256-bit AES keys."""
        raw = self.cycle_history_cursor_keys_json or "{}"
        try:

            def unique_entries(pairs: list[tuple[str, str]]) -> dict[str, str]:
                entries = dict(pairs)
                if len(entries) != len(pairs):
                    raise ValueError
                return entries

            entries = json.loads(raw, object_pairs_hook=unique_entries)
            if not isinstance(entries, dict) or len(entries) > 4:
                raise ValueError
            keys = {}
            for key_id, encoded in entries.items():
                if (
                    not isinstance(key_id, str)
                    or re.fullmatch(r"[A-Za-z0-9_-]{1,16}", key_id) is None
                    or not isinstance(encoded, str)
                    or re.fullmatch(r"[A-Za-z0-9_-]{43}", encoded) is None
                ):
                    raise ValueError
                key = base64.b64decode(encoded + "=", altchars=b"-_", validate=True)
                if (
                    len(key) != 32
                    or base64.urlsafe_b64encode(key).rstrip(b"=").decode() != encoded
                ):
                    raise ValueError
                keys[key_id] = key
            return keys
        except (ValueError, TypeError, binascii.Error):
            raise ValueError("invalid cursor key configuration") from None

    @model_validator(mode="after")
    def validate_cursor_key_configuration(self) -> "Settings":
        keys = self.cursor_keys
        if self.cycle_history_active_key_id:
            if self.cycle_history_active_key_id not in keys:
                raise ValueError("invalid cursor key configuration")
        elif keys:
            raise ValueError("invalid cursor key configuration")
        return self

    @model_validator(mode="after")
    def production_origin_configuration_is_safe(self) -> "Settings":
        if self.sakhi_public_prototype and (
            self.sakhi_demo_mode
            or self.environment != "production"
            or self.database_url.path != "/sakhi_public_prototype"
        ):
            raise ValueError(
                "public prototype requires its dedicated production database"
            )
        if self.sakhi_demo_mode and self.database_url.path != "/sakhi_synthetic_demo":
            raise ValueError("demo requires its dedicated synthetic database")
        if self.environment == "production" and (
            not self.allowed_origins
            or any(not origin.startswith("https://") for origin in self.allowed_origins)
        ):
            raise ValueError("production origins must be explicit HTTPS origins")
        return self


class SettingsConfigurationError(RuntimeError):
    """Safe public error for invalid server-only configuration."""


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError:
        raise SettingsConfigurationError("invalid server configuration") from None
