"""Passive, call-local observation of legacy turn and playback boundaries."""

import time
from collections import Counter, deque
from dataclasses import dataclass
from hashlib import sha256

from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, CancelFrame, EndFrame,
    InterimTranscriptionFrame, InterruptionFrame, ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame, TranscriptionFrame, TTSStoppedFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed

from voice_runtime.barge_in import _SHORT_FINAL_VAD_LOOKBACK_S
from voice_runtime.stt_recovery import STTFinalMissingFrame
from voice_runtime.turn_context import TurnContextSnapshot


_TYPES = {
    VADUserStartedSpeakingFrame: "vad_start", VADUserStoppedSpeakingFrame: "vad_stop",
    UserStartedSpeakingFrame: "user_turn_start", UserStoppedSpeakingFrame: "user_turn_stop",
    ProposedUserStartedSpeakingFrame: "provider_start", ProposedUserStoppedSpeakingFrame: "provider_stop",
    BotStartedSpeakingFrame: "generation_open", BotStoppedSpeakingFrame: "generation_close",
    InterruptionFrame: "legacy_accept", TranscriptionFrame: "final", InterimTranscriptionFrame: "interim",
    STTFinalMissingFrame: "final_missing", EndFrame: "terminal", CancelFrame: "terminal",
    TTSStoppedFrame: "tts_stop",
}
_TRANSCRIPTS = {"final", "interim", "final_missing"}
_LOOKBACK_NS = round(_SHORT_FINAL_VAD_LOOKBACK_S * 1_000_000_000)
_UNKNOWN = "unknown"
_UNSEEN_TYPE = object()


@dataclass(frozen=True, slots=True)
class Observation:
    kind: str
    timestamp: int
    receipt_ns: int
    direction: str
    frame_id: int
    sibling_id: int | None = None
    word_count: int | None = None
    text_hash: str | None = None
    context: TurnContextSnapshot | None = None


@dataclass
class _Span:
    number: int = 0
    opened: bool = False
    closed_ns: int | None = None


class ShadowSink:
    def __init__(self):
        self.records = deque(maxlen=4000)
        self.dropped = 0
        self.errors = 0
        self._counts = Counter()

    def append(self, record):
        if len(self.records) == self.records.maxlen:
            self.dropped += 1
        self.records.append(record)
        self._counts[record["kind"]] += 1

    def counts(self):
        return dict(self._counts)


class ShadowLedger:
    def __init__(self, turn_mode: str):
        self._episode_source = {
            "local_legacy_sarvam": "vad", "local_sarvam_realtime_manual": "vad",
            "segmented": "vad", "sarvam_realtime_native_vad": "provider",
        }.get(turn_mode, "user_turn")
        self._spans = {source: _Span() for source in ("vad", "user_turn", "provider")}
        self._generation = 0
        self._audible = None
        self._seen = set()
        self.duplicates = Counter()

    def _episode(self, now):
        span = self._spans[self._episode_source]
        if span.opened or (span.closed_ns is not None and 0 <= now - span.closed_ns <= _LOOKBACK_NS):
            return span.number
        return _UNKNOWN

    def observe(self, obs: Observation):
        key = obs.frame_id if obs.sibling_id is None else min(obs.frame_id, obs.sibling_id)
        if key in self._seen:
            self.duplicates["frame"] += 1
            return None
        self._seen.add(key)
        kind = obs.kind
        record = dict(kind=kind, timestamp=obs.timestamp, receipt_ns=obs.receipt_ns,
                      direction=obs.direction, frame_id=obs.frame_id, broadcast_sibling_id=obs.sibling_id)
        source, _, edge = kind.rpartition("_")
        if source in self._spans:
            span = self._spans[source]
            opening = edge == "start"
            if opening == span.opened:
                self.duplicates[kind] += 1
                return None
            span.opened = opening
            if opening:
                span.number += 1
            else:
                span.closed_ns = obs.receipt_ns
            record.update(kind="speech_open" if opening else "speech_close", source=source, span=span.number)
        elif kind in ("generation_open", "generation_close"):
            opening = kind == "generation_open"
            if self._audible is opening:
                self.duplicates[kind] += 1
                return None
            self._audible = opening
            if opening:
                self._generation += 1
            record["generation"] = self._generation or _UNKNOWN
        elif kind == "legacy_accept":
            record["episode"] = self._episode(obs.receipt_ns)
            record["generation"] = self._generation if self._audible else _UNKNOWN
        elif kind in _TRANSCRIPTS:
            record.update(
                episode=self._episode(obs.receipt_ns), bot_audible=self._audible,
                word_count=obs.word_count, text_hash=obs.text_hash, context=obs.context,
                short_word_class=obs.context.short_word_class if obs.context is not None else None,
            )
        return record


class ShadowTurnObserver(BaseObserver):
    def __init__(self, context_reader, ledger: ShadowLedger, sink: ShadowSink):
        super().__init__(observe_every_push=False)
        self._context_reader = context_reader
        self._ledger = ledger
        self._sink = sink
        self._types = dict(_TYPES)

    async def on_push_frame(self, data: FramePushed):
        try:
            frame = data.frame
            cls = type(frame)
            kind = self._types.get(cls, _UNSEEN_TYPE)
            if kind is _UNSEEN_TYPE:
                kind = next((_TYPES[base] for base in cls.__mro__ if base in _TYPES), None)
                self._types[cls] = kind
            if kind is None or not data.first_push:
                return
            receipt_ns = time.monotonic_ns()
            word_count = text_hash = context = None
            if kind in _TRANSCRIPTS:
                text = None if kind == "final_missing" else frame.text
                if text is not None:
                    word_count = len(text.split())
                    text_hash = sha256(text.encode("utf-8")).hexdigest()[:12]
                context = self._context_reader(text)
            record = self._ledger.observe(Observation(
                kind, data.timestamp, receipt_ns, data.direction.name, frame.id, frame.broadcast_sibling_id,
                word_count, text_hash, context,
            ))
            if record is not None:
                self._sink.append(record)
        except Exception:
            self._sink.errors += 1
