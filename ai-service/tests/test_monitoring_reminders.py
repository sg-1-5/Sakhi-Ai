from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.monitoring import AlertDeduplicator, CycleRecord, MonitoringRequest, monitor
from app.reminders import MockDelivery, ReminderPlan, ReminderRequest, plan_reminder


def test_monitoring_urgent_first_and_missing_coverage():
    history = (CycleRecord(start=date(2026, 1, 1), end=None, symptoms=None),)
    assert (
        monitor(MonitoringRequest(history=history, urgent_signal=True))
        .findings[0]
        .priority
        == "urgent"
    )
    codes = {item.code for item in monitor(MonitoringRequest(history=history)).findings}
    assert {"coverage_incomplete", "insufficient_history"} <= codes


def test_monitoring_relative_change_and_deduplication():
    history = tuple(
        CycleRecord(
            start=date(2026, 1, 1) + __import__("datetime").timedelta(days=n),
            end=date(2026, 1, 5) + __import__("datetime").timedelta(days=n),
            symptoms=(),
        )
        for n in (0, 28, 56, 90)
    )
    assert "late_relative_to_history" in {
        item.code for item in monitor(MonitoringRequest(history=history)).findings
    }
    d = AlertDeduplicator()
    assert d.claim("owner", "event") and not d.claim("owner", "event")


def test_monitoring_does_not_relabel_an_older_interval_when_latest_is_missing():
    history = (
        CycleRecord(start=date(2026, 1, 1), end=date(2026, 1, 5)),
        CycleRecord(start=date(2026, 1, 29), end=date(2026, 2, 2)),
        CycleRecord(start=date(2026, 2, 26), end=date(2026, 3, 2)),
        CycleRecord(start=None, end=None),
        CycleRecord(start=date(2026, 4, 5), end=None),
    )
    codes = {item.code for item in monitor(MonitoringRequest(history=history)).findings}
    assert "insufficient_history" in codes
    assert "early_relative_to_history" not in codes
    assert "late_relative_to_history" not in codes


def test_monitoring_does_not_bridge_missing_latest_duration_or_symptoms():
    history = (
        CycleRecord(start=date(2026, 1, 1), end=date(2026, 1, 5), symptoms=("cramps",)),
        CycleRecord(
            start=date(2026, 1, 29), end=date(2026, 2, 2), symptoms=("cramps",)
        ),
        CycleRecord(start=date(2026, 2, 26), end=None, symptoms=None),
    )
    codes = {item.code for item in monitor(MonitoringRequest(history=history)).findings}
    assert "duration_changed" not in codes
    assert "symptoms_changed" not in codes


def test_reminder_opt_in_quiet_hours_and_idempotent_mock_delivery():
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key="event-1",
        kind="follow_up",
        due_local=datetime(2026, 6, 1, 22),
        timezone="Asia/Kolkata",
        opted_in=True,
        quiet_start=time(21),
        quiet_end=time(7),
    )
    plan = plan_reminder(request, now_utc=datetime(2026, 6, 1, 0, tzinfo=UTC))
    assert (
        plan.status == "deferred"
        and plan.send_at_utc.hour == 1
        and plan.send_at_utc.day == 2
    )
    delivery = MockDelivery()
    due = datetime(2026, 6, 2, 2, tzinfo=UTC)
    assert delivery.execute(plan, now_utc=due, consent_active=True)
    assert not delivery.execute(plan, now_utc=due, consent_active=True)
    denied = plan_reminder(request.model_copy(update={"opted_in": False}), now_utc=due)
    assert denied.status == "denied"


def test_reminder_requires_naive_local_time_and_complete_quiet_hours():
    values = {
        "owner_key": "synthetic-owner",
        "occurrence_key": "event-2",
        "kind": "period",
        "due_local": datetime(2026, 6, 1, 9),
        "timezone": "Asia/Kolkata",
        "opted_in": True,
    }
    with pytest.raises(ValidationError):
        ReminderRequest.model_validate(
            {**values, "due_local": datetime(2026, 6, 1, 9, tzinfo=UTC)}
        )
    with pytest.raises(ValidationError):
        ReminderRequest.model_validate({**values, "quiet_start": time(22)})
    with pytest.raises(ValidationError, match="must differ"):
        ReminderRequest.model_validate(
            {**values, "quiet_start": time(22), "quiet_end": time(22)}
        )


