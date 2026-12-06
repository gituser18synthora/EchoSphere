"""Passive, call-local observation of legacy turn and playback boundaries."""

import time
from collections import Counter, deque
from dataclasses import dataclass, field, replace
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
from voice_runtime.turn_decisions import (
    EndpointFeatures, SpeechSpan, VetoResult, candidate_cap_ms, endpoint_features, episode_span,
    extra_pause_ms, positive_veto, short_word_decision, within_thought_pause_ms,
)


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


def _frame_key(frame_id, sibling_id):
    return frame_id if sibling_id is None else min(frame_id, sibling_id)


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
    veto: VetoResult | None = None
    endpoint_features: EndpointFeatures | None = None


@dataclass
class _Overlap:
    """Evidence for one caller span during a single audible generation."""
    span: SpeechSpan | None
    generation: int
    ask_kind: str = _UNKNOWN
    unknown: set[str] = field(default_factory=lambda: {"presented_readback", "short_word_class"})
    deadline_ns: int | None = None
    short_accept_ns: int | None = None
    legacy_accept_ns: int | None = None
    veto_ns: int | None = None
    veto_kind: str = "none"
    confirmed_reason: str | None = None
    provisional: bool = False
    resumed: bool = False
    background_events: set[str] = field(default_factory=set)

    def read_events(self, events):
        for event in events:
            kind = event.get("kind")
            if kind == "barge_in_confirmed" and self.confirmed_reason is None:
                self.confirmed_reason = event.get("reason")
            elif kind == "barge_in_provisional":
                self.provisional = True
            elif kind == "barge_in_resumed":
                self.resumed = True
            elif kind in ("barge_in_background_suppressed", "barge_in_background_shadow"):
                self.background_events.add(kind)

    def transcript(self, obs, cap_ms):
        if self.short_accept_ns is not None or obs.context is None:
            return
        context = obs.context
        self.ask_kind = context.ask_kind if context.ask_kind is not None else _UNKNOWN
        if obs.kind == "final_missing":
            self.unknown.update(context.unknown)
            return
        self.unknown = {"presented_readback", *context.unknown}
        if cap_ms is None or short_word_decision(context.short_word_class, self.span, True) != "accept":
            return
        if self.deadline_ns is None:
            self.deadline_ns = obs.timestamp + cap_ms * 1_000_000
        if obs.kind == "final" and obs.timestamp <= self.deadline_ns:
            self.short_accept_ns = obs.timestamp

    def decision(self, turn_mode, end_ns, receipt_ns):
        legacy_ns, candidate_ns = self.legacy_accept_ns, self.short_accept_ns
        first_accept = min((t for t in (legacy_ns, candidate_ns) if t is not None), default=None)
        # Score S at its own decision time. A veto after an earlier L
        # cannot undo L, even if it is in time to veto a later S.
        target_ns = candidate_ns if candidate_ns is not None else legacy_ns
        if self.veto_ns is not None and target_ns is not None and self.veto_ns <= target_ns:
            candidate, candidate_ns = "vetoed", None
        elif candidate_ns is not None:
            candidate = "accept"
        elif self.deadline_ns is not None and end_ns > self.deadline_ns:
            candidate = "expired"
        else:
            candidate = "none"

        if self.veto_ns is not None and first_accept is not None and self.veto_ns > first_accept:
            outcome = "late_veto_ignored"
        elif legacy_ns is not None:
            outcome = {"accept": "agree_accept", "vetoed": "legacy_accept_vetoed"}.get(
                candidate, "legacy_accept_no_veto"
            )
        else:
            outcome = "v2_only_accept" if candidate == "accept" else "agree_continue"
        unknown = set(self.unknown)
        if self.ask_kind == _UNKNOWN:
            unknown.add("ask_kind")
        if self.span is None:
            unknown.add("episode")
        if candidate_cap_ms(turn_mode) is None:
            unknown.add("turn_mode")
        if self.veto_ns is None:
            unknown.add("veto_evidence")
        if legacy_ns is not None and self.confirmed_reason is None:
            unknown.add("legacy_reason")
        return dict(
            kind="interrupt_decision", turn_mode=turn_mode, generation=self.generation,
            episode=self.span.number if self.span else _UNKNOWN,
            episode_source=self.span.source if self.span else _UNKNOWN, timestamp=end_ns, receipt_ns=receipt_ns,
            ask_kind=self.ask_kind, unknown=tuple(sorted(unknown)),
            legacy="accept" if legacy_ns is not None else "none", legacy_at_ns=legacy_ns,
            legacy_reason=self.confirmed_reason if legacy_ns is not None else None,
            provisional=self.provisional, resumed=self.resumed, background_events=tuple(sorted(self.background_events)),
            candidate=candidate, candidate_at_ns=candidate_ns, outcome=outcome,
            veto=self.veto_kind, veto_at_ns=self.veto_ns,
            delay_ms=(candidate_ns - legacy_ns) / 1_000_000
            if candidate_ns is not None and legacy_ns is not None else None,
        )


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
    def __init__(self, turn_mode: str, base_pause_ms: float | None = None):
        self.turn_mode = turn_mode
        self._base_pause_ms = base_pause_ms
        self._cadence_history_ms = deque(maxlen=3)
        self._turn_gaps_ms = deque(maxlen=3)
        self._gap_start_ns = None
        self._last_endpoint_span = 0
        self._cap_ms = candidate_cap_ms(turn_mode)
        self._episode_source = {
            "local_legacy_sarvam": "vad", "local_sarvam_realtime_manual": "vad",
            "segmented": "vad", "sarvam_realtime_native_vad": "provider",
        }.get(turn_mode, "user_turn")
        self._spans: dict[str, SpeechSpan] = {}
        self._pairs: dict[tuple[str, int] | None, _Overlap] = {}
        self._decisions = []
        self.event_cursor = 0
        self.terminal_seen = False
        self._generation = 0
        self._audible = None
        self._seen = set()
        self.duplicates = Counter()

    def _episode(self, now):
        return episode_span(self._episode_source, self._spans, now, _LOOKBACK_NS)

    def will_close_user_turn(self, frame_id, sibling_id):
        turn = self._spans.get("user_turn")
        return (not self.terminal_seen and turn is not None and turn.closed_ns is None
                and _frame_key(frame_id, sibling_id) not in self._seen)

    def _track_endpoint(self, obs):
        if obs.kind == "user_turn_stop":
            self._cadence_history_ms.extend(self._turn_gaps_ms)
            self._turn_gaps_ms.clear()
            self._gap_start_ns = None
            self._decisions.append(self._end_of_thought(obs))
        elif self._episode_source == "vad":
            if obs.kind in ("generation_open", "user_turn_start"):
                self._gap_start_ns = None
            elif obs.kind == "vad_stop":
                turn = self._spans.get("user_turn")
                if turn is not None and turn.closed_ns is None:
                    self._gap_start_ns = obs.timestamp
            elif obs.kind == "vad_start" and self._gap_start_ns is not None:
                if obs.timestamp >= self._gap_start_ns:
                    self._turn_gaps_ms.append((obs.timestamp - self._gap_start_ns) / 1_000_000)
                self._gap_start_ns = None

    def _end_of_thought(self, obs):
        context, features = obs.context, obs.endpoint_features
        ask = context.ask_kind if context is not None else None
        cadence = within_thought_pause_ms(self._cadence_history_ms)
        extra, cap, reason = extra_pause_ms(ask, features, self._base_pause_ms, cadence)
        unknown = set(context.unknown if context is not None else ())
        if ask is None:
            unknown.add("ask_kind")
        if self._base_pause_ms is None:
            unknown.add("base_pause_ms")
        if cadence is None:
            unknown.add("cadence_ms")
        if features is None:
            unknown.update(("endpoint_features", "word_count"))

        silence = total = relation = _UNKNOWN
        physical = self._spans.get(self._episode_source) if self._episode_source != "user_turn" else None
        if (physical is not None and physical.number > self._last_endpoint_span
                and physical.closed_ns is not None and physical.closed_ns <= obs.timestamp):
            # A physical span can start before the corresponding user turn.
            # Never reuse its boundary for a second logical close.
            self._last_endpoint_span = physical.number
            silence = (obs.timestamp - physical.closed_ns) / 1_000_000
            total = min(silence + extra, cap)
            relation = "same"
            if total < silence:
                relation = "earlier"
            elif total > silence:
                relation = "later"
        if silence == _UNKNOWN:
            unknown.update(("legacy_silence_ms", "candidate_total_ms", "relation"))
        return dict(
            kind="end_of_thought", turn_mode=self.turn_mode, user_turn=self._spans["user_turn"].number,
            timestamp=obs.timestamp, receipt_ns=obs.receipt_ns, ask_kind=ask if ask is not None else _UNKNOWN,
            legacy_silence_ms=silence, extra_ms=extra, hard_cap_ms=cap, reason=reason,
            candidate_total_ms=total, relation=relation, cadence_ms=cadence, features=features,
            word_count=features.word_count if features is not None else None, unknown=tuple(sorted(unknown)),
        )

    def drain_decisions(self):
        decisions, self._decisions = self._decisions, []
        return decisions

    def _finish(self, key, end_ns, receipt_ns):
        pair = self._pairs.pop(key)
        self._decisions.append(pair.decision(self.turn_mode, end_ns, receipt_ns))

    def _finish_elapsed(self, obs):
        for key, pair in list(self._pairs.items()):
            if pair.span is not None and pair.span.closed_ns is not None:
                end = pair.span.closed_ns + _LOOKBACK_NS + 1  # inclusive join window
                if end <= obs.timestamp:
                    self._finish(key, end, obs.receipt_ns)

    def _overlap(self, span, kind):
        key = span.key if span else None
        pair = self._pairs.get(key)
        if pair is not None:
            return pair
        if span is not None and span.closed_ns is None:
            pair = _Overlap(span, self._generation)
        elif kind in _TRANSCRIPTS or kind == "legacy_accept":
            # No observed overlap with this generation, even if an earlier
            # generation's speech is still inside its transcript lookback.
            key = None
            pair = self._pairs.get(key) or _Overlap(None, self._generation)
        if pair is not None:
            self._pairs[key] = pair
        return pair

    def _note_veto(self, obs):
        result = obs.veto
        if result is None or self._cap_ms is None:
            return
        pair = self._pairs.get((result.source, result.episode))
        if pair is None or pair.generation != result.generation or pair.veto_ns is not None:
            return
        classification = positive_veto(result)
        if classification != "none":
            pair.veto_ns, pair.veto_kind = obs.timestamp, classification

    def observe(self, obs: Observation, events=()):
        self.event_cursor += len(events)
        record = self._frame_record(obs)
        if self.terminal_seen:
            return record
        if record is not None:
            self._track_endpoint(obs)
        closing = record is not None and record["kind"] in ("generation_close", "terminal")
        span = self._episode(obs.timestamp)
        key = span.key if span else None
        if closing:
            # Consume the last event slice before publishing the decisions.
            # With no current join, attribution is possible only if one
            # comparison remains. Never distribute a reason to every pair.
            pair = self._pairs.get(key)
            if pair is None and len(self._pairs) == 1:
                pair = next(iter(self._pairs.values()))
            if pair is not None:
                pair.read_events(events)
        self._finish_elapsed(obs)
        if closing:
            for key in list(self._pairs):
                self._finish(key, obs.timestamp, obs.receipt_ns)
            self.terminal_seen = obs.kind == "terminal"
        elif self._audible:
            pair = self._overlap(span, obs.kind) if record is not None else self._pairs.get(key)
            if pair is not None:
                pair.read_events(events)
                if record is not None and obs.kind == "legacy_accept" and pair.legacy_accept_ns is None:
                    pair.legacy_accept_ns = obs.timestamp
                elif record is not None and obs.kind in _TRANSCRIPTS:
                    pair.transcript(obs, self._cap_ms)
            if record is not None:
                self._note_veto(obs)
        return record

    def _frame_record(self, obs):
        key = _frame_key(obs.frame_id, obs.sibling_id)
        if key in self._seen:
            self.duplicates["frame"] += 1
            return None
        self._seen.add(key)
        kind = obs.kind
        record = dict(kind=kind, timestamp=obs.timestamp, receipt_ns=obs.receipt_ns,
                      direction=obs.direction, frame_id=obs.frame_id, broadcast_sibling_id=obs.sibling_id)
        source, _, edge = kind.rpartition("_")
        if source in ("vad", "provider", "user_turn"):
            span = self._spans.get(source)
            opening = edge == "start"
            if opening == (span is not None and span.closed_ns is None):
                self.duplicates[kind] += 1
                return None
            if opening:
                span = SpeechSpan(source, span.number + 1 if span else 1, obs.timestamp)
            else:
                span = replace(span, closed_ns=obs.timestamp)
                if span.key in self._pairs:
                    self._pairs[span.key].span = span
            self._spans[source] = span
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
        elif kind == "legacy_accept" or kind in _TRANSCRIPTS:
            span = self._episode(obs.timestamp)
            record.update(episode=span.number if span else _UNKNOWN, episode_source=span.source if span else _UNKNOWN)
            if kind == "legacy_accept":
                record["generation"] = self._generation if self._audible else _UNKNOWN
            else:
                # Choices may contain caller-derived wording. Keep them only
                # in the transient snapshot used to compute the exact match.
                context = obs.context.without_options() if obs.context is not None else None
                record.update(
                    bot_audible=self._audible, word_count=obs.word_count, text_hash=obs.text_hash, context=context,
                    short_word_class=obs.context.short_word_class if obs.context is not None else None,
                )
        return record


