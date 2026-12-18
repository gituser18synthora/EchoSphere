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
import json
import logging
import math
import time
from collections import deque
from dataclasses import dataclass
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
from voice_runtime.stt_recovery import STTFinalMissingFrame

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
#   Silero reports caller speech; the last ``_PRE_VAD_RING_S`` of guarded
#   audio is sent first so the gate's pre-roll (first syllable) survives.
# - A transcript leaves the adapter only with VAD evidence: the caller is
#   speaking now, or a ``speech_end`` we sent is still awaiting its final.
#   Anything else is the server's own invention and never reaches the
#   barge-in word gate or the brain.
# - In the echo window a transcript that is mostly the bot's recently spoken
#   words (voice_runtime.spoken_text) is the bot's own voice and is dropped.
_ECHO_TAIL_S = 0.6
_PRE_VAD_RING_S = 0.4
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


@dataclass
class _Span:
    """One episode of local voice activity and the audio sent for it."""

    id: int
    epoch: int                      # connection it was sent on
    started_at: float
    start_pos: int                  # session audio bytes: where its audio begins
    stopped_at: float | None = None
    end_pos: int | None = None
    bot_overlap: bool = False       # the bot (or its tail) was audible during it
    sent_bytes: int = 0
    owed: bool = False              # closed, and its final has not come
    finals: int = 0
    echo: int = 0                   # transcripts of it dropped as the bot's voice
    blank: bool = False             # the server answered with no words
    reported_missing: bool = False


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


