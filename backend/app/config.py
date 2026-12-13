from functools import lru_cache

from pydantic import PositiveInt, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration supplied by the environment, never source control."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: PostgresDsn
    database_pool_size: PositiveInt = 5
    database_max_overflow: int = 5
    database_pool_timeout_seconds: PositiveInt = 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
