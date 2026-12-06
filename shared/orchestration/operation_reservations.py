"""Reservation contract for one logical tool operation and an offline store."""

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock
from typing import Literal, Protocol
from urllib.parse import quote


ReservationState = Literal["reserved", "sent", "succeeded", "failed", "unknown"]
CompletionState = Literal["succeeded", "failed", "unknown"]


def argument_digest(args: dict) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:24]


def reservation_key(
    tenant_id: str, session_id: str, connection_id: str, operation_id: str | None, args: dict,
) -> str:
    operation = argument_digest(args) if operation_id is None else operation_id
    scope = ":".join(quote(part, safe="") for part in (tenant_id, session_id, connection_id))
    return f"toolop:{scope}:{operation}"


@dataclass(frozen=True)
class Reservation:
    owner: str
    state: ReservationState
    payload: dict | None = None


class ReservationStore(Protocol):
    """Each transition is atomic. Owner methods must fence stale dispatches."""

    async def reserve(self, key: str, owner: str) -> tuple[Reservation, bool]:
        """Return a record and whether this dispatch acquired it (new or failed)."""
        ...

    async def mark_sent(self, key: str, owner: str) -> None: ...

    async def complete(self, key: str, owner: str, state: CompletionState, payload: dict | None = None) -> None: ...

    async def release(self, key: str, owner: str) -> None: ...

    async def reconcile(self, key: str, state: Literal["succeeded", "failed"], payload: dict | None = None) -> None: ...


class InMemoryReservationStore:
    """Local harness store. Records live for the lifetime of this instance."""

    def __init__(self):
        self._records: dict[str, Reservation] = {}
        self._lock = Lock()

    async def reserve(self, key: str, owner: str) -> tuple[Reservation, bool]:
        with self._lock:
            current = self._records.get(key)
            if current is not None and current.state != "failed":
                return deepcopy(current), False
            record = Reservation(owner, "reserved")
            self._records[key] = record
            return record, True

    async def mark_sent(self, key: str, owner: str) -> None:
        with self._lock:
            current = self._records.get(key)
            if current is None or current.state != "reserved" or current.owner != owner:
                raise ValueError("Dispatch does not own an unsent reservation")
            self._records[key] = Reservation(owner, "sent")

    async def complete(self, key: str, owner: str, state: CompletionState, payload: dict | None = None) -> None:
        with self._lock:
            current = self._records.get(key)
            if current is None or current.state != "sent" or current.owner != owner:
                raise ValueError("Dispatch does not own a sent reservation")
            if state not in ("succeeded", "failed", "unknown"):
                raise ValueError("Invalid completion state")
            self._records[key] = Reservation(owner, state, deepcopy(payload))

    async def release(self, key: str, owner: str) -> None:
        with self._lock:
            current = self._records.get(key)
            if current is not None and current.state == "reserved" and current.owner == owner:
                del self._records[key]

    async def reconcile(self, key: str, state: Literal["succeeded", "failed"], payload: dict | None = None) -> None:
        with self._lock:
            current = self._records.get(key)
            if current is None or current.state not in ("unknown", "sent") or state not in ("succeeded", "failed"):
                raise ValueError("Invalid reconciliation transition")
            self._records[key] = Reservation(current.owner, state, deepcopy(payload))
