"""Bounded owner-scoped synthetic context. Call only after authorization recheck."""

import json
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BleedingObservation, Period, SymptomObservation


def assemble_context(
    db: Session,
    account_id: UUID,
    *,
    include_cycles: bool,
    include_observations: bool,
    as_of_utc: datetime,
) -> tuple[dict, list[tuple[str, UUID, int]]]:
    """Return a bounded DTO and private revision dependencies for a trusted owner."""
    if as_of_utc.tzinfo is None or as_of_utc.utcoffset() is None:
        raise ValueError("trusted UTC time is required")
    dependencies: list[tuple[str, UUID, int]] = []
    periods, symptoms, bleeding = [], [], []
    if include_cycles:
        rows = list(
            db.scalars(
                select(Period)
                .where(Period.account_id == account_id)
                .order_by(Period.start_date.desc(), Period.id.desc())
                .limit(12)
            )
        )
        for record in reversed(rows):
            ZoneInfo(record.timezone)
            periods.append(
                {
                    "start_date": record.start_date.isoformat(),
                    "end_date": record.end_date.isoformat()
                    if record.end_date
                    else None,
                    "timezone": record.timezone,
                }
            )
            dependencies.append(("period", record.id, record.revision))
    if include_observations:
        rows = db.scalars(
            select(SymptomObservation)
            .where(SymptomObservation.account_id == account_id)
            .order_by(SymptomObservation.date.desc(), SymptomObservation.id.desc())
            .limit(30)
        )
        for record in rows:
            ZoneInfo(record.timezone)
            item = {
                "date": record.date.isoformat(),
                "timezone": record.timezone,
                "kind": record.kind,
            }
            if record.severity is not None:
                item["severity"] = record.severity
            symptoms.append(item)
            dependencies.append(("symptom", record.id, record.revision))
        rows = db.scalars(
            select(BleedingObservation)
            .where(BleedingObservation.account_id == account_id)
            .order_by(
                BleedingObservation.date.desc(),
                BleedingObservation.window_start.desc().nulls_last(),
                BleedingObservation.id.desc(),
            )
            .limit(30)
        )
        for record in rows:
            # Revision 06 preserves pre-existing rows with an ambiguous product.
            # Never transmit their counts as comparable named-product evidence.
            if record.product_change_count is not None and record.product_type not in {
                "pad",
                "tampon",
                "cup",
                "disc",
            }:
                raise ValueError("context contains an unsupported observation")
            zone = ZoneInfo(record.timezone)
            item = {"date": record.date.isoformat(), "timezone": record.timezone}
            for field in (
                "flow",
                "overflow",
                "leakage_count",
                "product_type",
                "product_change_count",
                "observation_minutes",
                "window_start",
                "window_complete",
            ):
                value = getattr(record, field)
                if value is not None:
                    item[field] = (
                        value.astimezone(zone).isoformat()
                        if field == "window_start"
                        else value
                    )
            bleeding.append(item)
            dependencies.append(("bleeding", record.id, record.revision))
    context = {
        "context_version": "v1",
        "as_of_utc": as_of_utc.astimezone(UTC).isoformat(),
        "periods": periods,
        "symptoms": symptoms,
        "bleeding": bleeding,
    }
    if (
        len(
            json.dumps(context, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            )
        )
        > 32768
    ):
        raise ValueError("context budget exceeded")
    return context, dependencies
