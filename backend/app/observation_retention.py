"""Bounded cleanup of expired observation idempotency receipts.

Run this module daily with restricted runtime credentials. The seven-day
contract controls replay immediately; this job bounds physical retention.
"""

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_session_factory
from app.models import ObservationReceipt


def prune_expired_receipts(
    session: Session, *, now: datetime | None = None, batch_size: int = 500
) -> int:
    if batch_size < 1 or batch_size > 1000:
        raise ValueError("invalid batch size")
    cutoff = now if now is not None else datetime.now(UTC)
    if cutoff.tzinfo is None:
        raise ValueError("cutoff must be timezone aware")
    identifiers = list(
        session.scalars(
            select(ObservationReceipt.id)
            .where(ObservationReceipt.expires_at <= cutoff)
            .order_by(ObservationReceipt.expires_at, ObservationReceipt.id)
            .limit(batch_size)
        )
    )
    if not identifiers:
        return 0
    session.execute(
        delete(ObservationReceipt).where(ObservationReceipt.id.in_(identifiers))
    )
    session.commit()
    return len(identifiers)


def main() -> None:
    factory = get_session_factory()
    with factory() as session:
        while prune_expired_receipts(session):
            pass


if __name__ == "__main__":
    main()
