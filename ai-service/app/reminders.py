"""Consent-gated, offline reminder planning and mock delivery."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReminderModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class ReminderRequest(ReminderModel):
    owner_key: str = Field(min_length=1, max_length=128)
    occurrence_key: str = Field(min_length=1, max_length=128)
    kind: Literal["period", "follow_up", "observation"]
    due_local: datetime
    timezone: str = Field(min_length=1, max_length=64)
    opted_in: bool
    quiet_start: time | None = None
    quiet_end: time | None = None
    consent_active: bool = True

    @model_validator(mode="after")
    def validate_local_time(self) -> "ReminderRequest":
        if self.due_local.tzinfo is not None:
            raise ValueError("due_local must be a naive local wall time")
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("quiet hours require both start and end")
        if self.quiet_start is not None and self.quiet_start.tzinfo is not None:
            raise ValueError("quiet hours must be local wall times")
        if self.quiet_end is not None and self.quiet_end.tzinfo is not None:
            raise ValueError("quiet hours must be local wall times")
        if self.quiet_start is not None and self.quiet_start == self.quiet_end:
            raise ValueError("quiet hours start and end must differ")
        return self


class ReminderPlan(ReminderModel):
    status: Literal["scheduled", "deferred", "denied", "expired"]
    owner_key: str
    occurrence_key: str
    kind: Literal["period", "follow_up", "observation"]
    send_at_utc: datetime | None
    original_due_utc: datetime | None = None
    reason: Literal[
        "eligible", "quiet_hours", "opt_in_required", "consent_withdrawn", "past_due"
    ]

    @model_validator(mode="after")
    def validate_send_time(self) -> "ReminderPlan":
        if self.status in ("scheduled", "deferred"):
            if self.send_at_utc is None or self.original_due_utc is None:
                raise ValueError("Scheduled reminders require original and send times")
            if (
                self.send_at_utc.tzinfo is None
                or self.original_due_utc.tzinfo is None
                or self.send_at_utc.utcoffset() is None
                or self.original_due_utc.utcoffset() is None
            ):
                raise ValueError("Reminder plan times must be timezone aware")
            if self.send_at_utc < self.original_due_utc:
                raise ValueError(
                    "Reminder cannot be scheduled before its original due time"
                )
        return self


def _localize_strict(value: datetime, zone: ZoneInfo) -> datetime:
    first = value.replace(tzinfo=zone, fold=0)
    second = value.replace(tzinfo=zone, fold=1)
    first_wall = first.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    second_wall = second.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    if first_wall != value or second_wall != value:
        raise ValueError("Local reminder time does not exist in this timezone")
    if first.utcoffset() != second.utcoffset():
        raise ValueError(
            "Ambiguous local reminder time requires an explicit DST policy"
        )
    return first


def plan_reminder(request: ReminderRequest, *, now_utc: datetime) -> ReminderPlan:
    request = ReminderRequest.model_validate(request)
    original_due: datetime | None = None
    if not request.opted_in:
        status, reason = "denied", "opt_in_required"
    elif not request.consent_active:
        status, reason = "denied", "consent_withdrawn"
    else:
        try:
            zone = ZoneInfo(request.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("Unknown IANA timezone") from None
        due = _localize_strict(request.due_local, zone).astimezone(UTC)
        if now_utc.tzinfo is None:
            raise ValueError("now_utc must be timezone aware")
        local = due.astimezone(zone)
        original_due = due
        if due <= now_utc.astimezone(UTC):
            status, reason, due = "expired", "past_due", None
        else:
            status = reason = ""  # assigned by the scheduling branches below
        quiet = request.quiet_start is not None and request.quiet_end is not None
        in_quiet = (
            status != "expired"
            and quiet
            and (
                request.quiet_start
                <= local.time().replace(tzinfo=None)
                < request.quiet_end
                if request.quiet_start < request.quiet_end
                else local.time().replace(tzinfo=None) >= request.quiet_start
                or local.time().replace(tzinfo=None) < request.quiet_end
            )
        )
        if in_quiet:
            status, reason = "deferred", "quiet_hours"
            end_date = local.date()
            local_time = local.time().replace(tzinfo=None)
            if (
                request.quiet_start > request.quiet_end
                and local_time >= request.quiet_start
            ):
                end_date += timedelta(days=1)
            local = _localize_strict(
                datetime.combine(end_date, request.quiet_end),
                zone,
            )
            due = local.astimezone(UTC)
        elif status != "expired":
            status, reason = "scheduled", "eligible"
    return ReminderPlan(
        status=status,
        reason=reason,
        owner_key=request.owner_key,
        occurrence_key=request.occurrence_key,
        kind=request.kind,
        send_at_utc=due if status in ("scheduled", "deferred") else None,
        original_due_utc=(
            original_due if status in ("scheduled", "deferred") else None
        ),
    )


@dataclass
class MockDelivery:
    """Idempotent in-memory execution; deliberately has no transport adapter."""

    def __post_init__(self) -> None:
        self._sent: set[tuple[str, str]] = set()
        self._lock = Lock()

    def execute(
        self, plan: ReminderPlan, *, now_utc: datetime, consent_active: bool
    ) -> bool:
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            return False
        now_utc = now_utc.astimezone(UTC)
        if (
            plan.status not in ("scheduled", "deferred")
            or not consent_active
            or plan.send_at_utc is None
            or plan.original_due_utc is None
            or now_utc < plan.original_due_utc
            or plan.send_at_utc > now_utc
        ):
            return False
        key = plan.owner_key, plan.occurrence_key
        with self._lock:
            if key in self._sent:
                return False
            self._sent.add(key)
            return True