class ShadowTurnObserver(BaseObserver):
    def __init__(self, context_reader, ledger: ShadowLedger, sink: ShadowSink, events_reader=None):
        super().__init__(observe_every_push=False)
        self._context_reader = context_reader
        self._ledger = ledger
        self._sink = sink
        self._events_reader = events_reader
        self._types = dict(_TYPES)
        self._final_texts: list[str] = []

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
            word_count = text_hash = context = features = None
            if kind in _TRANSCRIPTS:
                text = None if kind == "final_missing" else frame.text
                if text is not None:
                    word_count = len(text.split())
                    text_hash = sha256(text.encode("utf-8")).hexdigest()[:12]
                context = self._context_reader(text)
            elif kind == "terminal":
                self._final_texts.clear()
            elif kind == "user_turn_stop" and self._ledger.will_close_user_turn(frame.id, frame.broadcast_sibling_id):
                joined = " ".join(self._final_texts)
                self._final_texts.clear()
                context = self._context_reader(joined)
                features = endpoint_features(joined, context.ask_options, context.identifier_hold_delay)
            if context is not None:
                context = context.without_options()
            events = self._events_reader(self._ledger.event_cursor) if self._events_reader is not None else ()
            record = self._ledger.observe(Observation(
                kind, data.timestamp, receipt_ns, data.direction.name, frame.id, frame.broadcast_sibling_id,
                word_count, text_hash, context, endpoint_features=features,
            ), events)
            if record is not None:
                if kind == "final" and not self._ledger.terminal_seen:
                    self._final_texts.append(frame.text)
                self._sink.append(record)
            for decision in self._ledger.drain_decisions():
                self._sink.append(decision)
        except Exception:
            self._sink.errors += 1
