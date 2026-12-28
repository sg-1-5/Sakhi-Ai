import re
from enum import Enum, auto
from threading import Lock
from typing import Protocol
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
