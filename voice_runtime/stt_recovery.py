"""Provider notification that a bounded final-transcript retry was exhausted."""

from dataclasses import dataclass

from pipecat.frames.frames import SystemFrame


@dataclass
class STTFinalMissingFrame(SystemFrame):
    generation: int = 0
    #: The speech that produced no words began while a reply was playing.
    #: Set by the realtime adapter; the legacy adapter leaves it False.
    during_reply: bool = False
