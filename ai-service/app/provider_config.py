import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_LOOPBACK_URL = re.compile(
    r"http://(127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?/?"
)
_MODEL_NAME = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,127})?"
)


class OllamaSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    base_url: str
    model: str
    temperature: float = Field(default=0.2, ge=0, le=2, allow_inf_nan=False)
    max_output_tokens: int = Field(default=256, ge=1, le=2048)
    context_limit: int = Field(default=4096, ge=512, le=32768)
    timeout_seconds: float = Field(default=30, gt=0, le=120, allow_inf_nan=False)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        match = _LOOPBACK_URL.fullmatch(value)
        if match is None:
            raise ValueError("Ollama requires an explicit HTTP loopback origin.")
        host, port = match.groups()
        if port is not None and not 1 <= int(port) <= 65535:
            raise ValueError("Invalid Ollama port.")
        if host == "localhost":
            host = "127.0.0.1"
        return f"http://{host}:{int(port) if port is not None else 80}"

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        if _MODEL_NAME.fullmatch(value) is None or value.lower().endswith(
            (":cloud", "-cloud")
        ):
            raise ValueError("Ollama requires a local model name or tag.")
        return value

    @field_validator(
        "temperature",
        "max_output_tokens",
        "context_limit",
        "timeout_seconds",
        mode="before",
    )
    @classmethod
    def reject_boolean(cls, value: object) -> object:
        if isinstance(value, bool):
            # Pydantic collects ValueError in the configuration validation report.
            raise ValueError("Expected a number.")  # noqa: TRY004
        return value

    @model_validator(mode="after")
    def validate_token_budget(self) -> "OllamaSettings":
        if self.max_output_tokens >= self.context_limit:
            raise ValueError(
                "The output token budget must be smaller than the context."
            )
        return self


class ProviderSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    provider: Literal["mock", "ollama"] = "mock"
    ollama: OllamaSettings | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> "ProviderSettings":
        if (self.provider == "ollama") != (self.ollama is not None):
            raise ValueError(
                "Ollama settings are required exactly when Ollama is selected."
            )
        return self

    @classmethod
    def from_env(cls) -> "ProviderSettings":
        provider = os.getenv("SAKHI_AI_PROVIDER", "mock")
        if provider != "ollama":
            return cls.model_validate({"provider": provider})

        variables = {
            "base_url": "SAKHI_OLLAMA_BASE_URL",
            "model": "SAKHI_OLLAMA_MODEL",
            "temperature": "SAKHI_OLLAMA_TEMPERATURE",
            "max_output_tokens": "SAKHI_OLLAMA_MAX_OUTPUT_TOKENS",
            "context_limit": "SAKHI_OLLAMA_CONTEXT_LIMIT",
            "timeout_seconds": "SAKHI_OLLAMA_TIMEOUT_SECONDS",
        }
        options = {
            field: os.environ[variable]
            for field, variable in variables.items()
            if variable in os.environ
        }
        return cls(provider="ollama", ollama=OllamaSettings.model_validate(options))
