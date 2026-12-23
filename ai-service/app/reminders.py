"""Consent-gated, offline reminder planning and mock delivery."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field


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


class ReminderPlan(ReminderModel):
    status: Literal["scheduled", "deferred", "denied", "expired"]
    owner_key: str
    occurrence_key: str
    kind: Literal["period", "follow_up", "observation"]
    send_at_utc: datetime | None
    reason: Literal[
        "eligible", "quiet_hours", "opt_in_required", "consent_withdrawn", "past_due"
    ]


def plan_reminder(request: ReminderRequest, *, now_utc: datetime) -> ReminderPlan:
    request = ReminderRequest.model_validate(request)
    if not request.opted_in:
        status, reason = "denied", "opt_in_required"
    elif not request.consent_active:
        status, reason = "denied", "consent_withdrawn"
    else:
        try:
            zone = ZoneInfo(request.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("Unknown IANA timezone") from None
        due = request.due_local.replace(tzinfo=zone).astimezone(UTC)
        if now_utc.tzinfo is None:
            raise ValueError("now_utc must be timezone aware")
        local = due.astimezone(zone)
        quiet = request.quiet_start is not None and request.quiet_end is not None
        in_quiet = quiet and (
            request.quiet_start <= local.time().replace(tzinfo=None) < request.quiet_end
            if request.quiet_start < request.quiet_end
            else local.time().replace(tzinfo=None) >= request.quiet_start
            or local.time().replace(tzinfo=None) < request.quiet_end
        )
        if in_quiet:
            status, reason = "deferred", "quiet_hours"
            local = datetime.combine(
                local.date() + timedelta(days=1), request.quiet_end, zone
            )
            due = local.astimezone(UTC)
        elif due <= now_utc.astimezone(UTC):
            status, reason, due = "expired", "past_due", None
        else:
            status, reason = "scheduled", "eligible"
    return ReminderPlan(
        status=status,
        reason=reason,
        owner_key=request.owner_key,
        occurrence_key=request.occurrence_key,
        kind=request.kind,
        send_at_utc=due if status in ("scheduled", "deferred") else None,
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
        if (
            plan.status not in ("scheduled", "deferred")
            or not consent_active
            or plan.send_at_utc is None
            or plan.send_at_utc > now_utc
        ):
            return False
        key = plan.owner_key, plan.occurrence_key
        with self._lock:
            if key in self._sent:
                return False
            self._sent.add(key)
            return True
