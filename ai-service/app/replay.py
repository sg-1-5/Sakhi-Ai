from enum import Enum, auto
from threading import Lock
from typing import Protocol
from uuid import UUID


class Reservation(Enum):
    RESERVED = auto()
    REPLAYED = auto()
    EXPIRED = auto()


class ReplayStore(Protocol):
    """Atomic reservation seam; production implementations must be durable/shared.

    `InMemoryReplayStore` below is for isolated tests only. A production adapter
    must implement this operation as one atomic insert/reservation and fail closed
    when its backing store is unavailable.
    """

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
