"""Backend-owned synthetic conversation creation primitive.

The caller owns the transaction and must not hold it across a network call.
This module does not expose an HTTP interface or activate AI processing.
"""

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai_authorization import recheck_authorization
from app.config import Settings


def create_conversation(
    db: Session,
    settings: Settings,
    *,
    account_id: UUID,
    session_id: UUID,
    consent: tuple[tuple[str, int, str], ...],
) -> dict:
    """Create a 30-day conversation after checking the authenticated owner."""
    scopes = frozenset(scope for scope, _, _ in consent)
    recheck_authorization(
        db,
        settings,
        account_id=account_id,
        session_id=session_id,
        scopes=scopes,
        expected_consent=consent,
    )
    row = db.execute(
        text("""
            INSERT INTO ai_conversations (id, account_id, created_at, expires_at)
            SELECT :id, :account_id, stamp, stamp + interval '720 hours'
            FROM (SELECT clock_timestamp() AS stamp) AS created
            RETURNING id, created_at, expires_at, revision
        """),
        {"id": uuid4(), "account_id": account_id},
    ).one()
    return {
        "conversation_id": row.id,
        "created_at": row.created_at,
        "expires_at": row.expires_at,
        "revision": row.revision,
    }
