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
    #: The source vouches that the episode was local speech and says what
    #: was heard in it: when it cut the reply, or words were heard and lost,
    #: the recovery may wait for the line to fall quiet instead of being
    #: dropped because audio is still playing. Set by the realtime adapter;
    #: the legacy adapter leaves it False and keeps its behaviour.
    recover_when_quiet: bool = False
