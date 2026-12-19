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
    #: The sequence number of the last final the source had passed on when
    #: it reported (realtime adapter; None otherwise): a final up to it was
    #: already accounted for, so its words are earlier words, never the
    #: answer to this loss.
    last_final_seq: int | None = None


@dataclass
class STTFinalMissingRevisedFrame(SystemFrame):
    """Later evidence about an episode already reported missing (same
    ``generation``), not a new report: ``heard`` is what is left of its
    words now, and ``answered`` says a result of the recogniser reached all
    of it after all (the bot's own words came back). Sent by the realtime
    adapter; a recovery still waiting for the episode is weighed again."""

    generation: int = 0
    during_reply: bool = False
    heard: str = ""
    answered: bool = False
    #: The speech that started after it had no sound at all: it superseded
    #: nothing, and the episode's recovery may stand again.
    restore: bool = False
