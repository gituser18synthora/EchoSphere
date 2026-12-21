"""Sarvam realtime STT (``/speech-to-text-realtime/ws``) behind a flag.

Pipecat ships ``SarvamRealtimeSTTService`` for Sarvam's newer realtime socket
(1.13 added the ``keyterms`` handshake, backoff reconnect and ``language``
in place of ``language_code``). Compared with the legacy ``/speech-to-text/ws`` streaming socket our
``EndpointedSarvamSTTService`` adapter uses, the realtime endpoint:

- emits true ``transcript.partial`` events during speech (the legacy socket
  only ever produces a segment final, which is why the legacy adapter has to
  flush the socket periodically to confirm a barge-in);
- takes its turn boundaries either from the client (``endpointing="manual"``:
  the pipeline's VAD frames become ``speech_start`` / ``speech_end``) or from
  Sarvam's own VAD (``endpointing="vad"``);
- marks every final ``finalized``, so the turn-stop strategy's bounded wait
  ends the moment the final arrives, exactly as with the legacy adapter;
- serves exactly two models, ``saaras:v3-realtime`` and ``saaras:v4``;
- accepts ``keyterms`` as a JSON array query parameter for ``saaras:v4`` and,
  unlike the legacy socket, ENFORCES the contract at the handshake (probed
  2026-10-06: close code 4000 for keyterms on ``saaras:v3-realtime``, for 51
  terms and for a 65-character term). The shared rule set in
  ``shared.providers.stt.sarvam_keyterms`` already keeps us inside it.

Two things measured on 2026-10-06 shape this adapter beyond upstream:

- **Manual endpointing only hears audio from ``speech_start`` on** (a few
  hundred ms of server pre-roll at most). Pipecat sends ``speech_start`` on
  ``VADUserStartedSpeakingFrame``, i.e. after Silero's ``start_secs`` and the
  caller-audio gate's sustained-speech requirement — late enough during a
  barge-in to lose the first word(s) ("Zepto se mera order…" came back as
  "Order abhi tak nahi aaya hai"). So this adapter keeps an utterance OPEN at
  all times: ``speech_start`` right after ``session.begin`` and again right
  after every ``speech_end``. Probed: a duplicate ``speech_start`` is
  harmless, 8 s of open silence before speech is fine, and back-to-back
  utterances each get their own final (190–280 ms after ``speech_end``).
- **Partials are not a stability reference.** Sarvam decodes partials before
  language/script normalisation (Roman-script or English running text for a
  Devanagari final), so the brain's interim-agreement score read them as an
  unstable transcript and, combined with bot-audio overlap, rejected every
  barge-in segment. Partials are tagged so they feed the client UI and the
  barge-in word gate only.

Since 2026-10-23 the adapter also guards the always-open utterance against
the bot's own echo and against silence hallucination, and lets a transcript
through only with VAD evidence — see the constants below and
``voice_runtime.spoken_text``. ``build_stt_service`` pins a single-language
bot's language on this socket and forces ``mode=transcribe``: with
``language_code=auto`` the server renders Hindi speech as English.

Since 2026-12-19 (probed against the live socket with synthetic speech) the
adapter is the one place where the socket and the pipeline's own voice
activity meet, in both endpointing modes:

- **One owner.** The pipeline's VAD, its start/stop strategies and the brain
  decide every turn. Sarvam supplies text. Its ``vad.speech_start`` /
  ``vad.speech_end`` events (``endpointing="vad"`` only; the server sends
  none under ``manual``) are read here as evidence and are never broadcast
  as proposed turn boundaries: those write the same controller flag the
  local VAD writes, and the two then disagree about one turn.
- **Attribution.** Every partial and final carries ``utterance_idx`` and
  ``speech_start_s`` / ``speech_end_s`` in seconds of audio sent on the
  session. The adapter keeps a ledger of local speech spans with the audio
  positions it sent for each and attributes a transcript to the span whose
  audio it covers, so a late final is never taken for the next utterance
  and a result of an old connection is never taken for the new one.
- **The manual wire is the adapter's.** It alone sends ``speech_start`` and
  ``speech_end``; a repeated VAD edge changes nothing; an utterance that got
  no audio is not closed (the server answers that with ``transcriber_error``,
  and an utterance of exact zeros with an invented word).
- **Native endpointing** keeps one audio clock (silence included, which the
  server needs to end an utterance: with nothing sent, no final came for
  3 s) and, when local speech ends, sends the server's silence window at
  once, so the final is as prompt as under ``manual`` (50-110 ms).

Enabled by ``SARVAM_REALTIME_STT=true`` (``shared.config.Settings``); the
pipeline falls back to the legacy adapter for a model the realtime endpoint
does not serve. Default OFF: this is an evaluation path.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService

from voice_runtime.sarvam_stt import _MISSING_FINAL_RETRY_S, _PRECONNECT_BUFFER_S
from voice_runtime.spoken_text import echo_words
from voice_runtime.spoken_text import _HARD as _HARD_BOUNDARY
from shared.orchestration.deterministic_answers import contact_check_only
from voice_runtime.stt_recovery import STTFinalMissingFrame, STTFinalMissingRevisedFrame

from shared.providers.stt.sarvam_keyterms import (
    normalize_keyterms,
    supports_keyterms,
)

logger = logging.getLogger(__name__)

#: Bot-configured Sarvam STT model → the name the realtime endpoint serves.
#: ``saaras:v3`` has a dedicated realtime build; ``saaras:v4`` is the same
#: name on both sockets (the endpoint rejects ``saaras:v4-realtime``).
REALTIME_MODEL_FOR: dict[str, str] = {
    "saaras:v3": "saaras:v3-realtime",
    "saaras:v3-realtime": "saaras:v3-realtime",
    "saaras:v4": "saaras:v4",
}

ENDPOINTING_MODES = ("manual", "vad")
STREAM_TYPES = ("balanced", "fast")

# What the always-open utterance must NOT be fed, and which transcripts may
# leave the adapter (measured 2026-10-23 by replaying live call
# cv_a3f4eee0d0d2's audio into the realtime socket):
#
# - Digital silence hallucinates. The caller-audio gate passes exact zeros
#   while it is shut; on an open utterance the server decoded 18 s of zeros
#   into partials ("However, whatever happens, happens...") from 4 s on and
#   a server-initiated FINAL at ~18 s, in a random language. Live, that final
#   (2 words, Tamil) confirmed a barge-in and cut the reply mid-sentence; its
#   partials landed in the caller's next turn as English junk. Zero frames
#   are therefore never sent; while nothing is sent the socket is kept alive
#   with Sarvam's ping instead of padding audio.
# - While the bot speaks (and for ``_ECHO_TAIL_S`` after it stops — the
#   reply keeps echoing on a phone leg) audio goes to the socket only while
#   Silero reports caller speech; the guarded audio of its onset (at least
#   ``_PRE_VAD_RING_S``, more for a longer speech confirmation) is sent
#   first so the gate's pre-roll (first syllable) survives.
# - A transcript leaves the adapter only with VAD evidence: the caller is
#   speaking now, or a ``speech_end`` we sent is still awaiting its final.
#   Anything else is the server's own invention and never reaches the
#   barge-in word gate or the brain.
# - In the echo window a transcript that is mostly the bot's recently spoken
#   words (voice_runtime.spoken_text) is the bot's own voice and is dropped.
_ECHO_TAIL_S = 0.6
_PRE_VAD_RING_S = 0.4
# Speech is confirmed only after Silero's ``start_secs`` of it (0.1-1.0 s,
# shared.turn_detection; the gate's pre-roll is replayed inside that time):
# the onset kept under the bot must cover it, or the words that proved the
# speech are lost. ``_PRE_VAD_RING_S`` is the floor: what the default
# 0.2 s confirmation needs.
_ONSET_MARGIN_S = 0.2
_PENDING_FINAL_S = 2.5
_SILENT_PING_S = 8.0
# A local speech episode that ended and produced no words (an empty final,
# or no final at all) is reported after the legacy adapter's total wait, so
# the brain's existing recovery for a lost final applies to this socket too.
_MISSING_FINAL_S = 2 * _MISSING_FINAL_RETRY_S
# Native endpointing: the server ends an utterance only after RECEIVING its
# silence window (``silence_duration_ms``, 1000 by default). The window plus
# this margin is sent as zeros the moment local speech ends. One audio
# message may hold at most 32000 bytes (probed: ``chunk_too_large``).
_NATIVE_SILENCE_DEFAULT_MS = 1000
_NATIVE_SILENCE_MARGIN_MS = 200
_MAX_AUDIO_MESSAGE_BYTES = 16000
# A transcript belongs to a span when it covers at least this much of it.
_MIN_ATTRIBUTION_S = 0.02
_SPANS_KEPT = 16
# The TTS router records a reply's text when it starts synthesising it, a
# little before its audio. Words recorded up to this long before the current
# stretch of bot audio began are that stretch's; older ones are an earlier
# reply's and are not evidence about speech over this one.
_ECHO_REFERENCE_LEAD_S = 3.0
# Native endpointing: the server may end an utterance while local speech goes
# on. When that speech then stops, another final is awaited only if this much
# audio followed the last one (less is the pause that ended the speech).
_SPLIT_REMAINDER_S = 1.0
# Marks of accepted audio (when it was captured, where it is on the wire):
# the pre-roll lookup, and when the audio a transcript covers was captured.
_MARKS_KEPT_S = 20.0

# One write to the socket may wait this long. A send returns at once unless
# the connection's buffer is full, so a longer wait is a peer that has
# stopped taking data: the connection is given up, not the call's audio path.
_WIRE_TIMEOUT_S = 3.0

# A provider utterance that is nobody's local speech.
_PROVIDER_ONLY = object()
# Positions a message supplied that cannot be a range of audio.
def _length_outside(ranges, covered) -> int:
    """The length of the union of ``ranges`` that no range of ``covered`` reaches."""
    def union(items):
        out: list[tuple[int, int]] = []
        for a, b in sorted(item for item in items if item[1] > item[0]):
            if out and a <= out[-1][1]:
                out[-1] = (out[-1][0], max(out[-1][1], b))
            else:
                out.append((a, b))
        return out

    cover = union(covered)
    return sum(
        (b - a) - sum(max(0, min(b, d) - max(a, c)) for c, d in cover)
        for a, b in union(ranges)
    )


_INVALID = object()
_NOT_IN_MESSAGE = object()


@dataclass(eq=False)
class _Span:
    """One episode of local voice activity and the audio accepted for it."""

    id: int
    epoch: int                      # connection its audio is on
    started_at: float
    start_pos: int                  # session audio bytes: where its audio begins
    stopped_at: float | None = None
    end_pos: int | None = None
    bot_overlap: bool = False       # the bot (or its tail) was audible during it
    began_under: bool = False       # ... already when it was detected
    onset_cut: bool = False         # its detected beginning was dropped (the held-audio bound)
    bot_from: float | None = None   # when that stretch of bot audio had begun
    voiced: bool = False            # it holds sound (not only the gate's silence)
    under_bot: bool = False         # the bot itself was speaking during it
    left_bot: bool = False          # ... and it also went on while the bot was not audible
    owed: bool = False              # closed, with audio no final has answered
    waited: bool = False            # the wait for its words is over
    finals: int = 0                 # finals passed on
    partials: int = 0               # partials passed on
    # ... and, per utterance (connection, index), its latest one: (text, the
    # audio it covers or None). That utterance's final retires it.
    heard_by: dict = field(default_factory=dict)
    echo: int = 0                   # finals dropped as the bot's own voice
    answers: int = 0                # finals of any kind, blank ones included
    blank: bool = False             # the server answered with no words
    reported_missing: bool = False
    reported: tuple | None = None   # (heard, answered) as last told to the brain
    answered: list = field(default_factory=list)   # audio ranges finals reached, on this connection
    lost: int = 0                   # longest stretch a connection that is gone took and never answered
    lost_tail: int = 0              # ... and the unanswered stretch that ran up to the connection's end
    lost_heard: int = 0             # ... and what of it the recogniser had heard words in
    pad_sent: int = 0               # native: silence sent after it so far
    sound_from: int | None = None   # where its first sound lies on this connection (None: not known yet)

    @property
    def heard(self) -> str:
        """What the recogniser heard in this speech that got no final: the
        latest partial of every utterance still without words, in order. A
        contact check of one utterance does not hide another's words."""
        texts = [text for text, _ in self.heard_by.values() if text.strip()]
        substantive = [text for text in texts if not contact_check_only(text)]
        if substantive:
            return " ".join(substantive)
        return texts[-1] if texts else ""      # contact checks only: one of them says so

    @property
    def covered_to(self) -> int:
        """How far into the connection's audio the finals so far reach."""
        return max((b for _, b in self.answered), default=0)
    led_by: Any = None              # native: provider utterance ended just before it
    lead_end: int | None = None     # ... where it ended: the span's audio before is the lead's
    lead_answered: bool = False     # ... and its words were passed on
    ref_from: float | None = None   # echo reference: words recorded from here
    ref: tuple | None = None        # ... fixed (with their times) when the speech ends


