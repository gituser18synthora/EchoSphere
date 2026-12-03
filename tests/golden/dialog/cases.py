"""Conversation inputs in milliseconds from call start."""
from dataclasses import dataclass, field


@dataclass
class Case:
    name: str
    events: list
    end: int
    bot: str = "plain"
    streams: tuple = ()
    setup: dict = field(default_factory=dict)


ANSWER = {"scope": "in_scope", "confidence": .95, "next_action": "answer"}


def final(at, text):
    return at, "final", {"text": text}


CASES = [
    Case("plain_two_turns", [
        final(0, "दुकान कब खुलती है"), (2000, "bot_start", {}), (4000, "bot_stop", {}),
        final(6000, "और रविवार को"),
    ], 12000, streams=([(40, "नौ बजे "), (60, "खुलती है।")], [(40, "रविवार को बंद है।")]),
         setup={"responses": [(120, ANSWER), (120, ANSWER)]}),
]
