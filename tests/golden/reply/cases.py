"""One decided reply and the transport inputs which accompany it."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Case:
    name: str
    entry: str = "_generate_reply"
    text: str = "What are the opening hours?"
    streams: tuple = (((40, "Nine to six."),),)
    args: dict = field(default_factory=dict)
    setup: dict = field(default_factory=dict)
    events: tuple = ()
    end: int = 1000


CASES = [Case("plain_stream", streams=(((40, "Nine "), (80, "to six.")),))]
