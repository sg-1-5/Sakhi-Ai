import math
import re
from enum import Enum, auto
from threading import Lock
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID


class Reservation(Enum):
    RESERVED = auto()
    REPLAYED = auto()
    EXPIRED = auto()


class ReplayStore(Protocol):
    def reserve(
        self, issuer: str, token_id: UUID, *, expires_at: int, now: float
    ) -> Reservation:
        """Atomically reserve an unexpired token through its expiry or raise on failure."""
        ...


class InMemoryReplayStore:
    """Bounded replay protection for a single process with one shared store instance."""

    def __init__(self, *, capacity: int = 1024) -> None:
        if capacity < 1:
            raise ValueError("Replay store capacity must be positive.")
        self._capacity = capacity
        self._entries: dict[tuple[str, UUID], int] = {}
        self._last_now = float("-inf")
        self._lock = Lock()

    def reserve(
        self, issuer: str, token_id: UUID, *, expires_at: int, now: float
    ) -> Reservation:
        key = issuer, token_id
        with self._lock:
            # An older clock sample must not revive an entry that was already purged.
            self._last_now = now = max(now, self._last_now)
            if expires_at <= now:
                return Reservation.EXPIRED
            if key in self._entries and self._entries[key] > now:
                return Reservation.REPLAYED
            if key not in self._entries and len(self._entries) == self._capacity:
                self._entries = {
                    entry: expiry
                    for entry, expiry in self._entries.items()
                    if expiry > now
                }
                if len(self._entries) == self._capacity:
                    raise RuntimeError("Replay store is at capacity.")
            self._entries[key] = expires_at
            return Reservation.RESERVED


class PostgresReplayStore:
    """Atomic shared replay reservations through a least-privilege DB-API connection.

    The table is supplied by deployment integration because ADR-011 intentionally
    leaves its migration/backend ownership to the coordinated platform change.
    Rows contain only issuer, jti and expiration.
    """

    def __init__(self, connection_factory, *, table: str) -> None:
        if (
            not isinstance(table, str)
            or re.fullmatch(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?", table) is None
        ):
            raise ValueError("Invalid replay table identifier.")
        self._connection_factory = connection_factory
        self._table = table

    def reserve(
        self, issuer: str, token_id: UUID, *, expires_at: int, now: float
    ) -> Reservation:
        if not isinstance(issuer, str) or not issuer or len(issuer) > 200:
            raise ValueError("Invalid replay issuer.")
        if not math.isfinite(now) or type(expires_at) is not int:
            raise ValueError("Invalid replay reservation time.")
        if expires_at <= now:
            return Reservation.EXPIRED
        connection = self._connection_factory()
        try:
            cursor = connection.cursor()
            cursor.execute(
                f"DELETE FROM {self._table} WHERE issuer = %s AND jti = %s "
                "AND expires_at <= to_timestamp(%s)",
                (issuer, str(token_id), now),
            )
            cursor.execute(
                f"INSERT INTO {self._table} (issuer, jti, expires_at) "
                "VALUES (%s, %s, to_timestamp(%s)) "
                "ON CONFLICT (issuer, jti) DO NOTHING RETURNING jti",
                (issuer, str(token_id), expires_at),
            )
            inserted = cursor.fetchone() is not None
            connection.commit()
            return Reservation.RESERVED if inserted else Reservation.REPLAYED
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def create_postgres_replay_store(
    database_url: str,
    *,
    table: str = "integration.ai_replay_reservations",
    connect_timeout_seconds: int = 2,
    statement_timeout_ms: int = 2000,
    lock_timeout_ms: int = 1500,
) -> PostgresReplayStore:
    """Build the production DB-API adapter from a restricted runtime DSN.

    This function never creates its schema or table. The platform migration
    owner provisions the shared table and grants only SELECT/INSERT/DELETE to
    the AI runtime role.
    """
    if not isinstance(database_url, str) or not database_url:
        raise ValueError("Replay database URL is required.")
    try:
        normalized_url = database_url.replace(
            "postgresql+psycopg://", "postgresql://", 1
        )
        parsed = urlsplit(normalized_url)
        if parsed.scheme != "postgresql":
            raise ValueError
        if not parsed.hostname or not parsed.path.strip("/") or not parsed.username:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Replay database URL must target PostgreSQL.") from None
    if not 1 <= connect_timeout_seconds <= 10:
        raise ValueError("Invalid replay database connection timeout.")
    if not 100 <= statement_timeout_ms <= 10_000:
        raise ValueError("Invalid replay database statement timeout.")
    if not 100 <= lock_timeout_ms <= statement_timeout_ms:
        raise ValueError("Invalid replay database lock timeout.")
    # Validate the table before the first network operation.
    PostgresReplayStore(lambda: None, table=table)

    def connect():
        import psycopg

        options = (
            f"-c statement_timeout={statement_timeout_ms} "
            f"-c lock_timeout={lock_timeout_ms}"
        )
        return psycopg.connect(
            normalized_url,
            connect_timeout=connect_timeout_seconds,
            application_name="sakhi-ai-replay",
            options=options,
        )

    return PostgresReplayStore(connect, table=table)
