"""Provider notification that a bounded final-transcript retry was exhausted."""

from dataclasses import dataclass

from pipecat.frames.frames import SystemFrame


@dataclass
class STTFinalMissingFrame(SystemFrame):
    generation: int = 0
    #: The speech that produced no final began and ended while a reply (or
    #: its tail on the line) was audible. Set by the realtime adapter; the
    #: legacy adapter leaves it False.
    during_reply: bool = False
    #: The last partial text passed on for that speech ("" when none): what
    #: the recogniser had heard when the final went missing.
    heard: str = ""
