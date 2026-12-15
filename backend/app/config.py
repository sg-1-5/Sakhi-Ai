from functools import lru_cache

from pydantic import Field, PositiveInt, PostgresDsn, model_validator
from pydantic_core import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration supplied by the environment, never source control."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: PostgresDsn
    database_pool_size: PositiveInt = 5
    database_max_overflow: int = 5
    database_pool_timeout_seconds: PositiveInt = 30
    auth_secret_key: str = Field(min_length=32)
    auth_session_hours: PositiveInt = 168
    auth_password_max_concurrency: PositiveInt = 4
    auth_rate_limit_requests: PositiveInt = 10
    auth_rate_limit_window_seconds: PositiveInt = 60
    consent_lock_timeout_seconds: PositiveInt = 5
    auth_allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000"
    environment: str = "development"

    @property
    def allowed_origins(self) -> set[str]:
        return {origin.strip() for origin in self.auth_allowed_origins.split(",") if origin.strip()}

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def production_origin_configuration_is_safe(self) -> "Settings":
        if self.environment == "production" and (
            not self.allowed_origins or any(not origin.startswith("https://") for origin in self.allowed_origins)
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
