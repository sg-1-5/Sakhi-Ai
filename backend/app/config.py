from functools import lru_cache

from pydantic import Field, PositiveInt, PostgresDsn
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
    auth_allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000"
    environment: str = "development"

    @property
    def allowed_origins(self) -> set[str]:
        return {origin.strip() for origin in self.auth_allowed_origins.split(",") if origin.strip()}

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
