"""Server-owned provider capabilities and deterministic selection."""

from collections.abc import Iterable
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.inference import InferenceCall, PricingProfile
from app.provider_config import OllamaSettings
from app.providers import PrepareJSON


class ProviderProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_./:-]{0,256}$")
    local: bool
    structured_output: bool = False
    output_limit: int | None = Field(default=None, gt=0, le=10**12)
    reports_usage: bool = False
    verified_preflight: bool = False
    pricing: PricingProfile | None = None
    timeout_seconds: float = Field(gt=0, le=120, allow_inf_nan=False)
    enabled: bool = True

    @property
    def key(self) -> tuple[str, str]:
        return self.provider, self.model

    @model_validator(mode="after")
    def check_price_key(self) -> "ProviderProfile":
        price = self.pricing
        if price is not None and (
            self.local or (price.provider, price.model) != self.key
        ):
            raise ValueError(
                "Pricing requires the matching external provider and model."
            )
        return self


class ProviderSelectionError(ValueError):
    """A scrubbed failure before inference is dispatched."""

    def __init__(self) -> None:
        super().__init__(
            "The requested inference provider is unavailable for this operation."
        )


class ProviderRegistry:
    def __init__(self, profiles: Iterable[ProviderProfile]) -> None:
        entries: dict[tuple[str, str], ProviderProfile] = {}
        for profile in profiles:
            if profile.key in entries:
                raise ValueError("Duplicate inference provider profile.")
            entries[profile.key] = profile
        self._profiles = MappingProxyType(entries)

    def for_chat(
        self, key: tuple[str, str] = ("mock", "unspecified")
    ) -> ProviderProfile:
        profile = self._enabled(key)
        if not profile.local:
            raise ProviderSelectionError
        return profile

    def for_synthetic_evaluation(self, key: tuple[str, str]) -> ProviderProfile:
        # This entry point belongs to the trusted fixture runner, outside FastAPI.
        profile = self._enabled(key)
        if not profile.structured_output:
            raise ProviderSelectionError
        return profile

    def bind_synthetic(self, key: tuple[str, str], prepare: PrepareJSON) -> PrepareJSON:
        profile = self.for_synthetic_evaluation(key)

        def prepare_call(
            system: str, content: str, schema: dict[str, object]
        ) -> InferenceCall:
            call = prepare(system, content, schema)
            if (
                (call.provider, call.model) != profile.key
                or call.local != profile.local
                or (call.output_limit is None) != (profile.output_limit is None)
                or (
                    call.output_limit is not None
                    and profile.output_limit is not None
                    and call.output_limit > profile.output_limit
                )
                or (
                    call.input_upper_bound is not None
                    and not profile.verified_preflight
                )
            ):
                raise ProviderSelectionError
            return call

        return prepare_call

    def _enabled(self, key: tuple[str, str]) -> ProviderProfile:
        profile = self._profiles.get(key)
        if profile is None or not profile.enabled:
            raise ProviderSelectionError
        return profile

    @property
    def prices(self) -> tuple[PricingProfile, ...]:
        return tuple(
            profile.pricing
            for profile in self._profiles.values()
            if profile.enabled and profile.pricing is not None
        )


HTTP_MOCK_PROFILE = ProviderProfile(
    provider="mock", model="unspecified", local=True, timeout_seconds=2.0
)


def ollama_profile(settings: OllamaSettings) -> ProviderProfile:
    return ProviderProfile(
        provider="ollama",
        model=settings.model,
        local=True,
        structured_output=True,
        output_limit=settings.max_output_tokens,
        reports_usage=True,
        verified_preflight=True,
        timeout_seconds=settings.timeout_seconds,
    )