class RealtimeSarvamSTTService(SarvamRealtimeSTTService):
    """Pipecat's realtime service behind EchoSphere's one turn owner.

    The connection, the handshake (``keyterms`` included), transcription and
    backoff reconnect are upstream's. This subclass refuses key terms for a
    model that does not support them (the endpoint closes the socket with
    code 4000 otherwise), owns what is sent to the socket and when (the
    always-open utterance under manual endpointing, the silence window under
    native endpointing), attributes every transcript to the local speech it
    belongs to, and records session facts. See the module docstring.
    """

    def __init__(
        self, *args, recorder=None, keyterms: list[str] | None = None,
        spoken_text=None, **kwargs,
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
        # Audio that arrives before the socket is open — and, under manual
        # endpointing, before the always-open utterance has been announced
        # (the server only transcribes audio sent after ``speech_start``) —
        # is held and sent with the first frame once both are true. Bounded.
        self._held_audio = bytearray()
        self._held_dropped_bytes = 0
        # Echo / silence guard state (see the module constants).
        self._spoken_text = spoken_text
        self._bot_speaking = False
        self._bot_stopped_at: float | None = None
        self._pre_vad_ring = bytearray()
        self._last_sent_at = time.monotonic()
        # The connection in use. A message read on an earlier one is dropped.
        self._epoch = 0
        # Local speech: the open span, the closed ones still worth knowing,
        # and the audio handed to the socket on this connection, in order.
        self._span: _Span | None = None
        self._spans: deque[_Span] = deque(maxlen=_SPANS_KEPT)
        self._span_seq = 0
        self._handed_bytes = 0
        self._utterance_bytes = 0
        self._last_span_end_pos = 0
        # Finals passed on, by (connection, utterance): a second identical one
        # is a replay.
        self._delivered: deque[tuple[int, Any, str]] = deque(maxlen=64)
        # Native endpointing: utterances the server's own VAD reported, and
        # whether the bot stayed quiet throughout each.
        self._provider_utterances: dict[Any, bool] = {}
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

    # ── the socket's audio ──────────────────────────────────────────────────

    async def _open_utterance(self) -> None:
        """Manual endpointing: keep an utterance open so no audio is lost to
        the client VAD's start latency (see the module docstring)."""
        if self._endpointing != "manual":
            return
        if await self._send_json({"event": "speech_start"}):
            self._utterance_open = True
            self._utterance_bytes = 0
            self._reopen_count += 1

    def _ready_for_audio(self) -> bool:
        if not self._is_websocket_open():
            return False
        return self._endpointing != "manual" or self._utterance_open

    def _hold_audio(self, audio: bytes) -> None:
        self._held_audio.extend(audio)
        cap = int((self.sample_rate or 16000) * 2 * _PRECONNECT_BUFFER_S)
        excess = len(self._held_audio) - cap
        if excess > 0:
            del self._held_audio[:excess]
            self._held_dropped_bytes += excess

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

    def _ring_audio(self, audio: bytes) -> None:
        self._pre_vad_ring.extend(audio)
        cap = int(self._bytes_per_s() * _PRE_VAD_RING_S)
        if len(self._pre_vad_ring) > cap:
            del self._pre_vad_ring[: len(self._pre_vad_ring) - cap]

    async def _keep_alive_while_silent(self, now: float) -> None:
        """Nothing is being sent: ping so the server does not idle the socket
        out (upstream's keepalive only counts audio frames it never sees)."""
        if now - self._last_sent_at < _SILENT_PING_S:
            return
        self._last_sent_at = now
        if await self._send_json({"event": "ping"}):
            self._guard_stats["pings"] += 1

    async def _feed(self, audio: bytes):
        """Hand audio to the socket, in order, and account for it."""
        self._handed_bytes += len(audio)
        self._utterance_bytes += len(audio)
        if self._span is not None:
            self._span.sent_bytes += len(audio)
        self._last_sent_at = time.monotonic()
        async for frame in super().run_stt(audio):
            yield frame

    async def run_stt(self, audio: bytes):
        if not audio:
            yield None
            return
        native = self._endpointing == "vad"
        silent = not any(audio)
        if silent and not native:
            # The gate's silence (exact zeros): never fed to the open
            # utterance — the server hallucinates text from it.
            self._guard_stats["silence_skipped_ms"] += self._audio_ms(len(audio))
            if self._ready_for_audio():
                await self._keep_alive_while_silent(time.monotonic())
            yield None
            return
        if not self._ready_for_audio():
            if not silent:
                self._hold_audio(audio)
            yield None
            return
        now = time.monotonic()
        if self._echo_guarded(now) and self._span is None:
            # The bot's own reply on the line (or caller speech Silero has
            # not confirmed yet): keep the last bit for the VAD onset.
            if silent:
                self._guard_stats["silence_skipped_ms"] += self._audio_ms(len(audio))
            else:
                self._ring_audio(audio)
                self._guard_stats["guarded_skipped_ms"] += self._audio_ms(len(audio))
            await self._keep_alive_while_silent(now)
            yield None
            return
        # Native endpointing takes the silence too: the server's clock is the
        # audio it receives, and it cannot end an utterance without it.
        prefix = b""
        if self._held_audio:
            prefix += self._release_held_audio()
        if self._pre_vad_ring:
            prefix += bytes(self._pre_vad_ring)
            self._pre_vad_ring.clear()
        async for frame in self._feed(prefix + audio):
            yield frame

    # ── local speech ────────────────────────────────────────────────────────

    def _open_span(self, now: float) -> bool:
        """Local speech started. A repeated start changes nothing."""
        if self._span is not None:
            return False
        if self._pre_vad_ring:
            # The kept onset goes out first: the span's audio begins there.
            start = self._handed_bytes
        else:
            # Unguarded audio was flowing: the onset is already on the wire.
            preroll = int(self._bytes_per_s() * _PRE_VAD_RING_S)
            start = max(self._last_span_end_pos, self._handed_bytes - preroll)
        self._span_seq += 1
        self._span = _Span(
            id=self._span_seq, epoch=self._epoch, started_at=now, start_pos=start,
            bot_overlap=self._echo_guarded(now),
        )
        return True

    async def _send_onset(self) -> None:
        """The audio kept while the bot spoke reaches the socket the moment
        local speech starts — not with the next non-silent frame, which for a
        short word followed by the gate's silence never came."""
        if not self._pre_vad_ring:
            return
        ring = bytes(self._pre_vad_ring)
        self._pre_vad_ring.clear()
        if not self._ready_for_audio():
            self._hold_audio(ring)
            return
        async for _ in self._feed(ring):
            pass

    def _close_span(self, now: float) -> _Span | None:
        """Local speech stopped. A stop with nothing open changes nothing."""
        span = self._span
        if span is None:
            return None
        self._span = None
        span.stopped_at = now
        span.end_pos = self._handed_bytes
        # Reserved before anything is sent: the final may answer at once.
        span.owed = span.end_pos > span.start_pos and (
            self._endpointing != "manual" or self._utterance_bytes > 0
        )
        self._last_span_end_pos = span.end_pos
        self._spans.append(span)
        self._pre_vad_ring.clear()
        return span

    async def _end_span_on_the_wire(self, span: _Span) -> None:
        if not span.owed:
            # Nothing went out for this episode (only the gate's silence, or
            # no socket). Closing the utterance would make the server fail or
            # invent a word; the utterance stays open.
            self._guard_stats["empty_spans"] += 1
            if self._recorder is not None:
                self._recorder.add_event(
                    "stt_realtime_empty_span", span=span.id,
                    ms=round((span.stopped_at - span.started_at) * 1000.0),
                )
        elif self._endpointing == "manual":
            await self._flush_audio_buffer()
            if self._utterance_open and await self._send_json({"event": "speech_end"}):
                # Re-open at once so the next utterance is captured from its
                # first sample.
                self._utterance_open = False
                await self._open_utterance()
        else:
            await self._flush_audio_buffer()
            await self._send_silence_window()
        self._watch_for_final(span)

    async def _send_silence_window(self) -> None:
        """Native endpointing: give the server the silence it waits for."""
        if not self._is_websocket_open():
            return
        window = getattr(self._settings, "silence_duration_ms", None)
        if isinstance(window, bool) or not isinstance(window, (int, float)) or window <= 0:
            window = _NATIVE_SILENCE_DEFAULT_MS
        ms = float(window) + _NATIVE_SILENCE_MARGIN_MS
        total = int(self._bytes_per_s() * ms / 1000.0) // 2 * 2
        sent = 0
        try:
            while sent < total:
                size = min(_MAX_AUDIO_MESSAGE_BYTES, total - sent)
                await self._send_audio_chunk(b"\x00" * size)
                sent += size
        except Exception:  # noqa: BLE001 — the reconnect path owns the socket
            logger.debug("sarvam-realtime: silence window not sent", exc_info=True)
        self._handed_bytes += sent
        self._last_sent_at = time.monotonic()
        self._guard_stats["silence_injected_ms"] += self._audio_ms(sent)

    def _watch_for_final(self, span: _Span) -> None:
        coro = self._report_missing_final(span)
        try:
            task = self.create_task(coro)
        except Exception:  # noqa: BLE001 — not set up (a bare service in a test)
            coro.close()
            return
        self._missing_tasks.add(task)
        task.add_done_callback(self._missing_tasks.discard)

    async def _report_missing_final(self, span: _Span) -> None:
        await asyncio.sleep(_MISSING_FINAL_S)
        if (
            span.finals or span.echo or span.reported_missing
            or self._span is not None or self._span_seq != span.id
        ):
            # Words came, the episode was the bot's own voice, or the caller
            # has spoken again since: nothing is missing.
            return
        span.reported_missing = True
        span.owed = False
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
        await self.push_frame(STTFinalMissingFrame(generation=span.id))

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
            self._bot_speaking = True
            self._bot_stopped_at = None
            if self._span is not None:
                self._span.bot_overlap = True
            for idx in self._provider_utterances:
                self._provider_utterances[idx] = False
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            self._bot_stopped_at = now
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            opened = self._open_span(now)
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            span = self._close_span(now)
        # Upstream's own manual boundaries (``speech_start`` / ``speech_end``
        # on every VAD edge) are not used: the wire is this adapter's.
        await super(SarvamRealtimeSTTService, self).process_frame(frame, direction)
        if isinstance(frame, VADUserStartedSpeakingFrame):
            if opened:
                await self._send_onset()
        elif span is not None:
            await self._end_span_on_the_wire(span)

    # ── the connection ──────────────────────────────────────────────────────

    def _begin_connection(self) -> None:
        """Nothing of the previous connection carries over, except audio of
        local speech that is still going on."""
        self._utterance_open = False
        self._utterance_bytes = 0
        self._last_span_end_pos = 0
        self._pre_vad_ring.clear()
        self._provider_utterances.clear()
        self._delivered.clear()
        self._speech_end_audio_position_s = None
        for span in self._spans:
            span.owed = False          # the old session's finals cannot come
        if self._span is not None:
            self._span.epoch = self._epoch
            self._span.start_pos = 0
            self._handed_bytes = len(self._audio_buffer)
        else:
            self._audio_buffer.clear()
            self._handed_bytes = 0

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

    def _positions(self, result: dict) -> tuple[int, int] | None:
        """The audio a transcript covers, in bytes sent on this session."""
        start, end = result.get("speech_start_s"), result.get("speech_end_s")
        for value in (start, end):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            if not math.isfinite(value) or value < 0:
                return None
        if end < start:
            return None
        rate = self._bytes_per_s()
        return int(start * rate), int(end * rate)

    def _span_for(self, positions: tuple[int, int] | None) -> _Span | None:
        """The local speech a transcript belongs to, or None."""
        if positions is None:
            # The server said nothing about where: the speech that is open,
            # else the last one that still awaits its final.
            if self._span is not None:
                return self._span
            for span in reversed(self._spans):
                if span.epoch == self._epoch and span.owed:
                    return span
            return None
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

    def _provider_only_ok(self, result: dict, now: float) -> bool:
        """Native endpointing: text for which only the server heard speech
        counts when the bot was quiet throughout — as the legacy socket's own
        finals do. While the bot is audible it has no local witness."""
        if self._endpointing != "vad" or self._echo_guarded(now):
            return False
        return self._provider_utterances.get(result.get("utterance_idx")) is True

    def _transcript_drop_reason(self, frame) -> str | None:
        """Why this transcript must not leave the adapter, or None."""
        now = time.monotonic()
        is_final = isinstance(frame, TranscriptionFrame)
        result = frame.result if isinstance(getattr(frame, "result", None), dict) else {}
        text = frame.text or ""
        positions = self._positions(result)
        if positions is not None and positions[1] > self._handed_bytes + self._bytes_per_s() // 10:
            # It covers audio this connection never sent.
            self._guard_stats["stale_dropped"] += 1
            return "stale_connection"
        key = (self._epoch, result.get("utterance_idx"), text)
        if is_final and key[1] is not None and key in self._delivered:
            self._guard_stats["duplicate_finals"] += 1
            return "duplicate_final"
        span = self._span_for(positions)
        if span is None:
            if not self._provider_only_ok(result, now):
                return "no_vad_speech"
            self._guard_stats["provider_only"] += 1
        else:
            if span.stopped_at is not None and now - span.stopped_at > _PENDING_FINAL_S:
                return "no_vad_speech"
            if (
                span.bot_overlap and self._spoken_text is not None
                and self._spoken_text.is_echo(text)
            ):
                span.echo += 1
                return "echo_text"
            if is_final:
                span.finals += 1
                span.owed = False
        if is_final and key[1] is not None:
            self._delivered.append(key)
            # The identity the brain's duplicate and re-emission checks
            # already understand (voice_runtime.stt_events.final_event_key).
            result.setdefault("turn_index", key[1])
        return None

    async def push_frame(self, frame, direction: FrameDirection = FrameDirection.DOWNSTREAM):
        if isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame)):
            reason = self._transcript_drop_reason(frame)
            if reason is not None:
                is_final = isinstance(frame, TranscriptionFrame)
                self._guard_stats["finals_dropped" if is_final else "partials_dropped"] += 1
                if reason == "echo_text":
                    self._guard_stats["echo_dropped"] += 1
                logger.info(
                    "sarvam-realtime: dropped %s (%s): %r",
                    "final" if is_final else "partial", reason, (frame.text or "")[:80],
                )
                if self._recorder is not None and (is_final or reason == "echo_text"):
                    self._recorder.add_event(
                        "stt_realtime_transcript_dropped",
                        reason=reason, final=is_final, words=len((frame.text or "").split()),
                        text=(frame.text or "")[:120], language=str(frame.language or ""),
                        bot_speaking=self._bot_speaking, vad_open=self._vad_open,
                    )
                return
            if isinstance(frame, InterimTranscriptionFrame):
                setattr(frame, "_echosphere_stability_reference", False)
            else:
                # A final while the caller is still speaking is the server
                # splitting a long utterance, or the final of the speech
                # before this one: not the end of what is being said (same
                # marker the legacy adapter sets on its barge-in flush finals).
                setattr(frame, "_echosphere_mid_utterance", bool(self._vad_open))
        await super().push_frame(frame, direction)

    def _note_provider_speech(self, event: str, message: dict[str, Any]) -> None:
        """Sarvam's own VAD (native endpointing): evidence, never a turn."""
        idx = message.get("utterance_idx")
        if event == "vad.speech_start":
            self._guard_stats["provider_starts"] += 1
            self._provider_utterances[idx] = not self._echo_guarded()
            while len(self._provider_utterances) > 8:
                self._provider_utterances.pop(next(iter(self._provider_utterances)))
        else:
            end = message.get("speech_end_s")
            if isinstance(end, (int, float)) and not isinstance(end, bool):
                # What upstream's own handler would have recorded for the
                # final's result payload.
                self._speech_end_audio_position_s = float(end)

    def _note_blank_final(self, message: dict[str, Any]) -> None:
        self._guard_stats["blank_finals"] += 1
        span = self._span_for(self._positions(message))
        if span is not None and span.stopped_at is not None:
            span.blank = True
            span.owed = False

    async def _handle_message(self, message: dict[str, Any]):
        event = message.get("event")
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
                    **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in self._guard_stats.items()},
                )
        if event in ("vad.speech_start", "vad.speech_end"):
            # Read here, never broadcast: a proposed start or stop writes the
            # controller flag the local VAD writes.
            self._note_provider_speech(event, message)
            return
        if event == "transcript.final" and not (message.get("text") or "").strip():
            self._note_blank_final(message)
        await super()._handle_message(message)
        if event == "session.begin":
            await self._open_utterance()

