"""Custom pipeline frames used between the brain and the TTS router.

Delivery markers queue in order with speech; completion notices travel upstream.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from pipecat.frames.frames import DataFrame, OutputAudioRawFrame, SystemFrame, TTSStoppedFrame


@dataclass
class TranscriptPlayoutFrame(DataFrame):
    """Provider-completed text queued behind its audio, consumed after output.

    This is transport-delivery evidence, not acknowledgement from the far end.
    An interrupted partial sentence without word alignment is never estimated.
    """
    context_id: str = ""
    text: str = ""
    complete: bool = False
    audio_bytes: int = 0
    sample_rate: int = 8000


@dataclass
class EchoPlayedFrame(DataFrame):
    """The output reached the first sound of a text of the bot's: queued
    by the output transport in front of that audio (see
    ``StreamingTTSRouter._reference_spoken``), it runs ``played`` once the
    audio ahead of it has been written. Cleared with the queue, it never
    runs: words that never played are no evidence of echo."""
    played: Any = None


@dataclass(eq=False)
class FillerAudioOwner:
    """One filler turn's identity, shared by its queued PCM and cancellation.

    Tokens are unique across calls and re-arms, even when turn numbers match.
    The event retires frames already in downstream processor/transport queues.
    """

    turn_id: int
    token: str = field(default_factory=lambda: uuid4().hex)
    cancelled: bool = field(default=False, init=False)
    cancelled_event: asyncio.Event = field(default_factory=asyncio.Event, init=False)

    def cancel(self) -> None:
        self.cancelled = True
        self.cancelled_event.set()


@dataclass
class FillerAudioRawFrame(OutputAudioRawFrame):
    """Plain output PCM with explicit ownership; never response TTS audio."""

    owner: FillerAudioOwner | None = None


@dataclass
class AmbienceAudioRawFrame(FillerAudioRawFrame):
    """Room sound the output transport writes while no bot audio is playing
    (voice_runtime.ambience).

    A filler frame on purpose: every serializer already sends tagged filler
    as its own packet — outside a reply's packet buffer and first-packet ramp
    on telephony, as a clearable ``filler_audio`` stream on the browser. It is
    created inside the transport and never enters the pipeline, so it never
    reaches the echo reference; the call recorder captures it at the wire.
    """

    # First room chunk after bot audio: a packetizing serializer may still
    # hold that audio's last partial packet, which must go out before it.
    flush_pending: bool = False


@dataclass
class FillerClearFrame(SystemFrame):
    """Discard only this owner's unplayed filler, ahead of response audio."""

    owner: FillerAudioOwner


@dataclass
class SwitchVoiceLanguageFrame(DataFrame):
    """Ask the TTS router to switch the active conversation locale.

    Emitted by the brain when the detected transcript language changes. The
    switch applies from the next bot reply; provider connections are reused
    where the mapping allows it.

    The language of the call is state, not speech: an interruption that
    clears what was queued to be spoken does not drop the switch.
    """

    language: str = ""
    interruptible: bool = field(default=False, init=False)


@dataclass
class TTSFlushHintFrame(DataFrame):
    """Ask the TTS router to flush buffered text mid-turn.

    Emitted by the brain when the LLM token stream pauses for longer than the
    configured interval, so already-buffered text starts rendering instead of
    waiting for the next sentence boundary.
    """

    reason: str = "llm_pause"


@dataclass
class STTEagerEndOfTurnFrame(DataFrame):
    """Provider predicts the caller's turn is over (not yet committed).

    Normalized from Deepgram Flux ``EagerEndOfTurn``. Carries the likely-final
    transcript so the brain can start SPECULATIVE orchestration work (decision
    prefetch) during the provider's end-of-turn confirmation window. Nothing
    speculative may produce audio: the turn is committed only by the final
    ``TranscriptionFrame`` (provider ``EndOfTurn``), and a following
    :class:`STTTurnResumedFrame` discards the speculation entirely.
    """

    text: str = ""
    language: str = ""