@pytest.mark.parametrize(
    ("due", "quiet_start", "quiet_end", "expected"),
    [
        (datetime(2026, 6, 1, 22), time(21), time(23), datetime(2026, 6, 1, 23)),
        (datetime(2026, 6, 1, 22), time(22), time(7), datetime(2026, 6, 2, 7)),
        (datetime(2026, 6, 2, 1), time(22), time(7), datetime(2026, 6, 2, 7)),
        (datetime(2026, 6, 2, 7), time(22), time(7), None),
        (datetime(2026, 6, 2, 8), time(22), time(7), None),
    ],
)
def test_quiet_hour_deferral_uses_the_next_quiet_end(
    due, quiet_start, quiet_end, expected
):
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key=f"{due.isoformat()}",
        kind="follow_up",
        due_local=due,
        timezone="Asia/Kolkata",
        opted_in=True,
        quiet_start=quiet_start,
        quiet_end=quiet_end,
    )
    plan = plan_reminder(request, now_utc=datetime(2026, 6, 1, tzinfo=UTC))
    if expected is None:
        assert plan.status == "scheduled"
        assert plan.send_at_utc == due.replace(
            tzinfo=ZoneInfo("Asia/Kolkata")
        ).astimezone(UTC)
    else:
        assert plan.status == "deferred"
        expected_utc = expected.replace(tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(UTC)
        assert plan.send_at_utc == expected_utc


def test_past_due_is_expired_even_during_quiet_hours_and_consent_blocks_delivery():
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key="past",
        kind="period",
        due_local=datetime(2026, 6, 1, 22),
        timezone="Asia/Kolkata",
        opted_in=True,
        quiet_start=time(21),
        quiet_end=time(7),
    )
    plan = plan_reminder(request, now_utc=datetime(2026, 6, 1, 17, tzinfo=UTC))
    assert plan.status == "expired" and plan.reason == "past_due"
    assert plan.send_at_utc is None
    future = plan_reminder(
        request.model_copy(update={"due_local": datetime(2026, 6, 2, 1)}),
        now_utc=datetime(2026, 6, 1, 17, tzinfo=UTC),
    )
    assert future.status == "deferred"
    delivery = MockDelivery()
    assert not delivery.execute(
        future, now_utc=future.send_at_utc, consent_active=False
    )
    assert delivery.execute(future, now_utc=future.send_at_utc, consent_active=True)
    assert not delivery.execute(future, now_utc=future.send_at_utc, consent_active=True)


def test_reminder_delivery_cannot_precede_original_due_or_execute_expired_plan():
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key="not-before-due",
        kind="follow_up",
        due_local=datetime(2026, 6, 1, 23),
        timezone="Asia/Kolkata",
        opted_in=True,
        quiet_start=time(22),
        quiet_end=time(7),
    )
    plan = plan_reminder(request, now_utc=datetime(2026, 6, 1, 12, tzinfo=UTC))
    delivery = MockDelivery()
    assert plan.status == "deferred"
    assert not delivery.execute(
        plan,
        now_utc=datetime(2026, 6, 1, 17, 29, tzinfo=UTC),
        consent_active=True,
    )
    assert delivery.execute(plan, now_utc=plan.send_at_utc, consent_active=True)
    assert not delivery.execute(plan, now_utc=plan.send_at_utc, consent_active=True)
    with pytest.raises(ValidationError, match="before its original due"):
        ReminderPlan.model_validate(
            {
                **plan.model_dump(),
                "send_at_utc": plan.original_due_utc - timedelta(minutes=1),
            }
        )


def test_reminder_executes_at_original_due_time_when_not_deferred():
    due = datetime(2026, 6, 1, 23)
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key="exact-original-due",
        kind="period",
        due_local=due,
        timezone="Asia/Kolkata",
        opted_in=True,
    )
    plan = plan_reminder(request, now_utc=datetime(2026, 6, 1, 12, tzinfo=UTC))
    assert plan.status == "scheduled"
    delivery = MockDelivery()
    assert not delivery.execute(
        plan,
        now_utc=plan.original_due_utc - timedelta(minutes=1),
        consent_active=True,
    )
    assert delivery.execute(plan, now_utc=plan.original_due_utc, consent_active=True)


@pytest.mark.parametrize(
    "local_time",
    [datetime(2026, 3, 8, 2, 30), datetime(2026, 11, 1, 1, 30)],
)
def test_reminder_fails_closed_for_nonexistent_or_ambiguous_dst_times(local_time):
    request = ReminderRequest(
        owner_key="synthetic-owner",
        occurrence_key="dst-event",
        kind="period",
        due_local=local_time,
        timezone="America/New_York",
        opted_in=True,
    )
    with pytest.raises(ValueError, match="Local reminder time|Ambiguous local"):
        plan_reminder(request, now_utc=datetime(2026, 1, 1, tzinfo=UTC))