@dataclass(eq=False)
class _ProviderEpisode:
    """One utterance Sarvam's own VAD reported (native endpointing)."""

    idx: Any
    quiet: bool                     # the bot was never audible during it
    last_at: float
    first_at: float = 0.0           # when the server first reported it
    ended: bool = False
    end_pos: int | None = None
    end_s: float | None = None
    delivered: bool = False         # its final was passed on


def realtime_model_for(model: str | None) -> str | None:
    """The realtime-endpoint model for a configured one, or None if unserved."""
    return REALTIME_MODEL_FOR.get((model or "").strip().lower())


def normalize_endpointing(value: object) -> str:
    """``manual`` unless the setting explicitly says ``vad``."""
    text = str(value or "").strip().lower()
    if text in ENDPOINTING_MODES:
        return text
    if text:
        logger.warning(
            "sarvam-realtime: unknown SARVAM_REALTIME_ENDPOINTING %r; using 'manual'", value,
        )
    return "manual"


def normalize_stream_type(value: object) -> str:
    """``balanced`` unless the setting explicitly says ``fast``."""
    text = str(value or "").strip().lower()
    if text in STREAM_TYPES:
        return text
    if text:
        logger.warning(
            "sarvam-realtime: unknown SARVAM_REALTIME_STREAM_TYPE %r; using 'balanced'", value,
        )
    return "balanced"


def _onset_window(onset_s: Any) -> float:
    """How much audio before a local start is its onset, for a VAD that
    confirms speech after ``onset_s`` of it (None: the default)."""
    if isinstance(onset_s, bool) or not isinstance(onset_s, (int, float)) or not math.isfinite(onset_s):
        return _PRE_VAD_RING_S
    return max(_PRE_VAD_RING_S, min(max(float(onset_s), 0.0), 1.0) + _ONSET_MARGIN_S)


def _sound_span(audio: bytes) -> tuple[int, int] | bool:
    """Where a packet's sound is: (first sounding byte, end of the last), on
    sample boundaries; False when it is all zeros. An envelope: silence
    wholly inside it is not told apart."""
    lead = len(audio) - len(audio.lstrip(b"\x00"))
    if lead == len(audio):
        return False
    end = len(audio.rstrip(b"\x00"))
    return lead - lead % 2, end + end % 2


def _sounds_within(voiced: Any, at: int, upper: int, start: int, end: int) -> bool:
    """Whether the packet at ``[at, upper)`` (its mark's ``voiced``) has
    sound inside ``[start, end)``."""
    if not voiced:
        return False
    lo, hi = max(start, at) - at, min(end, upper) - at
    if hi <= lo:
        return False
    if not isinstance(voiced, tuple):
        return True                  # where in the packet is not known: all of it
    first, last = voiced
    return first < hi and last > lo


def _marks_from(marks: list, moved_by: int, handed: int) -> list:
    """Capture marks of the audio from position ``moved_by`` on (of
    ``handed`` bytes), renumbered from zero: a mark whose first part went
    out before keeps only the sound of the rest."""
    out = []
    ends = [mark[1] for mark in marks][1:] + [handed]
    for (when, at, under, voiced), end in zip(marks, ends):
        if end <= moved_by:
            continue                     # sent on the old connection
        if at < moved_by:
            out.append((when, 0, under, _span_without(voiced, 0, moved_by - at)))
            continue
        out.append((when, at - moved_by, under, voiced))
    return out


def _span_without(voiced: Any, lo: int, hi: int) -> Any:
    """A packet's sound span once its bytes ``[lo, hi)`` are gone (what
    follows moves down); False when no sound is left."""
    if not isinstance(voiced, tuple) or hi <= lo:
        return voiced
    first, last = voiced
    gone = hi - lo
    parts = [(a, b) for a, b in ((first, min(last, lo)), (max(first, hi) - gone, last - gone)) if b > a]
    if not parts:
        return False
    return parts[0][0], parts[-1][1]


