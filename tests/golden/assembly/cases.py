"""Replay inputs. Times are milliseconds relative to the start of each case."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    at: int
    actor: str
    op: str
    payload: dict = field(default_factory=dict)
    input_first: bool = False


@dataclass(frozen=True)
class Case:
    name: str
    events: tuple[Event, ...]
    end: int
    initial: dict = field(default_factory=dict)


def frame(at, op, **payload):
    return Event(at, "transport", op, payload)


CASES = [
    Case("orphan_final", (frame(0, "final", text="please help with my booking"),), 100),
]