@dataclass
class STTTurnResumedFrame(DataFrame):
    """The caller kept talking after an eager end-of-turn prediction.

    Normalized from Deepgram Flux ``TurnResumed``. All speculative work started
    for the eager transcript must be cancelled — the utterance is still going
    and will be re-delivered in full with the real end of turn.
    """

    reason: str = "turn_resumed"


# Legacy ordered packet flush. Filler completion markers now include
# filler_owner: their PCM bypasses speech packet buffers, so serializers
# must not use those markers to flush unrelated speech.
AUDIO_FLUSH_MESSAGE_TYPE = "audio_flush"


@dataclass
class ReplyMarkerFrame(DataFrame):
    """Tag the bot reply that FOLLOWS this frame for delivery tracking.

    Emitted by the brain right before a reply's ``LLMFullResponseStartFrame``
    whenever it needs to know if that reply was actually heard in full. The
    TTS router attaches the marker to the reply's generation and answers with
    a :class:`ReplyTTSCompleteFrame` when the generation finishes (all audio
    delivered) — an interrupted generation never answers.
    """

    marker: int = 0


@dataclass
class ReplyTTSCompleteFrame(SystemFrame):
    """Upstream: the marked reply's synthesis finished and all audio was sent.

    A SystemFrame so it reaches the brain immediately (upstream frames are not
    queued behind audio). ``failed`` marks a generation that produced no
    audio; the brain then never counts the reply as heard.
    """

    marker: int = 0
    failed: bool = False
    # (chars, audio_seconds) per aggregated sentence and the sentence texts,
    # as in :class:`ReplyTTSInterruptedFrame`: a reply whose synthesis had
    # finished can still be cut while it PLAYS, and the brain then needs the
    # same facts to tell whether the closing question had started.
    sentences: list = field(default_factory=list)
    texts: list = field(default_factory=list)


@dataclass
class ReplyTTSInterruptedFrame(SystemFrame):
    """Upstream: the marked reply's synthesis was cut by a barge-in.

    ``sentences`` lists (chars, audio_seconds_delivered) per aggregated
    sentence in speaking order, so the brain can tell how many sentences had
    played by the time the caller spoke (a ticket readout whose facts played
    and only the closing question was cut WAS heard — cv_fd720f2e9024).
    """

    marker: int = 0
    sentences: list = field(default_factory=list)
    # The sentence texts exactly as they were sent to synthesis, same order
    # as ``sentences``: what the brain re-speaks when the caller did not hear
    # the part of the reply that asks the question.
    texts: list = field(default_factory=list)


@dataclass
class GreetingPlaybackFrame(TTSStoppedFrame):
    """Opening-only fence queued after its audio and final packet flush."""

    marker: int = 0


@dataclass
class GreetingPlayedFrame(SystemFrame):
    """The opening fence left the output queue; far-end hearing is unknown."""

    marker: int = 0


@dataclass
class WorkflowClosingFrame(TTSStoppedFrame):
    """Ordered farewell fence that flushes the transport's final partial PCM.

    A stop-control frame so segmented TTS services that omit their own stop
    still drain their audio and report bot-stopped before acknowledging it.
    This frame carries no hangup command and remains interruptible.
    """

    token: int = 0


@dataclass
class TransferFenceFrame(TTSStoppedFrame):
    """The same kind of ordered fence, behind a transfer announcement.

    Its acknowledgement (a ``WorkflowClosingPlayedFrame`` with this token;
    both fences draw from one counter) tells the brain that the announcement
    left the output queue. An interruption discards it with the audio. It
    carries no transfer command: the brain sends that itself, and only while
    the decision behind it stands.
    """

    token: int = 0


@dataclass
class WorkflowClosingPlayedFrame(SystemFrame):
    """Upstream acknowledgement after the farewell leaves the output queue."""

    token: int = 0