class RealtimeSarvamSTTService(SarvamRealtimeSTTService):
    """``SarvamRealtimeSTTService`` under EchoSphere's turn ownership.

    Adds: session/error observability on the recorder; refusal to send
    ``keyterms`` to a model that rejects them; one ordered audio path with
    positions; local speech spans; transcript attribution and admission; the
    missing-final signal. ``mode`` and ``stream_type`` reach it through
    ``Settings``.
    """

    def __init__(
        self, *args, recorder=None, keyterms: list[str] | None = None,
        spoken_text=None, onset_s: float | None = None, **kwargs,
    ) -> None:
        terms = normalize_keyterms(keyterms)
        model = kwargs.get("settings").model if kwargs.get("settings") is not None else None
        if terms and not supports_keyterms(model):
            logger.warning(
                "sarvam-realtime: %d keyterm(s) configured but model %r does not "
                "support key-term biasing; not sent", len(terms), model,
            )
            terms = []
        # Upstream sends ``keyterms`` on the handshake whenever it is not None,
        # so an empty list must become None (never an empty JSON array).
        super().__init__(*args, keyterms=terms or None, **kwargs)
        self._recorder = recorder
        self._utterance_open = False
        self._reopen_count = 0
        # The audio path. Every byte accepted for the socket gets the next
        # position on this connection the moment it is accepted:
        #   sent ............ ``_audio_position_bytes`` (upstream's counter)
        #   waiting ......... ``_audio_buffer`` (less than one wire chunk, or
        #                     not sent yet), then ``_held_audio`` (accepted
        #                     while the socket or the utterance was not ready)
        #   ``_handed_bytes`` = sent + waiting.
        # One writer at a time puts it on the wire, in that order.
        self._held_audio = bytearray()
        self._held_dropped_bytes = 0
        self._handed_bytes = 0
        self._in_flight = b""                       # the audio message being written right now
        self._stalled_socket = None                 # a connection that stopped taking data
        self._wire_lock = asyncio.Lock()            # one per connection
        self._ends: deque[_Span] = deque()          # closed speech whose end is not on the wire yet
        # (captured at, position before, the bot or its tail was audible, it was not silence)
        self._marks: deque[tuple[float, int, bool, bool]] = deque()
        self._guarded_ranges: deque[tuple[int, int]] = deque(maxlen=16)   # kept onset sent later
        # The sound of audio captured with the bot (or its tail) audible, a
        # run at a time: (first sounding byte, end of the last, wire end of
        # its last packet, its words recorded from, captured by). It outlives
        # the marks: the server can hear it next to speech long after.
        self._under_ranges: deque[tuple[int, int, int, float | None, float]] = deque(maxlen=32)
        self._last_span_end_pos = 0
        self._last_span_stopped_at = -math.inf
        # Echo / silence guard state (see the module constants).
        self._spoken_text = spoken_text
        self._bot_speaking = False
        self._bot_stopped_at: float | None = None
        self._bot_stretch_at: float | None = None   # when the current stretch of bot audio began
        self._prev_stretch_at: float | None = None  # ... and the one before it
        # How far back speech confirmed now began: what is kept under the
        # bot, and what a new speech claims, covers its confirmation.
        self._onset_window = _onset_window(onset_s)
        self._stops: deque[float] = deque(maxlen=8)   # when the bot's audio stopped, latest last
        self._pre_vad_ring = bytearray()
        # (captured at, bytes, its words recorded from): what the bot was
        # saying when a piece was captured, whenever it is sent.
        self._ring_stamps: deque[tuple[float, int, float | None]] = deque()
        self._last_sent_at = time.monotonic()
        # The connection in use. A message of an earlier one is dropped.
        self._epoch = 0
        self._session_begun = False
        self._session_id: str | None = None
        self._retired_sessions: deque[str] = deque(maxlen=8)
        # Local speech: the open span and the closed ones of this connection.
        self._span: _Span | None = None
        self._spans: deque[_Span] = deque(maxlen=_SPANS_KEPT)
        self._span_seq = 0
        # Provider utterances: which local speech each belongs to, and which
        # already had their final (one per utterance, whatever its text).
        # A binding is firm when the audio (or a lead) made it, provisional
        # when it was a guess for a message that named no audio.
        self._idx_span: dict[Any, tuple[Any, bool]] = {}
        self._terminal: deque[tuple[int, Any]] = deque(maxlen=64)
        # The latest partial of an utterance, when it was the bot's sentence:
        # the bot's spoken numbers it vouches for (spoken_text.echo_match).
        self._message_proof: Any = _NOT_IN_MESSAGE
        # Finals passed on so far (each gets its number, reports carry the
        # last one): what a report already accounted for.
        self._final_seq = 0
        # Native: the latest partial of each utterance only the server heard
        # ((epoch, index) -> (text, positions)), for the local speech that
        # may claim it as its lead.
        self._provider_partials: dict[tuple, tuple] = {}
        self._partial_proof: dict[Any, frozenset] = {}
        # Audio whose words were passed on with no local speech (native).
        self._delivered_ranges: deque[tuple[int, int]] = deque(maxlen=8)
        # Native endpointing: utterances the server's own VAD reported
        # (``_provider_utterances``: whether the bot stayed quiet throughout).
        self._provider_utterances: dict[Any, bool] = {}
        self._provider_episodes: dict[Any, _ProviderEpisode] = {}
        self._missing_tasks: set = set()
        self._guard_stats = {
            "silence_skipped_ms": 0.0, "guarded_skipped_ms": 0.0, "pings": 0,
            "partials_dropped": 0, "finals_dropped": 0, "echo_dropped": 0,
            "stale_dropped": 0, "duplicate_finals": 0, "blank_finals": 0,
            "finals_missing": 0, "empty_spans": 0, "provider_only": 0,
            "provider_starts": 0, "silence_injected_ms": 0.0,
        }

    @property
    def keyterms(self) -> list[str]:
        """Key terms that WILL be sent on the handshake (saaras:v4 only)."""
        return list(self._keyterms or [])

    @property
    def endpointing(self) -> str:
        """``manual`` (the adapter marks the utterances) or ``vad`` (the
        server segments them). The pipeline's VAD owns the turn in both."""
        return self._endpointing

    @property
    def stream_type(self) -> str:
        return str(self._settings.stream_type)

    @property
    def _vad_open(self) -> bool:
        """Whether local voice activity is open right now."""
        return self._span is not None

    def service_metadata_frame(self):
        """Never ask for external turn strategies: under native endpointing
        upstream would hand the turn to Sarvam's VAD. The pipeline's own
        strategies decide in both modes."""
        return super(SarvamRealtimeSTTService, self).service_metadata_frame()

    # ── small helpers ───────────────────────────────────────────────────────

    def _bytes_per_s(self) -> int:
        return (self.sample_rate or 16000) * 2

    def _audio_ms(self, byte_count: int) -> float:
        return byte_count / self._bytes_per_s() * 1000.0

    def _echo_guarded(self, now: float | None = None) -> bool:
        """Whether the bot is speaking or stopped less than the echo tail ago."""
        if self._bot_speaking:
            return True
        if self._bot_stopped_at is None:
            return False
        return (now if now is not None else time.monotonic()) - self._bot_stopped_at < _ECHO_TAIL_S

    def _ready_for_audio(self) -> bool:
        if not self._is_websocket_open():
            return False
        return self._endpointing != "manual" or self._utterance_open

    def _reference_from(self) -> float | None:
        """From when recorded words belong to the bot audio now on the line."""
        if self._bot_stretch_at is None:
            return None
        start = self._bot_stretch_at - _ECHO_REFERENCE_LEAD_S
        if self._prev_stretch_at is not None:
            # Words recorded before the stretch before this one began were
            # played in it, or earlier: they are not what is playing now.
            start = max(start, math.nextafter(self._prev_stretch_at, math.inf))
        return start

    def _capture_reference_from(self) -> float | None:
        """From when recorded words can return in audio captured now: as for
        speech overlapping it (``_reference_from``), except after the latest
        stop of the bot's audio whose tail was over by now and since which
        every text credited is a reply of its own (none of it credited
        before that stop): nothing played before it can be in this audio.
        A pause inside the reply now playing proves nothing, so earlier
        stops are tried too. Without the replies' names, or with a reply
        going on across every such stop, the wider start stands."""
        start = self._reference_from()
        if start is None or self._spoken_text is None:
            return start
        now = time.monotonic()
        for stop in reversed(self._stops):
            # A pause inside the reply now playing proves nothing; an earlier
            # stop may still prove it a reply of its own.
            if now - stop >= _ECHO_TAIL_S and self._spoken_text.distinct_since(stop):
                return max(start, math.nextafter(stop, math.inf))
        return start

    def _mark_overlap(self, span: _Span) -> None:
        span.bot_overlap = True
        start = self._reference_from()
        if span.ref_from is None or (start is not None and start < span.ref_from):
            span.ref_from = start

    # ── audio in: the ring, positions, the waiting audio ────────────────────

    def _ring_audio(self, audio: bytes, now: float) -> None:
        """Keep the newest guarded audio: the onset if local speech follows."""
        self._pre_vad_ring.extend(audio)
        self._ring_stamps.append((now, len(audio), self._capture_reference_from()))
        # In whole samples: a bound that splits one would shift every later
        # sample by a byte (0.7 + 0.2 s is 0.8999... s in floating point).
        bound = int(round((self.sample_rate or 16000) * self._onset_window)) * 2
        excess = len(self._pre_vad_ring) - bound
        if excess > 0:
            self._trim_ring(excess)

    def _trim_ring(self, count: int) -> None:
        del self._pre_vad_ring[:count]
        while count > 0 and self._ring_stamps:
            at, size, ref_from = self._ring_stamps[0]
            if size <= count:
                self._ring_stamps.popleft()
                count -= size
            else:
                self._ring_stamps[0] = (at, size - count, ref_from)
                count = 0

    def _clear_ring(self) -> None:
        self._pre_vad_ring.clear()
        self._ring_stamps.clear()

    def _take_ring(self, now: float, window: float = _PRE_VAD_RING_S) -> list[tuple[float, bytes, float | None]]:
        """The kept audio that is still an onset, and nothing older, each
        piece with the time it was captured and the start of the bot's
        words then.

        Age is time on the line, silence included: audio kept while the bot
        spoke, followed by seconds of the gate's silence, is the bot's reply
        and not the start of what is said now. The capture time stays with
        the piece when it is sent, so sending it does not make it new.
        """
        stale = 0
        for at, size, _ in self._ring_stamps:
            if now - at <= window:
                break
            stale += size
        if stale:
            self._trim_ring(stale)
        pieces, offset = [], 0
        for at, size, ref_from in self._ring_stamps:
            pieces.append((at, bytes(self._pre_vad_ring[offset:offset + size]), ref_from))
            offset += size
        self._clear_ring()
        return pieces

    def _accept(
        self, audio: bytes, when: float, *, under: bool, guarded: bool = False, ref_from: float | None = None,
    ) -> None:
        """Give ``audio`` (captured at ``when``) the next positions on this
        connection and queue it. ``under``: the bot (or its tail) was audible
        when it was captured, saying the words recorded from ``ref_from``.
        ``guarded``: it was kept back and is sent later."""
        position = self._handed_bytes
        self._handed_bytes += len(audio)
        voiced = _sound_span(audio)
        self._marks.append((when, position, under, voiced))
        while self._marks and when - self._marks[0][0] > _MARKS_KEPT_S:
            self._marks.popleft()
        if guarded:
            self._guarded_ranges.append((position, self._handed_bytes))
        if under:
            self._note_under(position, voiced, when, ref_from)
        if voiced and self._span is not None and self._span.sound_from is None:
            self._speech_start(self._span, self._handed_bytes)
        if self._ready_for_audio():
            if self._held_audio:
                self._audio_buffer.extend(self._release_held_audio())
            self._audio_buffer.extend(audio)
        else:
            self._hold_audio(audio)

    def _note_under(self, position: int, voiced: Any, when: float, ref_from: float | None) -> None:
        """The packet accepted at ``position`` (its sound ``voiced``) met the
        bot. It joins the run before it when the two meet on the wire and
        belong to the same bot words, silent or not: a run is its first to
        its last sound, so silence at its edges never becomes a return, and
        fragmented sound of one reply stays one run. Silence starts none."""
        prev = self._under_ranges[-1] if self._under_ranges else None
        joins = prev is not None and prev[2] == position and prev[3] == ref_from
        if not voiced:
            if joins:
                self._under_ranges[-1] = (prev[0], prev[1], self._handed_bytes, ref_from, prev[4])
            return
        first, last = voiced if isinstance(voiced, tuple) else (0, self._handed_bytes - position)
        if joins:
            self._under_ranges[-1] = (prev[0], position + last, self._handed_bytes, ref_from, max(prev[4], when))
        else:
            self._under_ranges.append((position + first, position + last, self._handed_bytes, ref_from, when))

    def _hold_audio(self, audio: bytes) -> None:
        self._held_audio.extend(audio)
        cap = int((self.sample_rate or 16000) * 2 * _PRECONNECT_BUFFER_S)
        excess = len(self._held_audio) - cap
        if excess > 0:
            at = self._handed_bytes - len(self._held_audio)
            del self._held_audio[:excess]
            self._held_dropped_bytes += excess
            self._remove_positions(at, excess)

    def _release_held_audio(self) -> bytes:
        held = bytes(self._held_audio)
        self._held_audio.clear()
        dropped, self._held_dropped_bytes = self._held_dropped_bytes, 0
        rate = self.sample_rate or 16000
        buffered_ms = round(len(held) / 2 / rate * 1000.0, 1)
        dropped_ms = round(dropped / 2 / rate * 1000.0, 1)
        logger.info(
            "sarvam-realtime: sending %.0f ms of caller audio held before the "
            "socket/utterance was ready (dropped %.0f ms beyond the %.0f s bound)",
            buffered_ms, dropped_ms, _PRECONNECT_BUFFER_S,
        )
        if self._recorder is not None:
            self._recorder.add_event(
                "stt_audio_buffered_before_connect",
                buffered_ms=buffered_ms, dropped_ms=dropped_ms,
            )
        return held

    def _local_spans(self):
        if self._span is not None:
            yield self._span
        yield from self._spans

    def _all_spans(self):
        """Every span that still has a place on this connection: the open
        one, the closed ones kept, and those whose end is not written yet
        (more of those may wait for the socket than are kept)."""
        seen = set()
        for span in (*self._local_spans(), *self._ends):
            if id(span) not in seen:
                seen.add(id(span))
                yield span

    def _remove_positions(self, at: int, count: int) -> None:
        """``count`` waiting bytes at ``at`` were dropped: what follows moves down."""
        def moved(position: int) -> int:
            return position if position <= at else max(at, position - count)

        marks, ends = list(self._marks), [m[1] for m in self._marks][1:] + [self._handed_bytes]
        self._handed_bytes -= count
        self._last_span_end_pos = moved(self._last_span_end_pos)
        self._marks = deque()
        for (when, position, under, voiced), end in zip(marks, ends):
            lo, hi = max(position, at), min(end, at + count)
            if lo <= position and hi >= end and end > position:
                continue                 # wholly dropped
            if hi > lo:
                voiced = _span_without(voiced, lo - position, hi - position)
            self._marks.append((when, moved(position), under, voiced))
        self._guarded_ranges = deque(
            ((moved(a), moved(b)) for a, b in self._guarded_ranges), maxlen=self._guarded_ranges.maxlen,
        )
        self._under_ranges = deque((
            (moved(lo), moved(hi), moved(end), ref, when) for lo, hi, end, ref, when in self._under_ranges
            if moved(hi) > moved(lo)
        ), maxlen=self._under_ranges.maxlen)
        self._delivered_ranges = deque(
            ((moved(a), moved(b)) for a, b in self._delivered_ranges), maxlen=self._delivered_ranges.maxlen,
        )
        for span in self._all_spans():
            if span.epoch != self._epoch:
                continue
            if at <= span.start_pos < at + count:
                # Its detected beginning is gone: what remains is not the
                # onset that was detected under the bot.
                span.began_under = False
                span.onset_cut = True
            span.start_pos = moved(span.start_pos)
            span.answered = [(moved(a), moved(b)) for a, b in span.answered]
            if span.end_pos is not None:
                span.end_pos = moved(span.end_pos)
            if span.sound_from is not None:
                # Its first sound dropped: the marks left say where sound starts now.
                span.sound_from = None if at <= span.sound_from < at + count else moved(span.sound_from)

    def _insert_positions(self, at: int, count: int, ending: _Span) -> None:
        """``count`` bytes of silence went out at ``at``, ahead of audio that
        was already waiting: what follows moves up."""
        def moved(position: int) -> int:
            return position + count if position >= at else position

        self._handed_bytes += count
        self._marks = deque((when, moved(position), under, voiced) for when, position, under, voiced in self._marks)
        # Half-open: what ends at the hole stays before it, what starts there
        # moves after it, and what crosses it is cut around it. The silence
        # is no part of any audio kept under the bot.
        guarded = deque(maxlen=self._guarded_ranges.maxlen)
        for a, b in self._guarded_ranges:
            if b <= at:
                guarded.append((a, b))
            elif a >= at:
                guarded.append((a + count, b + count))
            else:
                guarded.extend(((a, at), (at + count, b + count)))
        self._guarded_ranges = guarded
        runs = deque(maxlen=self._under_ranges.maxlen)
        for lo, hi, end, ref, when in self._under_ranges:
            if hi <= at:
                runs.append((lo, hi, end if end <= at else end + count, ref, when))
            elif lo >= at:
                runs.append((lo + count, hi + count, end + count, ref, when))
            else:
                runs.extend(((lo, at, at, ref, when), (at + count, hi + count, end + count, ref, when)))
        self._under_ranges = runs
        self._delivered_ranges = deque(
            ((moved(a), moved(b)) for a, b in self._delivered_ranges), maxlen=self._delivered_ranges.maxlen,
        )
        for span in self._all_spans():
            if span is ending or span.epoch != self._epoch:
                continue
            if span.sound_from is not None and span.sound_from >= at:
                span.sound_from += count
            if span.start_pos < at:
                continue
            span.start_pos += count
            span.answered = [(a + count, b + count) for a, b in span.answered]
            if span.end_pos is not None:
                span.end_pos += count
        self._last_span_end_pos = max(moved(self._last_span_end_pos), at + count)

    def _lookback_position(self, now: float, window: float = _PRE_VAD_RING_S) -> int:
        """Where the audio captured in the last ``window`` begins.

        By time on the line, not by bytes: audio sent seconds ago is not the
        onset of speech that starts now, however little was sent since.
        """
        position = self._handed_bytes
        for when, at, _, _ in reversed(self._marks):
            if now - when > window:
                break
            position = at
        return position

    def _quiet_audio_from(self, position: int) -> bool:
        """Whether sound captured with the bot not audible lies at or after
        ``position`` on this connection."""
        for _, at, under, voiced in reversed(self._marks):
            if at < position:
                break
            if voiced and not under:
                return True
        return False

    def _captured_under_bot(self, positions: tuple[int, int]) -> bool:
        """Whether any audio with sound in it from ``positions[0]`` to
        ``positions[1]`` was captured while the bot (or its tail) was
        audible. The gate's silence met nothing. Of the part older than the
        marks kept, only the runs captured under the bot are known: any of
        them there counts, whatever the marks kept say of the rest."""
        start, end = positions
        upper = self._handed_bytes
        for _, at, under, voiced in reversed(self._marks):
            if at < end and upper > start and under and _sounds_within(voiced, at, upper, start, end):
                return True
            if at <= start:
                return False
            upper = at
        return any(min(end, upper, run[1]) > max(start, run[0]) for run in self._under_ranges)

    def _last_sound(self, positions: tuple[int, int]) -> tuple[bool, float | None]:
        """When the last audio with sound in it from ``positions[0]`` to
        ``positions[1]`` was captured: ``(True, time)``; ``(True, None)``
        when the marks kept show only silence there; ``(False, None)`` when
        the range is older than the marks kept."""
        start, end = positions
        upper = self._handed_bytes
        for when, at, _, voiced in reversed(self._marks):
            # A packet at the edge of the range counts only if its sound
            # lies inside the range: silence then sound after the result's
            # end is not this result's sound.
            if at < end and upper > start and _sounds_within(voiced, at, upper, start, end):
                return True, when
            if at <= start:
                return True, None
            upper = at
        return False, None

    def _last_under_sound(self, positions: tuple[int, int]) -> float | None:
        """When the last sound from ``positions[0]`` to ``positions[1]``
        captured with the bot audible was captured, as far as the marks kept
        tell (None: none they know of)."""
        start, end = positions
        upper = self._handed_bytes
        for when, at, under, voiced in reversed(self._marks):
            if under and at < end and upper > start and _sounds_within(voiced, at, upper, start, end):
                return when
            if at <= start:
                return None
            upper = at
        return None

    def _capture_time(self, position: int) -> float | None:
        """When the audio that ends at ``position`` was captured (None when
        it is older than the marks kept)."""
        for when, at, _, _ in reversed(self._marks):
            if at < position:
                return when
        return None

    async def _keep_alive_while_silent(self, now: float) -> None:
        """Nothing new is being sent. An end that could not be written is
        tried again (silence may be all that follows the speech); otherwise
        ping so the server does not idle the socket out (upstream's keepalive
        only counts audio frames it never sees)."""
        if self._ends:
            await self._pump()
        if now - self._last_sent_at < _SILENT_PING_S or not self._ready_for_audio():
            return
        self._last_sent_at = now
        if await self._wire_event({"event": "ping"}):
            self._guard_stats["pings"] += 1

    async def run_stt(self, audio: bytes):
        if not audio:
            yield None
            return
        now = time.monotonic()
        native = self._endpointing == "vad"
        silent = not any(audio)
        if self._span is None and self._echo_guarded(now):
            # The bot's own reply on the line (or caller speech the local VAD
            # has not confirmed yet): keep the last bit for the onset.
            if silent:
                self._guard_stats["silence_skipped_ms"] += self._audio_ms(len(audio))
            else:
                self._ring_audio(audio, now)
                self._guard_stats["guarded_skipped_ms"] += self._audio_ms(len(audio))
            await self._keep_alive_while_silent(now)
            yield None
            return
        if silent and (not native or (self._span is None and not self._ready_for_audio())):
            # Manual: the gate's silence (exact zeros) is never fed to an open
            # utterance — the server invents text from it. Native: silence is
            # the server's clock, but there is none to keep for a socket that
            # is not there.
            self._guard_stats["silence_skipped_ms"] += self._audio_ms(len(audio))
            await self._keep_alive_while_silent(now)
            yield None
            return
        under = self._echo_guarded(now)
        if self._span is not None and not silent:
            self._span.voiced = True
            if not under:
                self._span.left_bot = True   # it goes on with the bot quiet
        for at, piece, ref_from in self._take_ring(now, self._onset_window):
            self._accept(piece, at, under=True, guarded=True, ref_from=ref_from)
            if self._span is not None:
                self._mark_overlap(self._span)
        self._accept(audio, now, under=under, ref_from=self._capture_reference_from() if under else None)
        await self._pump()
        yield None

    # ── audio out: one writer ───────────────────────────────────────────────

    def _is_websocket_open(self) -> bool:
        return self._websocket is not self._stalled_socket and super()._is_websocket_open()

    async def _send_json(self, payload: dict[str, Any]) -> bool:
        """Upstream's sender with a bound on the wait. False: it did not
        reach the socket, or the socket accepted it and did not take it in
        time — the connection is then given up (``_stalled_socket``)."""
        if not self._is_websocket_open():
            return False
        socket = self._websocket
        try:
            await asyncio.wait_for(socket.send(json.dumps(payload)), _WIRE_TIMEOUT_S)
        except asyncio.TimeoutError:
            self._give_up_connection(socket, str(payload.get("event")))
            return False
        return True

    def _give_up_connection(self, socket, event: str) -> None:
        """The peer stopped taking data. Nothing more is written to this
        connection (every further write would wait again, and the frame that
        waits is the call's audio path). Its transport is dropped, so the
        receive loop sees the connection end and upstream reconnects."""
        if socket is self._stalled_socket:
            return
        self._stalled_socket = socket
        logger.warning("sarvam-realtime: %s not taken by the socket in %.0f s; giving the connection up",
                       event, _WIRE_TIMEOUT_S)
        if self._recorder is not None:
            self._recorder.add_event("stt_realtime_write_stalled", wire_event=event, waited_s=_WIRE_TIMEOUT_S)
        abort = getattr(getattr(socket, "transport", None), "abort", None)
        if callable(abort):
            try:
                abort()
            except Exception:  # noqa: BLE001 — already gone
                logger.debug("sarvam-realtime: transport abort failed", exc_info=True)

    async def _send_audio_chunk(self, chunk: bytes):
        """Upstream's sender, counting only what reached this connection. A
        message the socket accepted and then did not drain in time counts:
        it was handed over, and is never sent a second time."""
        epoch, socket = self._epoch, self._websocket
        given_up = socket is self._stalled_socket
        sent = await self._send_json(
            {"event": "audio_input", "audio": base64.b64encode(chunk).decode("utf-8")}
        )
        if not sent and not given_up and socket is not None and socket is self._stalled_socket:
            sent = True                  # handed over; the wait for it was given up just now
        if sent and epoch == self._epoch:
            self._audio_position_bytes += len(chunk)
        return sent

    async def _wire_audio(self, chunk: bytes) -> bool:
        """Send one audio message; True only when it reached the connection
        this call started on."""
        socket, epoch = self._websocket, self._epoch
        if not self._is_websocket_open():
            return False
        try:
            sent = await self._send_audio_chunk(chunk)
        except Exception:  # noqa: BLE001 — the reconnect path owns the socket
            logger.debug("sarvam-realtime: audio not sent", exc_info=True)
            return False
        if sent is False or epoch != self._epoch or socket is not self._websocket:
            return False
        self._last_sent_at = time.monotonic()
        return True

    async def _wire_event(self, payload: dict[str, Any]) -> bool:
        socket, epoch = self._websocket, self._epoch
        try:
            sent = await self._send_json(payload)
        except Exception:  # noqa: BLE001 — the reconnect path owns the socket
            logger.debug("sarvam-realtime: %s not sent", payload.get("event"), exc_info=True)
            return False
        return bool(sent) and epoch == self._epoch and socket is self._websocket

    async def _open_utterance(self) -> None:
        """Manual endpointing: keep an utterance open so no audio is lost to
        the client VAD's start latency (see the module docstring)."""
        await self._pump()

    async def _pump(self) -> None:
        """Put what is waiting on the wire, in order. One writer at a time
        per connection: a second caller waits for the first and then finds
        its work done. A write still in flight on a connection that was
        replaced keeps that connection's lock, not this one's."""
        async with self._wire_lock:
            await self._pump_locked()

    async def _flush_audio_buffer(self):
        """Upstream's last drain before it closes the socket: what is
        waiting, within the message limit. The message being written is not
        in the buffer, so it is never sent twice."""
        while self._audio_buffer and self._is_websocket_open():
            chunk = bytes(self._audio_buffer[:_MAX_AUDIO_MESSAGE_BYTES])
            del self._audio_buffer[:len(chunk)]
            if not await self._wire_audio(chunk):
                break

    async def _pump_locked(self) -> None:
        epoch = self._epoch
        manual = self._endpointing == "manual"
        while epoch == self._epoch and self._is_websocket_open():
            if manual and not self._utterance_open:
                # An utterance is open at all times: right after
                # ``session.begin`` and right after every ``speech_end``.
                if not self._session_begun or not await self._wire_event({"event": "speech_start"}):
                    return
                self._utterance_open = True
                self._reopen_count += 1
                continue
            if self._held_audio:
                self._audio_buffer.extend(self._release_held_audio())
            sent_to = self._handed_bytes - len(self._audio_buffer)
            ending = self._ends[0] if self._ends else None
            if ending is not None and ending.end_pos <= ending.start_pos:
                # All of its audio was dropped while it waited for the
                # socket (the bound on held audio): there is no utterance to
                # end, and no words to wait for.
                self._ends.popleft()
                self._note_empty(ending)
                continue
            if ending is not None and ending.end_pos <= sent_to:
                if not await self._wire_span_end(ending, epoch):
                    return
                continue
            size = self._chunk_size_bytes()
            waiting = len(self._audio_buffer)
            if ending is not None:
                # Everything of the speech goes out before its end is marked.
                take = min(waiting, ending.end_pos - sent_to, size)
            elif waiting >= size:
                take = size
            else:
                return
            if take <= 0:
                return
            # Out of the buffer while it is being written: nothing else that
            # drains the buffer (upstream's flush at disconnect, the next
            # connection) can send it a second time.
            chunk = bytes(self._audio_buffer[:take])
            del self._audio_buffer[:take]
            self._in_flight = chunk
            try:
                sent = await self._wire_audio(chunk)
            except asyncio.CancelledError:
                if epoch == self._epoch:
                    # It was handed to the socket: cancelling the wait
                    # (shutdown) does not take it back.
                    self._in_flight = b""
                    self._audio_position_bytes += len(chunk)
                raise
            if epoch != self._epoch:
                return                       # settled when the connection was replaced
            self._in_flight = b""
            if not sent:
                self._audio_buffer[:0] = chunk
                return

    async def _wire_span_end(self, span: _Span, epoch: int) -> bool:
        """Tell the server the speech is over. Manual: ``speech_end`` (the
        writer re-opens at once). Native: the silence the server waits for.
        The speech stays first in line until all of it is written: a write
        that fails is tried again on the same connection before anything
        else goes out."""
        if self._endpointing == "manual":
            if not await self._wire_event({"event": "speech_end"}):
                return False
            self._ends.popleft()
            self._utterance_open = False
            return True
        window = getattr(self._settings, "silence_duration_ms", None)
        if isinstance(window, bool) or not isinstance(window, (int, float)) or window <= 0:
            window = _NATIVE_SILENCE_DEFAULT_MS
        ms = float(window) + _NATIVE_SILENCE_MARGIN_MS
        total = int(self._bytes_per_s() * ms / 1000.0) // 2 * 2
        while span.pad_sent < total:
            size = min(_MAX_AUDIO_MESSAGE_BYTES, total - span.pad_sent)
            # Generated padding, not caller input: it takes its positions on
            # the wire before it is written — the server may have it, and
            # answer inside it, while the write is still under way — and is
            # never anyone's speech. A write that did not reach this
            # connection gives them back.
            at = span.end_pos + span.pad_sent
            self._insert_positions(at, size, span)
            if not await self._wire_audio(b"\x00" * size):
                if epoch == self._epoch:
                    self._remove_positions(at, size)
                return False
            span.pad_sent += size
            self._guard_stats["silence_injected_ms"] += self._audio_ms(size)
        self._ends.popleft()
        return True

    # ── local speech ────────────────────────────────────────────────────────

    def _binding(self, idx: Any) -> Any:
        bound = self._idx_span.get(idx) if idx is not None else None
        return bound[0] if bound is not None else None

    def _open_span(self, now: float) -> bool:
        """Local speech started. A repeated start changes nothing."""
        if self._span is not None:
            return False
        lookback = self._lookback_position(now, self._onset_window)
        onset_kept = any(now - at <= self._onset_window for at, _, _ in self._ring_stamps)
        # Audio of the last moments that no local speech has claimed yet is
        # the beginning of this speech — whether or not more of it was kept
        # back under the bot (that part goes out next, right after it).
        start = unclaimed = max(self._last_span_end_pos, lookback)
        guarded = self._echo_guarded(now)
        self._span_seq += 1
        span = _Span(
            id=self._span_seq, epoch=self._epoch, started_at=now, start_pos=start,
            under_bot=self._bot_speaking, began_under=guarded,
            bot_from=self._bot_stretch_at if guarded else None,
            # ... and if any of it sounded while the bot was not audible, the
            # speech did not begin under the reply.
            left_bot=not guarded or self._quiet_audio_from(start),
            voiced=onset_kept or any(voiced and at >= start for _, at, _, voiced in self._marks),
        )
        if guarded or onset_kept or any(b > start for _, b in self._guarded_ranges):
            self._mark_overlap(span)
        if self._endpointing == "vad":
            self._take_lead(span, unclaimed)
        self._span = span
        if span.voiced:
            self._speech_start(span, self._handed_bytes)
        return True

    def _superseded(self, idx: Any, positions: tuple[int, int] | None) -> bool:
        """Native: whether what the server heard lies before local speech
        that came since — speech with sound in it — and is not that speech's
        leading part. It is then not what is being said now, for good:
        however late the server's own events for it arrive, and whether or
        not that local speech is still awaiting its words. By the audio when
        its end is known, by when the server first reported it otherwise."""
        episode = self._provider_episodes.get(idx)
        end = positions[1] if positions is not None else (
            episode.end_pos if episode is not None and episode.ended else None
        )
        for span in self._local_spans():
            if span.epoch != self._epoch or not span.voiced or (idx is not None and span.led_by == idx):
                continue
            if end is not None:
                if end <= span.start_pos:
                    return True
            elif episode is not None and episode.first_at <= span.started_at:
                return True
        return False

    def _take_lead(self, span: _Span, unclaimed: int) -> None:
        """Native: speech the server heard in the unclaimed moments just
        before the local start is the leading part of this speech, with its
        own final. The span begins after it. Speech the server began to hear
        before the previous local speech was over is that speech's, wherever
        the server says it ended; so is one already attributed to it."""
        lead_end = None
        for episode in reversed(list(self._provider_episodes.values())):
            end = episode.end_pos
            if (
                episode.idx is not None and episode.ended and end is not None
                and unclaimed < end <= self._handed_bytes
                and episode.first_at > self._last_span_stopped_at
                and not isinstance(self._binding(episode.idx), _Span)
            ):
                span.led_by = episode.idx
                span.lead_answered = episode.delivered
                self._idx_span[episode.idx] = (_PROVIDER_ONLY, True)
                lead_end = end
                heard = self._provider_partials.get((self._epoch, episode.idx))
                if heard is not None and not episode.delivered:
                    span.heard_by[(self._epoch, episode.idx)] = heard
                break
        for _, end in self._delivered_ranges:
            # Words already passed on for this very audio (the server's end
            # event may come later). Words for audio before the lead are not
            # the lead's.
            if unclaimed < end <= self._handed_bytes and (lead_end is None or end >= lead_end):
                span.lead_answered = True
                lead_end = max(lead_end or 0, end)
        if lead_end is not None:
            # The span keeps the lead's audio: it is answered when the lead's
            # words are passed on, and owed when they never come.
            span.lead_end = lead_end
        if span.lead_answered:
            for lo, hi in self._delivered_ranges:
                lo, hi = max(lo, span.start_pos), min(hi, self._handed_bytes)
                if hi > lo:
                    span.answered.append((lo, hi))   # only the audio the words reach

    async def _send_onset(self) -> None:
        """The audio kept while the bot spoke goes out the moment local
        speech starts — not with the next non-silent frame, which for a
        short word followed by the gate's silence never came."""
        for at, piece, ref_from in self._take_ring(time.monotonic(), self._onset_window):
            self._accept(piece, at, under=True, guarded=True, ref_from=ref_from)
        await self._pump()

    def _echo_views(self, span: _Span, positions: tuple[int, int] | None, now: float) -> list:
        """The bot's words a transcript of ``span`` is judged against: when
        sound captured under the bot lies in the audio it covers, what each
        run of it can hold (``_backed_views``) and nothing else; otherwise
        the speech's own (``_reference_for``)."""
        positions = self._judged_positions(span, positions)
        backed = self._backed_views(positions, span.ref or ()) if positions is not None else None
        return backed if backed is not None else [self._reference_for(span, positions, now)]

    def _reference_for(self, span: _Span, positions: tuple[int, int] | None, now: float) -> tuple:
        """The speech's own reference: the bot's words recorded for the audio
        that overlapped it, and no later than the audio the transcript
        covers that could hold them was captured."""
        entries = span.ref if span.ref is not None else self._spoken_text.entries_between(span.ref_from, now)
        moment = self._heard_by(positions, now)
        # The last words of the reply as they were then: words recorded or
        # completed later neither add evidence nor push it out.
        return () if moment is None else self._spoken_text.held_at(entries, moment)

    def _heard_by(self, positions: tuple[int, int] | None, now: float) -> float | None:
        """When the last sound a transcript covers that can hold the bot's
        words was captured: the last captured with the bot audible; with
        none the marks know of, the last at all (the onset detected under
        it). None: nothing but the gate's silence, which returns nothing.
        Without positions: now."""
        if positions is None:
            return now
        known, sounded = self._last_sound(positions)
        if known and sounded is None:
            return None
        under = self._last_under_sound(positions)
        if under is not None:
            return under             # a caller's later sound dates no return
        return sounded if sounded is not None else now

    def _backed_views(self, positions: tuple[int, int], kept=()) -> list | None:
        """For each run of sound captured under the bot inside ``positions``,
        in wire order (which is capture order: kept audio goes out before
        what follows it), the bot's words it can hold: those recorded from
        the start that held when it was captured, as far as the window at
        each of its captures there reached (a long reply's later words push
        none of them out), read as they were when its last sound there was
        (the run's end when the marks no longer say). The same words twice
        are one view. A reply none of whose sound is there is in none.
        None: no such run is known.

        A later run that reads on in the same sentence from where an earlier
        one ended is one text with it, read as it stood when the later sound
        was captured: an abbreviation or unit the continuation completed is
        read completed, never both ways (``_join_continuations``).

        ``kept``: the speech's own snapshot, taken when it ended: words the
        reference let go of since are still read from it."""
        start, end = positions
        spoken = self._spoken_text
        views: list = []
        for lo, hi, _, ref_from, captured_at in self._under_ranges:
            a, b = max(start, lo), min(end, hi)
            if b > a and self._captured_under_bot((a, b)):
                known, sounded = self._last_sound((a, b))
                moment = sounded if known and sounded is not None else captured_at
                serials = spoken.supported(ref_from, [*self._under_sound_times((a, b)), moment], kept)
                views.append((spoken.resolve(ref_from, serials, moment, kept), ref_from, moment))
        if not views:
            return None
        joined = self._join_continuations(views, kept)
        out: list = []
        for view in joined:
            if view not in out:
                out.append(view)
        return out

    def _under_sound_times(self, positions: tuple[int, int]) -> list[float]:
        """When each packet with sound inside ``positions`` that was captured
        with the bot audible was captured, as far as the marks kept tell."""
        start, end = positions
        marks = list(self._marks)
        uppers = [mark[1] for mark in marks[1:]] + [self._handed_bytes]
        return [
            when for (when, at, under, voiced), upper in zip(marks, uppers)
            if under and at < end and upper > start and _sounds_within(voiced, at, upper, start, end)
        ]

    def _join_continuations(self, views: list, kept=()) -> list:
        """``views`` (view, its words' start, its moment) in wire order, with
        each later view that goes on in the same sentence right where the
        view before it ended joined to it: the words of both, each read as
        it stood at the later moment, with no window taken again. So is one
        whose first new words replace the earlier view's last ones (``+40``
        read again as ``plus 40`` with its unit), even at a sentence start:
        one change of reading, the sentence edge kept; and one whose first
        new words replaced, at once, the words between (``+40`` and ``per``
        read again as ``plus 40 percent``, the earlier capture having held
        only ``+40``); and one with words of the same reply between, still
        said, that finish the earlier view's sentence
        (``completion_between``): a later view that starts a sentence of its
        own then stays apart, after the earlier one finished. One that holds
        nothing beyond the earlier view is left out (it would keep the older
        reading). Words two views share
        are read once, and a new sentence keeps its edge, by the matcher
        (``echo_match_returns``). ``kept``: see ``_backed_views``."""
        spoken = self._spoken_text
        out: list = []
        for view, floor, moment in views:
            if out and out[-1][0] and view and all(len(entry) > 4 for entry in (*out[-1][0], *view)):
                prev, prev_floor, prev_moment = out[-1]
                had = {entry[3] for entry in prev}
                has = {entry[3] for entry in view}
                if has <= had:
                    continue                 # nothing beyond what the earlier view holds
                last, first_new = prev[-1][3], min(has - had)
                lo = None if prev_floor is None or floor is None else min(prev_floor, floor)
                at = max(prev_moment, moment)
                opens = next(entry for entry in view if entry[3] == first_new)[4] == _HARD_BOUNDARY
                if (
                    0 <= last < first_new and spoken.replaced_between(lo, last, first_new, kept)
                    and (not opens or not spoken.resolve(lo, {last}, at, kept))
                ):
                    out[-1] = (spoken.resolve(lo, had | has, at, kept), lo, at)
                    continue
                # Words still said between them that finish the earlier view's
                # sentence: one known reply, which the later view's floor
                # still holds. Its first word needs none of them, but the
                # earlier view without them is a sentence the bot never said
                # ("twenty" for "twenty six", "+40" for "+40 mm").
                found = spoken.completion_between(floor, last, first_new, at, kept) if 0 <= last < first_new else None
                if found is not None:
                    between, through = found
                    if through and not opens:
                        out[-1] = (spoken.resolve(lo, had | between | has, at, kept), lo, at)
                        continue
                    # A sentence starts before the later view's words or with
                    # them: the earlier one is finished up to it, the later
                    # view stays apart, and the edge between them stays.
                    out[-1] = (spoken.resolve(lo, had | between, at, kept), lo, at)
            out.append((view, floor, moment))
        return [view for view, _, _ in out]

    def _gaps(self, span: _Span, upto: int | None = None) -> list[tuple[int, int]]:
        """The stretches of the span's audio on this connection (up to
        ``upto``) that no final has reached. A final answers the audio it
        covers and no other: a hole before a later answer stays open."""
        end = span.end_pos if span.end_pos is not None else self._handed_bytes
        if upto is not None:
            end = min(end, upto)
        at, gaps = span.start_pos, []
        for a, b in sorted(span.answered):
            if min(a, end) > at:
                gaps.append((at, min(a, end)))
            at = max(at, b)
        if end > at:
            gaps.append((at, end))
        return gaps

    def _longest_unanswered(self, span: _Span, upto: int | None = None) -> int:
        """The longest unbroken stretch of the span no final has reached,
        on this connection. Speech that went on from a connection that is
        gone continues the stretch that was open at its end."""
        gaps = self._gaps(span, upto)
        if gaps and gaps[0][0] == span.start_pos and not span.lost_tail:
            # The onset a new speech claims can begin with the gate's silence
            # (its pre-roll is replayed after the zeros it replaced): what was
            # proven silence ahead of the first sound is no speech.
            gaps[0] = (self._speech_start(span, gaps[0][1]), gaps[0][1])
        longest = 0 if gaps and gaps[0][0] == span.start_pos else span.lost_tail
        for a, b in gaps:
            longest = max(longest, b - a + (span.lost_tail if a == span.start_pos else 0))
        return longest

    def _speech_start(self, span: _Span, end: int) -> int:
        """Where the speech's sound begins on this connection (at most
        ``end``): past the gate's silence the marks proved ahead of its
        first sound. Kept on the speech once found, and moved with it, so it
        holds after the packet detail expires; history older than the marks
        is never taken for silence."""
        if span.sound_from is None:
            found = self._first_sound_from(span.start_pos, self._handed_bytes)
            if found is None:
                return span.start_pos
            if found >= self._handed_bytes:
                return min(found, end)   # only silence so far
            span.sound_from = found
        return min(max(span.start_pos, span.sound_from), end)

    def _first_sound_from(self, position: int, end: int) -> int | None:
        """Where the first sound at or after ``position`` lies (before
        ``end``), as far as the marks kept tell: ``end`` when they show only
        silence there, None when they do not reach back to ``position``."""
        marks = list(self._marks)
        uppers = [mark[1] for mark in marks[1:]] + [self._handed_bytes]
        if not marks or marks[0][1] > position:
            return None
        for (_, at, _, voiced), upper in zip(marks, uppers):
            if upper <= position or not voiced:
                continue
            if at >= end:
                break
            first, last = voiced if isinstance(voiced, tuple) else (0, upper - at)
            if at + last > position:
                return min(max(position, at + first), end)
        return end

    def _heard_unanswered(self, span: _Span, upto: int | None = None) -> int:
        """How much of the span's audio on its connection (up to ``upto``)
        the recogniser heard words in (the latest partial of an utterance
        that then got no words) and no final reached. Separate stretches add
        up: each is evidence of something said. Silence and pre-roll never
        count."""
        end = span.end_pos if span.end_pos is not None else self._handed_bytes
        if upto is not None:
            end = min(end, upto)
        # What a partial heard in the gate's silence ahead of the first sound
        # is no evidence: that silence is no speech.
        begin = span.start_pos if span.lost_tail else self._speech_start(span, end)
        heard = [
            (max(positions[0], begin), min(positions[1], end))
            for (epoch, _), (_, positions) in span.heard_by.items()
            if epoch == span.epoch and positions is not None
        ]
        return _length_outside(heard, span.answered)

    def _remainder_floor(self, span: _Span) -> int:
        """After a first answer (a final, the bot's echo, the leading part)
        only a real remainder counts; less is a pause in the speech or the
        one that ended it."""
        answered = bool(span.finals or span.echo or span.lead_answered)
        return int(self._bytes_per_s() * _SPLIT_REMAINDER_S) if answered else 0

    def _settle(self, span: _Span) -> None:
        """Whether closed speech still awaits words on this connection."""
        if span.end_pos is None or span.waited:
            return
        span.owed = span.voiced and bool(self._gaps(span)) and max(
            self._longest_unanswered(span), self._heard_unanswered(span),
        ) > self._remainder_floor(span)

    def _unheard(self, span: _Span) -> bool:
        """Whether the caller said something no final ever reached: on this
        connection, or on one that is gone (no final can come for that). One
        measure for both, so a reconnect neither hides a remainder nor makes
        one. Speech with no sound in it (only the gate's silence) owes
        nothing."""
        return span.voiced and max(
            span.lost, self._longest_unanswered(span), span.lost_heard + self._heard_unanswered(span),
        ) > self._remainder_floor(span)

    def _note_empty(self, span: _Span) -> None:
        span.owed = False
        self._guard_stats["empty_spans"] += 1
        if self._recorder is not None:
            self._recorder.add_event(
                "stt_realtime_empty_span", span=span.id,
                ms=round((span.stopped_at - span.started_at) * 1000.0),
            )

    def _close_span(self, now: float) -> _Span | None:
        """Local speech stopped. A stop with nothing open changes nothing."""
        span = self._span
        if span is None:
            return None
        self._span = None
        span.stopped_at = now
        span.end_pos = self._handed_bytes
        if span.bot_overlap and self._spoken_text is not None:
            # What the bot had been given to say by now. A later reply can
            # neither add evidence against this speech nor push it out.
            span.ref = self._spoken_text.entries_between(span.ref_from, now)
        self._last_span_end_pos = span.end_pos
        self._last_span_stopped_at = now
        self._spans.append(span)
        # Reserved before anything is sent: the final may answer at once.
        self._settle(span)
        return span

    async def _end_span(self, span: _Span) -> None:
        if not span.voiced:
            await self._restore_report(span)
        if span.end_pos <= span.start_pos:
            # No audio on this connection is this episode's (only the gate's
            # silence, or audio sent long before). Closing the utterance
            # would make the server fail or invent a word.
            if self._unheard(span):
                self._watch_for_final(span)
            else:
                self._note_empty(span)
            return
        self._ends.append(span)
        if span.voiced or span.owed or self._unheard(span):
            # Weighed at its deadline: words heard after the stop (a late
            # partial with no final) can still make it owed.
            self._watch_for_final(span)
        await self._pump()

    def _watch_for_final(self, span: _Span, delay: float | None = None) -> None:
        coro = self._report_missing_final(span, delay)
        try:
            task = self.create_task(coro)
        except Exception:  # noqa: BLE001 — not set up (a bare service in a test)
            coro.close()
            return
        self._missing_tasks.add(task)
        task.add_done_callback(self._missing_tasks.discard)



    async def _report_missing_final(self, span: _Span, delay: float | None = None) -> None:
        await asyncio.sleep(_MISSING_FINAL_S if delay is None else delay)
        owed, span.owed, span.waited = self._unheard(span), False, True
        if not owed or span.reported_missing:
            return                   # every part of it was answered
        if any(other.voiced for other in self._local_spans() if other.id > span.id):
            return                   # the caller has spoken again since (a start with no sound is not that)
        span.reported_missing = True
        self._guard_stats["finals_missing"] += 1
        logger.warning(
            "sarvam-realtime: no words for a local speech episode (%s)",
            "empty final" if span.blank else "no final",
        )
        if self._recorder is not None:
            self._recorder.add_event(
                "stt_final_missing", generation=span.id,
                waited_s=round(_MISSING_FINAL_S, 2), blank=span.blank,
            )
        # Speech that began and ended while the bot was audible is the kind
        # the brain leaves alone while the reply plays, unless it cut the
        # reply; it is told so, since the reply may have ended a moment ago.
        heard = span.heard
        await self.push_frame(STTFinalMissingFrame(
            generation=span.id, during_reply=span.under_bot and not span.left_bot,
            heard=heard, recover_when_quiet=True, last_final_seq=self._final_seq,
        ))
        # What changed while the report was on its way follows it, never
        # overtakes it.
        span.reported = (heard, False)
        await self._revise_reports()

    async def _restore_report(self, successor: _Span) -> None:
        """A local start that turned out to have no sound at all superseded
        nothing: the speech reported before it, still without words, may be
        recovered again (the brain set it aside when that start came)."""
        for span in reversed(list(self._all_spans())):
            if span.id >= successor.id or not span.voiced:
                continue                 # silent starts in between change nothing
            if span.reported is not None and self._unheard(span):
                await self.push_frame(STTFinalMissingRevisedFrame(
                    generation=span.id, during_reply=span.under_bot and not span.left_bot,
                    heard=span.reported[0], answered=False, restore=True,
                ))
            return                       # never across speech with sound

    async def _revise_reports(self, tell: bool = True) -> None:
        """Speech already reported missing whose evidence changed since: a
        result reached all of it after all (the bot's own words came back),
        or what had been heard in it was taken back. The brain decides what
        that does to a recovery still waiting for it. Not told after a final
        that was passed on: the caller's words themselves supersede the
        recovery there."""
        for span in list(self._all_spans()):
            if span.reported is None:
                continue
            evidence = (span.heard, not self._unheard(span))
            if evidence == span.reported:
                continue
            span.reported = evidence
            if not tell:
                continue
            await self.push_frame(STTFinalMissingRevisedFrame(
                generation=span.id, during_reply=span.under_bot and not span.left_bot,
                heard=evidence[0], answered=evidence[1],
            ))

    async def _stop_missing_watch(self) -> None:
        tasks, self._missing_tasks = list(self._missing_tasks), set()
        for task in tasks:
            if not task.done():
                await self.cancel_task(task)

    async def stop(self, frame):
        await self._stop_missing_watch()
        await super().stop(frame)

    async def cancel(self, frame):
        await self._stop_missing_watch()
        await super().cancel(frame)

    async def process_frame(self, frame, direction: FrameDirection):
        now = time.monotonic()
        span = None
        opened = False
        if isinstance(frame, BotStartedSpeakingFrame):
            if not self._echo_guarded(now):
                # A new stretch of bot audio.
                self._prev_stretch_at, self._bot_stretch_at = self._bot_stretch_at, now
            self._bot_speaking = True
            self._bot_stopped_at = None
            if self._span is not None:
                self._span.under_bot = True
                self._mark_overlap(self._span)
            for episode in self._provider_episodes.values():
                episode.quiet = False            # for good: it met bot audio
                self._provider_utterances[episode.idx] = False
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            self._bot_stopped_at = now
            self._stops.append(now)
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            opened = self._open_span(now)
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            span = self._close_span(now)
        # Upstream's own manual boundaries (``speech_start`` / ``speech_end``
        # on every VAD edge) are not used: the wire is this adapter's.
        await super(SarvamRealtimeSTTService, self).process_frame(frame, direction)
        if opened:
            await self._send_onset()
        elif span is not None:
            await self._end_span(span)

    # ── the connection ──────────────────────────────────────────────────────

    def _begin_connection(self) -> None:
        """Nothing of the previous connection carries over, except: the kept
        onset (never sent, no session's), and the audio of local speech that
        is still going on and was neither sent nor already answered."""
        if self._session_id:
            self._retired_sessions.append(self._session_id)
        self._session_id = None
        self._session_begun = False
        self._utterance_open = False
        self._wire_lock = asyncio.Lock()     # a write in flight keeps the old one
        self._last_span_end_pos = 0
        self._last_span_stopped_at = -math.inf
        for span in (*self._spans, *((self._span,) if self._span is not None else ())):
            if span.voiced:
                self._speech_start(span, self._handed_bytes)   # while the old marks still tell
        marks, guarded_ranges, under_ranges = list(self._marks), list(self._guarded_ranges), list(self._under_ranges)
        self._marks.clear()
        self._guarded_ranges.clear()
        self._under_ranges.clear()
        self._delivered_ranges.clear()
        self._ends.clear()
        self._idx_span.clear()
        self._partial_proof.clear()
        self._provider_partials.clear()
        self._provider_utterances.clear()
        self._provider_episodes.clear()
        self._speech_end_audio_position_s = None
        self._audio_position_bytes = 0
        # No final of the old session can come: closed speech is owed
        # nothing by the new one, and what was unanswered is reported when
        # its wait ends.
        for span in self._spans:
            span.lost = max(span.lost, self._longest_unanswered(span))
            span.lost_heard += self._heard_unanswered(span)
            span.lost_tail = 0
            span.start_pos = span.end_pos = 0    # none of it is on the new connection
            span.answered = []
            span.owed = False
        self._spans.clear()
        waiting = bytes(self._in_flight) + bytes(self._audio_buffer) + bytes(self._held_audio)
        self._in_flight = b""
        self._audio_buffer.clear()
        self._held_audio.clear()
        self._held_dropped_bytes = 0
        span = self._span
        if span is None:
            self._handed_bytes = 0     # line audio of the old connection is the old connection's
            return
        # The end of the speech still going on that was neither written nor
        # reached by a final: first on the new wire. Audio the old
        # connection got and did not answer cannot be sent again; the speech
        # remembers it, so its loss is reported if no words come.
        first_waiting = self._handed_bytes - len(waiting)
        answered_to = max(span.start_pos, span.covered_to)
        # Words heard in audio that goes out again on the new connection are
        # heard there again: only what will not be is lost.
        span.lost_heard += self._heard_unanswered(span, upto=max(first_waiting, answered_to))
        if first_waiting > span.start_pos:
            # What the old connection took of it and did not answer: the
            # stretch still open at its end goes on on the new one.
            tail = 0
            gaps = self._gaps(span, first_waiting)
            if gaps and gaps[0][0] == span.start_pos and not span.lost_tail:
                gaps[0] = (self._speech_start(span, gaps[0][1]), gaps[0][1])   # the silence ahead of it is no loss
            if not gaps or gaps[0][0] != span.start_pos:
                span.lost = max(span.lost, span.lost_tail)
            for a, b in gaps:
                size = b - a + (span.lost_tail if a == span.start_pos else 0)
                if b >= first_waiting:
                    tail = size
                else:
                    span.lost = max(span.lost, size)
            span.lost_tail = tail
        kept = waiting[max(0, answered_to - first_waiting):]
        self._audio_buffer.extend(kept)
        # When the kept audio was captured, and under what, stays known.
        moved_by = self._handed_bytes - len(kept)
        if kept:
            self._marks.extend(_marks_from(marks, moved_by, self._handed_bytes))
        for a, b in guarded_ranges:
            if b > moved_by:
                self._guarded_ranges.append((max(0, a - moved_by), b - moved_by))
        for lo, hi, end, ref, when in under_ranges:
            if hi > moved_by:
                self._under_ranges.append((max(0, lo - moved_by), hi - moved_by, max(0, end - moved_by), ref, when))
        for (epoch, idx), (_, positions) in list(span.heard_by.items()):
            if epoch == span.epoch and positions is not None and positions[1] > moved_by:
                # Heard on the old connection in audio that is sent again:
                # still evidence (text kept with the original), until answered.
                span.heard_by[(self._epoch, ("sent_again", idx))] = (
                    "", (max(positions[0], moved_by) - moved_by, positions[1] - moved_by),
                )
        self._handed_bytes = len(kept)
        if span.sound_from is not None:
            # On the new connection: its first sound moves with it, or went
            # to the old one (what is sent now goes on from sound).
            span.sound_from = span.sound_from - moved_by if span.sound_from >= moved_by else 0
        if moved_by > span.start_pos:
            # Its beginning is not on the new connection (sent to the old
            # one, or answered there and so not sent again): what is left is
            # not the onset that was detected under the bot.
            span.began_under = False
            span.onset_cut = True
        span.epoch = self._epoch
        span.start_pos = 0
        span.answered = []
        span.pad_sent = 0
        span.led_by = span.lead_end = None

    async def _reconnect_websocket(self, attempt_number: int) -> bool:
        # Invalidate first: whatever the old socket still delivers is stale.
        self._epoch += 1
        self._begin_connection()
        return await super()._reconnect_websocket(attempt_number)

    async def _receive_messages(self):
        """Upstream's receive loop, fenced by the connection it was started
        for: a message read after a reconnect belongs to the old session."""
        if not self._websocket:
            raise Exception("Websocket not connected")
        epoch = self._epoch
        async for message in self._websocket:
            if not isinstance(message, str):
                continue
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                logger.warning("sarvam-realtime: non-JSON server message ignored")
                continue
            if epoch != self._epoch:
                self._guard_stats["stale_dropped"] += 1
                continue
            await self._handle_message(data)

    # ── what the server says ────────────────────────────────────────────────

    def _positions(self, result: dict) -> Any:
        """The audio a transcript covers, in bytes sent on this session;
        None when it names none; ``_INVALID`` when what it names cannot be a
        range of audio (such a message is not an unpositioned one)."""
        start, end = result.get("speech_start_s"), result.get("speech_end_s")
        if start is None and end is None:
            return None
        first, last = self._audio_bytes(start), self._audio_bytes(end)
        if first is None or last is None or last <= first:
            return _INVALID              # no audio at all, or not a time on this session
        return first, last

    def _audio_bytes(self, seconds: Any) -> int | None:
        """A time on this session's audio, in bytes; None when the value
        cannot be one (not a number, negative, or too large to convert)."""
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            return None
        try:
            scaled = float(seconds) * self._bytes_per_s()
        except OverflowError:
            return None
        if not math.isfinite(scaled) or scaled < 0:
            return None
        # To the nearest whole sample (2 bytes): 4.02 s is 128640 bytes,
        # not int(128639.99999999999).
        return int(round(scaled / 2)) * 2

    def _beyond_this_connection(self, positions: tuple[int, int]) -> bool:
        """Whether a range reaches past the audio this connection was given
        (silence being written right now included)."""
        return positions[1] > self._handed_bytes + self._bytes_per_s() // 10

    @staticmethod
    def _utterance(result: dict) -> Any:
        idx = result.get("utterance_idx")
        return idx if isinstance(idx, (int, str)) and not isinstance(idx, bool) else None

    def _oldest_owed(self) -> _Span | None:
        for span in self._spans:
            if span.epoch == self._epoch and span.owed:
                return span
        return None

    def _oldest_unanswered(self, now: float) -> _Span | None:
        """The oldest closed speech of this connection whose utterance has
        had no final yet — the wire order of manual utterances — while a
        final for it is still accepted."""
        for span in self._spans:
            if (
                span.epoch == self._epoch and not span.answers and span.end_pos > span.start_pos
                and now - span.stopped_at <= _PENDING_FINAL_S
            ):
                return span
        return None

    def _span_by_positions(self, positions: tuple[int, int]) -> _Span | None:
        start, end = positions
        floor = int(self._bytes_per_s() * _MIN_ATTRIBUTION_S)
        best, best_overlap = None, 0
        candidates = [self._span] if self._span is not None else []
        candidates.extend(reversed(self._spans))
        for span in candidates:
            if span.epoch != self._epoch:
                continue
            high = span.end_pos if span.end_pos is not None else max(self._handed_bytes, end)
            overlap = min(end, high) - max(start, span.start_pos)
            if overlap >= min(floor, max(1, (high - span.start_pos) // 2)) and overlap > best_overlap:
                best, best_overlap = span, overlap
        return best

    def _span_for(
        self, idx: Any, positions: tuple[int, int] | None, is_final: bool, now: float,
    ) -> _Span | None:
        """The local speech a transcript belongs to, or None."""
        bound, firm = self._idx_span.get(idx, (None, False)) if idx is not None else (None, False)
        if positions is not None:
            # The audio it covers decides, also over an earlier binding: a
            # long utterance may run on into the next local speech, and
            # what looked like the leading part of local speech may be the
            # speech before it.
            span, firm = self._span_by_positions(positions), True
            if bound is _PROVIDER_ONLY and (span is None or (
                span.led_by == idx and span.lead_end is not None
                and positions[1] <= span.lead_end + int(self._bytes_per_s() * _MIN_ATTRIBUTION_S)
            )):
                # The leading part of that speech: its own utterance, which
                # answers the span's audio up to where it ended.
                return None
        elif firm:
            # Its utterance was identified before (the leading part of local
            # speech is its own utterance).
            return None if bound is _PROVIDER_ONLY else bound
        elif is_final and self._endpointing == "manual":
            # No positions. A manual final answers a closed utterance: the
            # oldest speech still awaiting one — before a guess made for a
            # partial, and before the speech going on.
            span = self._oldest_unanswered(now) or bound or self._span
        else:
            # Native, no positions: a provider end already known for this
            # utterance rules out local speech that began at or after it.
            episode = self._provider_episodes.get(idx) if idx is not None else None
            known_end = episode.end_pos if episode is not None and episode.ended else None
            span = next((
                candidate for candidate in (bound, self._span, self._oldest_unanswered(now))
                if candidate is not None and (known_end is None or candidate.start_pos < known_end)
            ), None)
        if idx is not None:
            if span is not None:
                if bound is _PROVIDER_ONLY:
                    for led in self._local_spans():
                        if led.led_by == idx and led is not span:
                            # It was not a lead after all: the audio it
                            # stood for is the speech's own again.
                            led.led_by = led.lead_end = None
                self._idx_span[idx] = (span, firm)
                while len(self._idx_span) > 32:
                    self._idx_span.pop(next(iter(self._idx_span)))
            else:
                self._idx_span.pop(idx, None)
        return span

    def _claimed_lead(self, idx: Any, positions: tuple[int, int] | None) -> _Span | None:
        """The local speech whose leading part this utterance is, or None. A
        result whose words end before that speech began is not its lead
        after all: the claim is dropped and the result judged anew."""
        if idx is None:
            return None
        for local in self._local_spans():
            if local.led_by == idx and local.epoch == self._epoch:
                if positions is not None and positions[1] <= local.start_pos:
                    local.led_by = local.lead_end = None
                    return None
                return local
        return None

    def _provider_only_ok(self, idx: Any, positions: tuple[int, int] | None, now: float) -> bool:
        """Native endpointing: text for which only the server heard speech
        counts when the bot was quiet throughout — as the legacy socket's own
        finals do — and when it is not standing in for local speech."""
        if self._endpointing != "vad":
            return False
        episode = self._provider_episodes.get(idx)
        if episode is None or not episode.quiet or self._echo_guarded(now):
            return False
        if self._superseded(idx, positions):
            return False                 # local speech came since: not what is said now
        if positions is not None:
            # How old it is is how old its audio is, whenever the server's
            # events for it came.
            heard_at = self._capture_time(positions[1])
            if heard_at is None or now - heard_at > _PENDING_FINAL_S:
                return False
            if self._captured_under_bot(positions):
                return False             # sound of its own range met the bot
            known, sounded = self._last_sound(positions)
            if not known:
                # No sound in what the marks still tell: whatever it heard
                # is older than them, however late its end. The server's
                # clock stood still in between (nothing was sent to it).
                return False
            if sounded is None:
                if positions[1] <= self._handed_bytes:
                    return False         # all of it the gate's silence: no one said it
            elif now - sounded > _PENDING_FINAL_S:
                return False             # its last sound is older than any final is awaited
        elif now - episode.last_at > _PENDING_FINAL_S:
            return False                 # an old utterance, not what is said now
        for local in (self._span, self._oldest_owed()):
            if local is not None and local.led_by != idx and local.voiced:
                # Local speech is going on or awaiting its words: an unrelated
                # utterance only the server heard cannot answer for it. A local
                # start with no sound yet (only the gate's silence) is not that.
                return False
        return True

    def _transcript_drop_reason(self, frame) -> str | None:
        """Why this transcript must not leave the adapter, or None."""
        now = time.monotonic()
        is_final = isinstance(frame, TranscriptionFrame)
        result = frame.result if isinstance(getattr(frame, "result", None), dict) else {}
        text = frame.text or ""
        positions = self._positions(result)
        idx = self._utterance(result)
        if positions is _INVALID:
            return "invalid_positions"   # it answers nothing and claims nothing
        if positions is not None and self._beyond_this_connection(positions):
            # It covers audio this connection never sent.
            self._guard_stats["stale_dropped"] += 1
            return "stale_connection"
        if (
            positions is not None and positions[1] <= self._handed_bytes
            and self._last_sound(positions) == (True, None)
        ):
            # Words for audio the marks show was nothing but silence: no one
            # said them, in either mode, however near local speech or a lead
            # lies. Like impossible positions, they claim nothing: a valid
            # final of the same utterance may still come, and what its
            # partials heard stays.
            return "no_vad_speech"
        claim = (self._epoch, idx)
        if idx is not None and claim in self._terminal:
            # One final per utterance, whatever its text: a replay or a
            # revision of one already answered starts nothing new.
            if is_final:
                self._guard_stats["duplicate_finals"] += 1
            return "duplicate_final"
        if is_final and idx is not None:
            self._terminal.append(claim)
        # Only the LATEST partial of the utterance speaks for its final: any
        # newer message of it, wherever it lands and whatever it says (blank,
        # malformed, a revision), took it out when it arrived.
        proof = self._partial_proof.pop(idx, None) if self._message_proof is _NOT_IN_MESSAGE else self._message_proof
        span = self._span_for(idx, positions, is_final, now)
        lead = self._claimed_lead(idx, positions) if span is None else None
        if lead is not None:
            # The leading part of local speech is that speech's: its expiry,
            # its own echo check by where its audio was captured (whatever
            # other speech is still owed or whether a bot start came before
            # its end), and what its partials heard.
            if lead.stopped_at is not None and now - lead.stopped_at > _PENDING_FINAL_S:
                return "no_vad_speech"
            met = self._captured_under_bot(positions) if positions is not None else lead.bot_overlap
            if met and self._spoken_text is not None and self._is_echo(
                lead, idx, positions, text, is_final, now, proof,
            ):
                if is_final:
                    self._retire_heard(idx)
                    lead.echo += 1
                    lead.answers += 1
                    self._answered(lead, positions)
                return "echo_text"
            self._guard_stats["provider_only"] += 1
            if is_final:
                self._retire_heard(idx)
                self._lead_delivered(idx, positions)
            else:
                self._note_partial(lead, idx, positions, text, now)
        elif span is None:
            if not self._provider_only_ok(idx, positions, now):
                return "no_vad_speech"
            self._guard_stats["provider_only"] += 1
            if is_final:
                self._retire_heard(idx)
                self._lead_delivered(idx, positions)
            elif idx is not None:
                # Words only the server heard, before any local speech: if
                # the next local speech claims them as its lead, they are its.
                self._provider_partials[(self._epoch, idx)] = (text, positions)
                while len(self._provider_partials) > 8:
                    self._provider_partials.pop(next(iter(self._provider_partials)))
        else:
            if span.stopped_at is not None and now - span.stopped_at > _PENDING_FINAL_S:
                return "no_vad_speech"
            if is_final:
                self._retire_heard(idx)
            if (
                self._spoken_text is not None
                # The audio THIS transcript covers must have met the bot's:
                # words spoken before the reply was audible, or after its
                # tail, are not its return, whatever else the speech met.
                and self._may_hold_return(span, positions)
                and self._is_echo(span, idx, positions, text, is_final, now, proof)
            ):
                if is_final:
                    span.echo += 1
                    span.answers += 1
                    self._answered(span, positions)
                return "echo_text"
            if is_final:
                span.finals += 1
                span.answers += 1
                self._answered(span, positions)
            else:
                self._note_partial(span, idx, positions, text, now)
        if is_final and idx is not None:
            # The identity the brain's duplicate and re-emission checks
            # already understand (voice_runtime.stt_events.final_event_key).
            result.setdefault("turn_index", idx)
        if is_final:
            # The local speech it answers (the generation its missing-final
            # report would carry): older words never pay a newer loss.
            owner = lead if lead is not None else span
            frame.speech_generation = owner.id if owner is not None else None
            self._final_seq += 1
            frame.final_seq = self._final_seq
            # The provider's utterance on THIS connection: two different ones
            # are never one cumulative re-emission, whatever the session name.
            frame.utterance_identity = (self._epoch, idx) if idx is not None else None
            # It answered part of reported speech, and a gap is still unheard.
            frame.leaves_owed = bool(owner is not None and owner.reported_missing and self._unheard(owner))
            if owner is None and positions is not None:
                # Speech only the server heard: when its last sound was
                # captured is the evidence that it is fresh.
                known, sounded = self._last_sound(positions)
                frame.sound_at = sounded if known else None
        return None

    def _retire_heard(self, idx: Any) -> None:
        """The utterance has its final (words, or the bot's echo): what its
        partials had heard is answered, wherever a partial had been placed.
        A result that is dropped as too old answers nothing and retires
        nothing."""
        for other in self._all_spans():
            other.heard_by.pop((self._epoch, idx), None)
        self._provider_partials.pop((self._epoch, idx), None)

    def _note_partial(self, span: _Span, idx: Any, positions: tuple[int, int] | None, text: str, now: float) -> None:
        """A partial passed on for ``span``: the latest one of an utterance
        is its best reading of what was heard."""
        span.partials += 1
        span.heard_by.pop((self._epoch, idx), None)
        if not self._bots_words_only(span, positions, text, now):
            span.heard_by[(self._epoch, idx)] = (text, positions)
            if span.waited and not span.reported_missing and self._unheard(span):
                # Its wait is over and nothing was owed then: these words,
                # still inside the window, make it owed now.
                self._watch_for_final(span, delay=0.0)

    def _lead_delivered(self, idx: Any, positions: tuple[int, int] | None) -> None:
        """Words only the server heard were passed on: local speech that
        follows at once does not await them again. The local owner is
        credited even when the server's episode left the cache."""
        episode = self._provider_episodes.get(idx)
        if episode is not None:
            episode.delivered = True
        end = positions[1] if positions is not None else (episode.end_pos if episode is not None else None)
        if end is None:
            # Nothing says where its words end: no further than the leading
            # part of the speech that claimed it, never the whole session.
            end = next((
                span.lead_end for span in self._local_spans() if span.led_by == idx and span.epoch == self._epoch
            ), None)
        if end is not None:
            self._delivered_ranges.append((
                positions[0] if positions is not None else 0, min(self._handed_bytes, end),
            ))
        for span in self._local_spans():
            if span.epoch == self._epoch and span.led_by == idx:
                span.lead_answered = True
                if span.lead_end is not None:
                    lo, hi = positions if positions is not None else (span.start_pos, span.lead_end)
                    end = span.end_pos if span.end_pos is not None else self._handed_bytes
                    lo, hi = max(lo, span.start_pos), min(hi, end)
                    if hi > lo:
                        span.answered.append((lo, hi))   # only the audio its words reach
                self._settle(span)

    def _met_the_bot(self, span: _Span, positions: tuple[int, int] | None) -> bool:
        """Whether the audio a transcript covers met the bot's audio: some of
        it was captured while the bot (or its tail) was audible, or it is the
        beginning of speech that was detected then (detection trails the
        sound by the VAD's start time). Without positions the whole speech
        stands for it."""
        if positions is None or self._captured_under_bot(positions):
            return True
        floor = int(self._bytes_per_s() * _MIN_ATTRIBUTION_S)
        if not (span.began_under and span.epoch == self._epoch and positions[0] <= span.start_pos + floor):
            return False
        # The return follows the bot's audio, it never comes before it: sound
        # known to be captured before that reply started did not meet it,
        # however late the speech in it was detected (silence after it
        # proves nothing).
        known, sounded = self._last_sound(positions)
        if not known:
            return True
        return sounded is not None and (span.bot_from is None or sounded >= span.bot_from)

    def _judged_positions(self, span: _Span, positions: tuple[int, int] | None) -> tuple[int, int] | None:
        """The audio a transcript of ``span`` is judged by: its own, or,
        without positions, all that is left of a speech whose detected
        beginning was lost (dropped while held, or taken by a connection
        that is gone) — that is all it can hold now."""
        if positions is None and span.onset_cut and span.epoch == self._epoch:
            end = span.end_pos if span.end_pos is not None else self._handed_bytes
            return (span.start_pos, end) if end > span.start_pos else None
        return positions

    def _may_hold_return(self, span: _Span, positions: tuple[int, int] | None) -> bool:
        """Whether a transcript of ``span`` may hold the bot's own words. The
        audio it covers decides, not only the speech's own: the server may
        have put audio captured under the bot, next to this speech on its
        clock, into the same utterance."""
        judged = self._judged_positions(span, positions)
        if judged is not None and self._captured_under_bot(judged):
            return True
        if positions is None and span.onset_cut:
            return False                 # what is left of it never met the bot
        return span.bot_overlap and self._met_the_bot(span, positions)

    def _is_echo(
        self, span: _Span, idx: Any, positions: tuple[int, int] | None,
        text: str, is_final: bool, now: float, proof: frozenset | None,
    ) -> bool:
        """Whether a transcript of speech that met the bot is the bot's own
        sentence and nothing else: one return, or pieces of several in the
        order their sound was captured (``SpokenTextReference.echo_match_returns``)."""
        views = self._echo_views(span, positions, now)
        vouched = self._spoken_text.echo_match_returns(text, views, whole=is_final)
        if not is_final:
            if vouched is not None:
                if idx is not None:
                    self._partial_proof[idx] = vouched
                    while len(self._partial_proof) > 32:
                        self._partial_proof.pop(next(iter(self._partial_proof)))
                span.heard_by.pop((self._epoch, idx), None)     # this utterance so far was the bot's sentence
            return vouched is not None
        if vouched is not None:
            return True
        # The final writes spoken numbers as digits; the partial before it
        # keeps the words. Digits are the recogniser's writing, and not the
        # caller's words, only for a number the latest partial of this very
        # utterance had as the bot's words, and only when they are that
        # whole number.
        return bool(proof) and self._spoken_text.echo_match_returns(
            text, views, numbers_as_spoken=proof, whole=True,
        ) is not None

    def _bots_words_only(
        self, span: _Span, positions: tuple[int, int] | None, text: str, now: float,
    ) -> bool:
        """Whether a partial that is passed on (too short or too loose to be
        called the bot's sentence) still holds nothing but the bot's words,
        in the order the bot said them and with their values
        (``SpokenTextReference.in_order``). Such a partial is not evidence
        that the caller said something; the bot's words in another order,
        or another number, are."""
        if self._spoken_text is None or not self._may_hold_return(span, positions):
            return False                 # its own audio never met the bot's: the same test as for a result
        return self._spoken_text.in_order(text, self._spoken_text.merged(*self._echo_views(span, positions, now)))

    def _answered(self, span: _Span, positions: tuple[int, int] | None) -> None:
        """A final (words, or the bot's echo) reached this far into the span."""
        start, reach = positions if positions is not None else (span.start_pos, self._handed_bytes)
        if span.end_pos is not None:
            reach = min(reach, span.end_pos)
        start = max(start, span.start_pos)
        if reach > start:
            span.answered.append((start, reach))
        self._settle(span)

    def _record_drop(self, reason: str, is_final: bool, text: str, language: object) -> None:
        self._guard_stats["finals_dropped" if is_final else "partials_dropped"] += 1
        if reason == "echo_text":
            self._guard_stats["echo_dropped"] += 1
        logger.info(
            "sarvam-realtime: dropped %s (%s): %r",
            "final" if is_final else "partial", reason, text[:80],
        )
        if self._recorder is not None and (is_final or reason == "echo_text"):
            self._recorder.add_event(
                "stt_realtime_transcript_dropped",
                reason=reason, final=is_final, words=len(text.split()),
                text=text[:120], language=str(language or ""),
                bot_speaking=self._bot_speaking, vad_open=self._vad_open,
            )

    async def push_frame(self, frame, direction: FrameDirection = FrameDirection.DOWNSTREAM):
        if isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame)):
            reason = self._transcript_drop_reason(frame)
            if reason is not None:
                self._record_drop(
                    reason, isinstance(frame, TranscriptionFrame), frame.text or "", frame.language,
                )
                await self._revise_reports()
                return
            if isinstance(frame, InterimTranscriptionFrame):
                setattr(frame, "_echosphere_stability_reference", False)
            else:
                # A final while the caller is still speaking is the server
                # splitting a long utterance, or the final of the speech
                # before this one: not the end of what is being said (same
                # marker the legacy adapter sets on its barge-in flush finals).
                setattr(frame, "_echosphere_mid_utterance", bool(self._vad_open))
                # Admitted here: whether it came in time is judged by this
                # moment, however long it then waits for the turn logic (a
                # re-read ahead of it); and an interruption must not drop it
                # from a queue on its way: the caller said it.
                frame.arrived_at = time.monotonic()
                frame.interruptible = False
            await super().push_frame(frame, direction)
            await self._revise_reports(tell=isinstance(frame, InterimTranscriptionFrame))
            return
        await super().push_frame(frame, direction)

    def _note_provider_speech(self, event: str, message: dict[str, Any]) -> None:
        """Sarvam's own VAD (native endpointing): evidence, never a turn."""
        now = time.monotonic()
        idx = self._utterance(message)
        if idx is None and event == "vad.speech_end":
            # An end that names no utterance ends the only one that is open.
            open_now = [e.idx for e in self._provider_episodes.values() if not e.ended and e.idx is not None]
            if len(open_now) == 1:
                idx = open_now[0]
        guarded = self._echo_guarded(now)
        episode = self._provider_episodes.get(idx)
        if episode is None:
            episode = self._provider_episodes[idx] = _ProviderEpisode(
                idx=idx, quiet=not guarded, last_at=now, first_at=now,
            )
            while len(self._provider_episodes) > 8:
                gone = next(iter(self._provider_episodes))
                self._provider_episodes.pop(gone)
                self._provider_utterances.pop(gone, None)
        elif episode.ended:
            return                         # its end is known: nothing later makes it newer
        episode.last_at = now
        if guarded:
            episode.quiet = False          # once the bot was audible, for good
        self._provider_utterances[idx] = episode.quiet
        if event == "vad.speech_start":
            self._guard_stats["provider_starts"] += 1
            self._speech_end_audio_position_s = None     # never the previous utterance's
            return
        episode.ended = True
        end = message.get("speech_end_s")
        end_pos = self._audio_bytes(end)
        if end_pos is not None:
            episode.end_s = float(end)
            episode.end_pos = end_pos
        else:
            episode.end_pos = self._audio_position_bytes
        self._speech_end_audio_position_s = episode.end_s

    def _note_final(self, message: dict[str, Any]) -> None:
        """Before upstream builds the frame: this utterance's own end (never
        the previous one's), and a final with no words."""
        idx = self._utterance(message)
        episode = self._provider_episodes.get(idx)
        self._speech_end_audio_position_s = (
            episode.end_s if episode is not None and episode.ended else None
        )
        if (message.get("text") or "").strip():
            return
        self._guard_stats["blank_finals"] += 1
        positions = self._positions(message)
        if positions is _INVALID or (positions is not None and self._beyond_this_connection(positions)):
            return                         # no audio of this connection: it answers nothing
        claim = (self._epoch, idx)
        if idx is not None:
            if claim in self._terminal:
                return
            self._terminal.append(claim)
            self._partial_proof.pop(idx, None)
        span = self._span_for(idx, positions, True, time.monotonic())
        if span is not None:
            span.answers += 1              # its utterance was answered, with no words
            if span.stopped_at is not None and not span.finals:
                span.blank = True

    def _stale_session(self, message: dict[str, Any]) -> bool:
        """A message that names a session other than the one in use."""
        session = message.get("request_id")
        if not isinstance(session, str) or not session:
            return False                 # transcripts of the live socket carry none
        if session in self._retired_sessions:
            return True
        return self._session_id is not None and session != self._session_id

    async def _handle_message(self, message: dict[str, Any]):
        event = message.get("event")
        if event == "session.begin":
            session = message.get("request_id")
            self._session_id = session if isinstance(session, str) and session else None
            self._session_begun = True
        elif self._stale_session(message):
            self._guard_stats["stale_dropped"] += 1
            text = (message.get("text") or "").strip()
            if event in ("transcript.partial", "transcript.final") and text:
                self._record_drop(
                    "stale_connection", event == "transcript.final", text, message.get("language"),
                )
            return
        if self._recorder is not None:
            if event == "session.begin":
                self._recorder.add_event(
                    "stt_realtime_session",
                    request_id=message.get("request_id"),
                    model=str(self._settings.model),
                    endpointing=self._endpointing,
                    stream_type=self.stream_type,
                    keyterms=len(self._keyterms or []),
                    always_open=self._endpointing == "manual",
                )
            elif event == "error":
                self._recorder.add_event(
                    "stt_realtime_error",
                    code=message.get("code"),
                    fatal=message.get("is_fatal"),
                    message=str(message.get("message") or "")[:200],
                )
            elif event == "session.end":
                self._recorder.add_event(
                    "stt_realtime_session_end",
                    audio_duration_s=message.get("audio_duration_s"),
                    audio_sent_ms=round(self._audio_ms(self._audio_position_bytes), 1),
                    **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in self._guard_stats.items()},
                )
        if event in ("vad.speech_start", "vad.speech_end"):
            # Read here, never broadcast: a proposed start or stop writes the
            # controller flag the local VAD writes.
            if self._endpointing == "vad":
                self._note_provider_speech(event, message)
            return
        if event in ("transcript.partial", "transcript.final"):
            # What the latest partial of this utterance vouched for belongs to
            # this message alone, whatever becomes of it: a blank one never
            # reaches a frame, a malformed one is dropped, a revision replaces it.
            idx = self._utterance(message)
            self._message_proof = self._partial_proof.pop(idx, None) if idx is not None else None
        if event == "transcript.final":
            self._note_final(message)
        elif event == "transcript.partial":
            episode = self._provider_episodes.get(self._utterance(message))
            if episode is not None and not episode.ended:
                episode.last_at = time.monotonic()       # the server still hears it
        try:
            await super()._handle_message(message)
        finally:
            self._message_proof = _NOT_IN_MESSAGE
        if event == "session.begin":
            await self._pump()
