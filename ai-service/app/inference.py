"""Provider-neutral admission, reservation and inference accounting."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from threading import Lock
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["success", "error", "timeout", "cancelled"]
Source = Literal["measured", "estimated"]
UsageStatus = Literal["measured", "estimated", "unavailable"]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=9)]
TokenLimit = Annotated[int, Field(strict=True, ge=0, le=10**12)]


def valid_token_count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 10**12 else None


@dataclass(frozen=True, slots=True)
class TokenCount:
    count: int
    source: Source = "measured"

    def __post_init__(self) -> None:
        if (
            self.source not in ("measured", "estimated")
            or valid_token_count(self.count) is None
        ):
            raise ValueError("Invalid inference token count.")


@dataclass(frozen=True, slots=True)
class ProviderReply:
    text: str
    input_tokens: TokenCount | None = None
    output_tokens: TokenCount | None = None


@dataclass(frozen=True, slots=True)
class InferenceCall:
    provider: str
    model: str
    send: Callable[[int | None], Awaitable[ProviderReply]]
    # A trusted adapter supplies a bound covering the complete rendered request.
    input_upper_bound: int | None = None
    # Present only when send() enforces the supplied generation limit.
    output_limit: int | None = None
    local: bool = False

    def __post_init__(self) -> None:
        if (
            self.input_upper_bound is not None
            and valid_token_count(self.input_upper_bound) is None
        ):
            raise ValueError("Invalid inference input bound.")
        if self.output_limit is not None and not valid_token_count(self.output_limit):
            raise ValueError("Invalid inference output limit.")


class PricingProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str
    model: str
    input_per_million: Money
    output_per_million: Money
    currency: Currency

    def estimate(
        self, input_tokens: int | None, output_tokens: int | None
    ) -> Decimal | None:
        if input_tokens is None or output_tokens is None:
            return None
        with localcontext(prec=48):
            return (
                self.input_per_million * input_tokens
                + self.output_per_million * output_tokens
            ).scaleb(-6)


class InferenceBudget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_calls: Annotated[int, Field(strict=True, ge=0, le=1000)] = 1
    max_input_tokens: TokenLimit | None = None
    max_output_tokens: TokenLimit | None = None
    max_total_tokens: TokenLimit | None = None
    max_duration_seconds: float = Field(default=2.0, gt=0, allow_inf_nan=False)
    max_cost: Money | None = None
    currency: Currency = "USD"


@dataclass(frozen=True, slots=True)
class InferenceUsage:
    provider: str
    model: str
    input_tokens: TokenCount | None
    output_tokens: TokenCount | None
    duration_seconds: float
    outcome: Outcome
    estimated_api_cost: Decimal | None
    currency: str
    model_call_count: Literal[1] = 1

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens.count + self.output_tokens.count

    @property
    def status(self) -> UsageStatus:
        if self.input_tokens is None or self.output_tokens is None:
            return "unavailable"
        if self.input_tokens.source == self.output_tokens.source == "measured":
            return "measured"
        return "estimated"


@dataclass(frozen=True, slots=True)
class InferenceResult:
    text: str
    usage: InferenceUsage


class BudgetExhausted(Exception):
    """Dispatch was refused before provider invocation."""


class InferenceFailed(Exception):
    """Scrubbed adapter failure with optional trustworthy usage."""

    def __init__(
        self,
        outcome: Literal["error", "timeout"] = "error",
        *,
        input_tokens: TokenCount | None = None,
        output_tokens: TokenCount | None = None,
        retryable: bool = True,
    ) -> None:
        super().__init__("The inference attempt failed.")
        self.outcome = outcome
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.retryable = retryable


class InferenceObserver(Protocol):
    def record_attempt(self, usage: InferenceUsage) -> None: ...

    def record_budget_exhaustion(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _Reservation:
    input_tokens: int | None
    output_tokens: int | None
    cost: Decimal | None
    profile: PricingProfile | None


def _count(tokens: TokenCount | None) -> int | None:
    return None if tokens is None else tokens.count


def _charge(bound: int | None, tokens: TokenCount | None) -> int:
    if tokens is None:
        return bound or 0
    if tokens.source == "measured":
        return tokens.count
    return max(bound or 0, tokens.count)


class InferenceSession:
    """One ledger per workflow, shared by all of its dispatched attempts."""

    def __init__(
        self,
        budget: InferenceBudget,
        observer: InferenceObserver,
        *,
        prices: tuple[PricingProfile, ...] = (),
    ) -> None:
        self._budget = budget
        self._observer = observer
        self._prices = {(item.provider, item.model): item for item in prices}
        if len(self._prices) != len(prices):
            raise ValueError("Duplicate inference pricing profile.")
        self._deadline = asyncio.get_running_loop().time() + budget.max_duration_seconds
        self._lock = Lock()
        self._calls = self._input = self._output = 0
        self._cost = Decimal(0)
        self._invalid_bound = False

    @property
    def expired(self) -> bool:
        return asyncio.get_running_loop().time() >= self._deadline

    def _price(
        self,
        call: InferenceCall,
        profile: PricingProfile | None,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> Decimal | None:
        if call.local:
            return Decimal(0)
        if profile is None or profile.currency != self._budget.currency:
            return None
        return profile.estimate(input_tokens, output_tokens)

    def _reserve(self, call: InferenceCall, now: float) -> _Reservation:
        budget = self._budget
        with self._lock, localcontext(prec=48):
            if self._invalid_bound or now >= self._deadline:
                raise BudgetExhausted
            if self._calls >= budget.max_calls:
                raise BudgetExhausted
            input_bound, output_cap = call.input_upper_bound, call.output_limit
            if budget.max_input_tokens is not None and (
                input_bound is None
                or self._input + input_bound > budget.max_input_tokens
            ):
                raise BudgetExhausted
            if budget.max_output_tokens is not None:
                if output_cap is None:
                    raise BudgetExhausted
                output_cap = min(output_cap, budget.max_output_tokens - self._output)
            if budget.max_total_tokens is not None:
                if input_bound is None or output_cap is None:
                    raise BudgetExhausted
                output_cap = min(
                    output_cap,
                    budget.max_total_tokens - self._input - self._output - input_bound,
                )
            if output_cap is not None and output_cap <= 0:
                raise BudgetExhausted
            profile = self._prices.get((call.provider, call.model))
            cost = self._price(call, profile, input_bound, output_cap)
            if budget.max_cost is not None and (
                cost is None or self._cost + cost > budget.max_cost
            ):
                raise BudgetExhausted
            self._calls += 1
            self._input += input_bound or 0
            self._output += output_cap or 0
            self._cost += cost if cost is not None else Decimal(0)
            return _Reservation(input_bound, output_cap, cost, profile)

    def _settle(
        self,
        call: InferenceCall,
        held: _Reservation,
        input_tokens: TokenCount | None,
        output_tokens: TokenCount | None,
    ) -> bool:
        charged_input = _charge(held.input_tokens, input_tokens)
        charged_output = _charge(held.output_tokens, output_tokens)
        breached = any(
            bound is not None and charged > bound
            for bound, charged in (
                (held.input_tokens, charged_input),
                (held.output_tokens, charged_output),
            )
        )
        with self._lock, localcontext(prec=48):
            self._invalid_bound |= breached
            self._input += charged_input - (held.input_tokens or 0)
            self._output += charged_output - (held.output_tokens or 0)
            if held.cost is not None:
                cost = self._price(call, held.profile, charged_input, charged_output)
                if cost is not None:
                    self._cost += cost - held.cost
        return breached

    async def dispatch(self, call: InferenceCall) -> InferenceResult:
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            held = self._reserve(call, started)
        except BudgetExhausted:
            self._observer.record_budget_exhaustion()
            raise

        reply = ProviderReply("")
        outcome: Outcome = "error"
        retryable = True
        task = asyncio.current_task()
        cancelling = task.cancelling() if task is not None else 0
        try:
            async with asyncio.timeout_at(self._deadline) as timer:
                result = await call.send(held.output_tokens)
                if not isinstance(result, ProviderReply) or not isinstance(
                    result.text, str
                ):
                    raise TypeError("The adapter returned an invalid reply.")
                reply = result
            outcome = (
                "timeout"
                if timer.expired() or loop.time() >= self._deadline
                else "success"
            )
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except InferenceFailed as error:
            reply = ProviderReply("", error.input_tokens, error.output_tokens)
            outcome = "timeout" if error.outcome == "timeout" else "error"
            retryable = error.retryable is True
        except TimeoutError:
            outcome = "timeout"
        except Exception:  # noqa: BLE001 -- SDK errors may carry sensitive data.
            outcome = "error"
        finally:
            finished = loop.time()
            if outcome == "error" and finished >= self._deadline:
                outcome = "timeout"
            # Only validated adapter counts can change a reservation.
            input_tokens = (
                reply.input_tokens if type(reply.input_tokens) is TokenCount else None
            )
            output_tokens = (
                reply.output_tokens if type(reply.output_tokens) is TokenCount else None
            )
            breached = self._settle(call, held, input_tokens, output_tokens)
            if breached and outcome == "success":
                outcome = "error"
            if task is not None and task.cancelling() > cancelling:
                outcome = "cancelled"
            usage = InferenceUsage(
                call.provider,
                call.model,
                input_tokens,
                output_tokens,
                finished - started,
                outcome,
                self._price(
                    call,
                    held.profile,
                    _count(input_tokens),
                    _count(output_tokens),
                ),
                self._budget.currency,
            )
            self._observer.record_attempt(usage)

        if outcome == "cancelled":
            raise asyncio.CancelledError
        if outcome != "success":
            raise InferenceFailed(outcome, retryable=retryable)
        return InferenceResult(reply.text, usage)


def legacy_call(
    send: Callable[[], Awaitable[str]], *, provider: str = "legacy", local: bool = False
) -> InferenceCall:
    async def invoke(_output_limit: int | None) -> ProviderReply:
        return ProviderReply(await send())

    return InferenceCall(provider, "unspecified", invoke, local=local)
