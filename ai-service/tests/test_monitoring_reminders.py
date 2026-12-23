from datetime import UTC, date, datetime, time

from app.monitoring import AlertDeduplicator, CycleRecord, MonitoringRequest, monitor
from app.reminders import MockDelivery, ReminderRequest, plan_reminder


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
