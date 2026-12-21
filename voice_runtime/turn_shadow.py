"""Passive, call-local observation of legacy turn and playback boundaries."""

import json
import re
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256

from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, CancelFrame, EndFrame, Frame,
    InterimTranscriptionFrame, InterruptionFrame, ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame, TranscriptionFrame, TTSStoppedFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FrameProcessed, FramePushed
from pipecat.pipeline.worker import PipelineWorker
from pipecat.pipeline.worker_observer import WorkerObserver

from voice_runtime.barge_in import _SHORT_FINAL_VAD_LOOKBACK_S
from voice_runtime.stt_recovery import STTFinalMissingFrame
from voice_runtime.turn_context import TurnContextSnapshot
from voice_runtime.turn_decisions import (
    EndpointFeatures, GuidanceAttempt, SpeechSpan, VetoResult, candidate_cap_ms, critical_statement,
    endpoint_features, episode_span, extra_pause_ms, guidance_decision, positive_veto, recovery_candidate,
    rejection_class, short_word_decision, within_thought_pause_ms,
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
_REPEAT_PROMPTS = {"ask_repeat", "reask_pending_question"}
# The generic repairs the brain records as ``repair_selected`` (plan Step 7),
# and the reasons that make one an understanding failure: no usable content.
# Low confidence alone, a business re-ask or another reason is not one (§5).
_GENERIC_REPAIRS = {"clarify", "wf_repeat"}
_FAILED_UNDERSTANDING = {"empty_input", "too_short"}
_REASON_CODE = re.compile(r"[a-z][a-z0-9_]*(?::[a-z0-9_]+(?:\+[a-z0-9_]+)*)?")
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
    transcript_classes: list[tuple[int, str | None]] = field(default_factory=list)
    contact_only_at_accept: bool = False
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
        if obs.kind in ("final", "interim"):
            self.transcript_classes.append((obs.timestamp, obs.context.short_word_class if obs.context else None))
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

    def legacy_accept(self, timestamp):
        self.legacy_accept_ns = timestamp
        # Freeze the evidence at the first accept. A later push can have the
        # same clock timestamp, and the recorder may supply the reason later.
        classes = [value for at, value in self.transcript_classes if at <= timestamp]
        self.contact_only_at_accept = bool(classes) and all(value == "contact" for value in classes)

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

        if self.contact_only_at_accept and (self.confirmed_reason or "").startswith(
            ("contextual short final (", "transcript (", "interim transcript (")
        ):
            candidate, candidate_ns, outcome = "overruled", None, "legacy_accept_overruled"
        elif self.veto_ns is not None and first_accept is not None and self.veto_ns > first_accept:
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


DECISION_KINDS = frozenset({"interrupt_decision", "end_of_thought", "recovery_decision", "guidance_opportunity"})


class ShadowSink:
    def __init__(self):
        self.records = deque(maxlen=4000)
        self.dropped = 0
        self.errors = 0
        self.terminal_seen = False
        self.open_comparisons = 0
        self._counts = Counter()

    def append(self, record):
        if len(self.records) == self.records.maxlen:
            self.dropped += 1
        self.records.append(record)
        self._counts[record["kind"]] += 1

    def counts(self):
        return dict(self._counts)

    def summary(self):
        counts = self.counts()
        decisions = deque((r for r in self.records if r["kind"] in DECISION_KINDS), maxlen=500)
        # Include decisions already evicted from the sink as well as the 500-record cap.
        omitted = sum(counts.get(kind, 0) for kind in DECISION_KINDS) - len(decisions)
        return dict(counts=counts, dropped=self.dropped, errors=self.errors, terminal_seen=self.terminal_seen,
                    open_comparisons=self.open_comparisons, decisions_dropped=omitted,
                    decisions=json.loads(json.dumps(list(decisions), default=asdict, allow_nan=False)))


@dataclass
class _RecoveryGeneration:
    number: int
    workflow_side_effects: bool | None
    ask_presented: bool | None
    user_stop_cursor: int | None
    interrupted: bool = False
    episode: tuple[str, int] | None = None
    same_turn_tool: bool | None = None
    missing: int | None = None
    notice: bool = False
    parked: bool = False
    parked_episode: tuple[str, int] | None = None
    release_supported: bool = False
    resolved: bool = False
    superseded: bool = False
    observed_controls: set = field(default_factory=set)

    def accept(self, episode, last_tool_index):
        if not self.interrupted:
            self.interrupted = True
            self.episode = episode
            if self.user_stop_cursor is not None:
                self.same_turn_tool = last_tool_index is not None and last_tool_index >= self.user_stop_cursor
        self.parked = False

    def read(self, event, episode, quiet_caller):
        """Return a resolved (trigger, legacy action, legacy unheard) or keep waiting."""
        kind = event.get("kind")
        if self.resolved or self.superseded:
            return None
        linked = self.episode == episode and episode is not None
        if kind == "stt_final_missing":
            # A provider retry can run past the transcript lookback. A sole
            # outstanding cut remains attributable until fresh speech/output.
            self.missing = event.get("generation") if self.interrupted and (linked or episode is None) else None
        elif kind == "stt_repeat_requested" and event.get("action") == "resume_interrupted_reply":
            if self.interrupted and (linked or self.missing is not None and episode is None):
                return "missing_final_cut", "resume_interrupted_reply", True
        elif kind == "recording_announcement_ignored" and self.interrupted and linked:
            self.notice = True
        elif kind == "bot_reply_resumed_after_announcement" and self.notice:
            # Legacy emits this for missing-final resumes too. Only an observed
            # notice on this cut identifies the September 23 delivery path.
            return "notice_only", "redeliver_once", True
        elif kind == "stt_final_missing_ignored":
            if self.missing == event.get("generation"):
                self.missing = None
            lost = ("reply_still_playing", event.get("generation"))
            if event.get("reason") == "reply_still_playing" and not self.interrupted and lost not in self.observed_controls:
                self.observed_controls.add(lost)
                return "reply_still_playing", "none", None
        elif kind == "barge_in_provisional":
            self.parked = not self.interrupted
            self.parked_episode = episode
        elif kind == "barge_in_resumed" and self.parked:
            self.parked = False
            self.release_supported = self.parked_episode == episode and quiet_caller
            release = ("provisional_released", episode)
            if release not in self.observed_controls:
                self.observed_controls.add(release)
                return "provisional_released", "resume_parked", None
        return None

    def comparison(self, trigger, action, unheard, timestamp):
        critical = critical_statement(unheard, self.workflow_side_effects, self.same_turn_tool)
        repair = action
        if trigger == "missing_final_cut":
            repair = {True: "reask_pending_question", False: "ask_repeat"}.get(self.ask_presented)
        candidate = recovery_candidate(trigger, critical, repair)
        if trigger == "provisional_released" and not self.release_supported:
            candidate = outcome = _UNKNOWN
        elif trigger != "missing_final_cut":
            outcome = "agree"
        elif critical is None or candidate == _UNKNOWN:
            outcome = _UNKNOWN
        elif critical:
            outcome = "both_prompt_candidate_prepends"
        else:
            outcome = "legacy_redelivers_candidate_prompts"
        return dict(kind="recovery_decision", generation=self.number, interrupted=self.interrupted,
                    timestamp=timestamp, event_time_source="read_at_push", trigger=trigger,
                    legacy_action=action, candidate_action=candidate, outcome=outcome,
                    critical=critical, legacy_unheard=unheard, ask_presented=self.ask_presented,
                    workflow_side_effects=self.workflow_side_effects, tool_executed_same_turn=self.same_turn_tool)


@dataclass
class _GuidanceEpisode:
    key: tuple[str, int]
    listening: bool
    directed: bool = False
    outcome: str | None = None
    rejection: str | None = None
    reason: str | None = None
    missing: int | None = None
    event_ns: int | None = None
    repeat_selected: bool = False
    pending_final: bool = False
    background_suppressed: bool = False
    blocker: str | None = None
    recorded: bool = False
    closed_ns: int | None = None
    repair: str | None = None            # the generic repair chosen for it
    repair_delivered: bool = False


def _repair_state(ep, repair):
    """How a guidance record reports one generic repair of its episode."""
    if ep.repair != repair:
        return "none"
    return "delivered" if ep.repair_delivered else "selected"


class _Guidance:
    """One call's shadow opportunities, simulated deliveries and shared repair clock."""

    def __init__(self, opted_out):
        self.opted_out = opted_out
        self.episode = None
        self.history = deque(maxlen=3)
        self.last_repair_ms = None
        self.selected_repair_ns = None
        self.selected_repair_kind = None
        self.last_silence_prompt = None
        self.budget_used = 0
        self.hold = False
        self.closing = False
        self.ask_presented = False

    def _finish(self, timestamp, *, blocker=None):
        ep = self.episode
        if ep is None or ep.recorded or ep.outcome is None:
            return None
        ep.recorded = True
        outcome = ep.outcome
        if ep.background_suppressed and outcome != "understood":
            outcome = "excluded"
        elif not ep.directed and outcome == "failure":
            outcome = "unknown"
        guard = ep.blocker or blocker
        if self.closing:
            guard = "closing"
        elif self.hold:
            guard = "hold"
        elif ep.pending_final:
            guard = "pending_final"
        elif not ep.directed and outcome == "unknown":
            guard = "unknown_source"
        attempt = GuidanceAttempt(ep.key, ep.event_ns / 1_000_000, outcome, guard)
        repairs = () if self.last_repair_ms is None else (self.last_repair_ms,)
        decision, reason = guidance_decision([*self.history, attempt], repairs, timestamp / 1_000_000,
                                             self.budget_used, self.opted_out)
        if outcome == "understood":
            self.history.clear()
        elif outcome in ("failure", "unknown") and guard not in ("closing", "hold", "pending_final", "unknown_source"):
            self.history.append(attempt)
        if decision == "deliver":
            self.last_repair_ms = timestamp / 1_000_000
            self.budget_used += 1
        return dict(kind="guidance_opportunity", episode_source=ep.key[0], episode=ep.key[1],
                    timestamp=timestamp, event_at_ns=ep.event_ns, event_time_source="read_at_push",
                    outcome=outcome, rejection_class=ep.rejection, rejection_reason=ep.reason,
                    decision=decision, reason=reason, budget_used=self.budget_used,
                    clarify=_repair_state(ep, "clarify"), wf_repeat=_repair_state(ep, "wf_repeat"))

    def observe(self, obs, edge, span, audible, turn_open, events):
        records = []
        key = span.key if span else None
        ep = self.episode
        if obs.context is not None:
            self.closing = obs.context.closing is True
            self.ask_presented = obs.context.ask_presented is True
        if edge == "terminal":
            self.closing = True
        # On a new onset the cursor can carry the previous episode's repair
        # or disposition. This caller has not supplied a final on this edge.
        new_onset = (ep is not None and span is not None and ep.key != key and edge == span.source + "_start")
        if key is not None and (ep is None or ep.key != key) and not new_onset:
            previous = self._finish(obs.timestamp, blocker="not_eligible")
            if previous:
                records.append(previous)
            self.episode = ep = _GuidanceEpisode(key, listening=not audible)
            self.selected_repair_ns = None
        linked = ep is not None and ep.key == key
        if linked:
            ep.closed_ns = span.closed_ns
            ep.directed |= (ep.listening and self.ask_presented) or edge == "legacy_accept"
            if edge == "final" and obs.word_count:
                ep.pending_final = True
                self.selected_repair_ns = None
        recent_previous = (new_onset and ep.closed_ns is not None
                           and 0 <= obs.timestamp - ep.closed_ns <= _LOOKBACK_NS)
        for event in events:
            kind = event.get("kind")
            self._read_repair(ep, event, obs.timestamp)
            # A missing-final repair can finish beyond the normal transcript
            # lookback. Only the episode that observed the loss may claim it.
            missing_link = ep is not None and ep.missing is not None and (
                kind == "stt_repeat_requested" or
                kind == "stt_final_missing_ignored" and event.get("generation") == ep.missing
            )
            late_loss = (kind == "stt_final_missing" and edge == "final_missing" and key is None
                         and ep is not None and not ep.recorded and ep.outcome is None)
            if linked or missing_link or late_loss or recent_previous:
                self._evidence(ep, kind, event, obs.timestamp)
        if new_onset:
            previous = self._finish(obs.timestamp, blocker="not_eligible")
            if previous:
                records.append(previous)
            self.episode = ep = _GuidanceEpisode(key, listening=not audible,
                                                 directed=not audible and self.ask_presented)
            self.selected_repair_ns = None
        if edge == "generation_open" and self.selected_repair_ns is not None:
            # Selection alone does not prove delivery. First bot audio supplies
            # the handoff evidence; the event's timestamp remains its read push.
            read_ms = self.selected_repair_ns / 1_000_000
            self.last_repair_ms = read_ms if self.last_repair_ms is None else max(self.last_repair_ms, read_ms)
            self.selected_repair_ns = None
            if ep is not None and ep.repair is not None and ep.repair == self.selected_repair_kind:
                ep.repair_delivered = True
            self.selected_repair_kind = None
        quiet = not audible and not turn_open and (span is None or span.closed_ns is not None)
        if ep is not None and ep.outcome is not None and (edge in ("terminal", "generation_open") or quiet):
            # A missing final by itself can still be superseded by real input.
            if ep.missing is None or ep.outcome != "unknown" or edge == "terminal":
                result = self._finish(obs.timestamp, blocker="not_eligible" if edge == "generation_open" else None)
                if result:
                    records.append(result)
        return records

    def _read_repair(self, ep, event, timestamp):
        kind = event.get("kind")
        # The turn that chose a generic repair records its own
        # orchestration_turn after it: that is the repair, not understanding.
        repair_turn = kind == "orchestration_turn" and ep is not None and ep.repair is not None
        if kind == "silence_prompt":
            prompt = (ep.key if ep else None, event.get("attempt"))
            if prompt != self.last_silence_prompt:
                self.last_silence_prompt = prompt
                self.selected_repair_ns = timestamp
                self.selected_repair_kind = None
        elif kind == "stt_repeat_requested" and event.get("action") in _REPEAT_PROMPTS:
            if ep is None or not ep.repeat_selected:
                self.selected_repair_ns = timestamp
                self.selected_repair_kind = None
                if ep is not None:
                    ep.repeat_selected = True
        elif kind == "repair_selected" and event.get("repair") in _GENERIC_REPAIRS:
            self.selected_repair_ns = timestamp
            self.selected_repair_kind = event.get("repair")
            if ep is not None:
                ep.repair = event.get("repair")
        elif kind in ("orchestration_turn", "stt_segment_appended", "hold_acknowledged") and not repair_turn:
            self.selected_repair_ns = None
        if kind == "hold_acknowledged":
            self.hold = True
        elif kind == "hold_ended" or kind == "silence_prompt" and event.get("after_hold"):
            self.hold = False
        if kind == "orchestration_turn" and not repair_turn:
            self.history.clear()

    def _evidence(self, ep, kind, event, timestamp):
        if kind == "barge_in_background_suppressed":
            ep.background_suppressed = True
            return
        if kind == "orchestration_turn" and ep.repair is not None:
            return                       # the repair's own turn: what the repair says stands
        if kind in ("orchestration_turn", "stt_segment_appended"):
            ep.outcome, ep.pending_final, ep.directed = "understood", False, True
            if ep.recorded:
                self.history.clear()
        elif kind == "repair_selected" and event.get("repair") in _GENERIC_REPAIRS:
            if ep.recorded:
                return
            # The bot answered this input with a generic repair: no usable
            # content when the flow had no reply or the route found none.
            failed = event.get("repair") == "wf_repeat" or event.get("reason") in _FAILED_UNDERSTANDING
            ep.outcome, ep.pending_final, ep.directed = ("failure" if failed else "excluded"), False, True
        elif kind == "recording_announcement_ignored" and not ep.recorded:
            # A notice can be recognized only after earlier appended segments
            # are merged. Its final disposition excludes this episode.
            ep.outcome, ep.pending_final = "excluded", False
            ep.reason = "recording_announcement"
            ep.rejection = "excluded"
        elif ep.recorded or ep.outcome == "understood":
            return
        elif kind == "stt_segment_rejected":
            # Keep only a machine reason code. The adjacent 'text' and other
            # diagnostics in this legacy event can contain private caller data.
            reason = event.get("reason")
            ep.reason = reason if isinstance(reason, str) and _REASON_CODE.fullmatch(reason) else None
            ep.rejection = rejection_class(ep.reason)
            ep.outcome = {"intelligibility": "failure", "excluded": "excluded"}.get(ep.rejection, "unknown")
            ep.pending_final = False
        elif kind == "stt_final_missing":
            ep.missing = event.get("generation")
            ep.outcome = "unknown"
        elif kind == "stt_final_missing_ignored":
            if ep.missing is not None and ep.missing != event.get("generation"):
                return
            ep.outcome = "excluded"
            if event.get("reason") == "hold_active":
                ep.blocker = "hold"
        elif kind == "stt_repeat_requested" and ep.missing is not None:
            ep.outcome = "failure" if event.get("action") in _REPEAT_PROMPTS else "excluded"
            if event.get("action") == "reask_pending_question":
                ep.blocker = "not_eligible"  # preserve the specific workflow repair
        else:
            return
        ep.event_ns = timestamp


class ShadowLedger:
    def __init__(self, turn_mode: str, base_pause_ms: float | None = None, *, guidance_opted_out=False):
        self.turn_mode = turn_mode
        self._base_pause_ms = base_pause_ms
        self._cadence_history_ms = deque(maxlen=3)
        self._turn_gaps_ms = deque(maxlen=3)
        self._gap_start_ns = None
        self._last_endpoint_span = 0
        self._cap_ms = candidate_cap_ms(turn_mode)
        self._episode_source = {
            "local_legacy_sarvam": "vad", "local_sarvam_realtime_manual": "vad",
            "segmented": "vad", "sarvam_realtime_native_vad": "vad",
        }.get(turn_mode, "user_turn")
        self._spans: dict[str, SpeechSpan] = {}
        self._pairs: dict[tuple[str, int] | None, _Overlap] = {}
        self._decisions = []
        self.event_cursor = 0
        self.terminal_seen = False
        self._recovery = None
        self._last_user_stop_cursor: int | None = None
        self._last_tool_index: int | None = None
        self._guidance = _Guidance(guidance_opted_out)
        self._generation = 0
        self._audible = None
        self._seen = set()
        self.duplicates = Counter()

    def _episode(self, now):
        return episode_span(self._episode_source, self._spans, now, _LOOKBACK_NS)

    @property
    def open_comparisons(self):
        return len(self._pairs)

    def will_open_generation(self, frame_id, sibling_id):
        return (not self.terminal_seen and not self._audible
                and _frame_key(frame_id, sibling_id) not in self._seen)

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
        user_turn = self._spans["user_turn"]
        if (physical is not None and physical.number > self._last_endpoint_span
                and physical.closed_ns is not None
                and user_turn.opened_ns - _LOOKBACK_NS <= physical.closed_ns <= obs.timestamp):
            # A physical span can start before the corresponding user turn, and a
            # transcript can open the turn just after the span closed. Never reuse
            # a boundary for a second logical close, nor one older than the lookback.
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
            kind="end_of_thought", turn_mode=self.turn_mode, user_turn=user_turn.number,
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

    def _track_recovery(self, obs, edge, span, turn_open, events, slice_start):
        key = span.key if span else None
        if edge == "user_turn_stop":
            # Results first read on this stop already belong to its turn.
            self._last_user_stop_cursor = slice_start
        for index, event in enumerate(events, start=slice_start):
            if event.get("kind") == "tool_executed":
                self._last_tool_index = index
        recovery = self._recovery
        if recovery is not None:
            if edge == "legacy_accept" and self._audible:
                recovery.accept(key, self._last_tool_index)
            if recovery.interrupted and key is not None and recovery.episode != key:
                # InterruptionFrame may precede its complementary user-start
                # on a path without an earlier acoustic span.
                if recovery.episode is None and edge == "user_turn_start" and recovery.missing is None:
                    recovery.episode = key
                else:
                    recovery.superseded = True
            for event in events:
                result = recovery.read(event, key, not turn_open and (span is None or span.closed_ns is not None))
                if result:
                    self._decisions.append(recovery.comparison(*result, obs.timestamp))
                    recovery.resolved = recovery.interrupted
        if edge == "generation_open":
            context = obs.context
            self._recovery = _RecoveryGeneration(
                self._generation, context.workflow_side_effects if context else None,
                context.ask_presented if context else None, self._last_user_stop_cursor,
            )

    def observe(self, obs: Observation, events=()):
        slice_start = self.event_cursor
        self.event_cursor += len(events)
        record = self._frame_record(obs)
        if self.terminal_seen:
            return record
        if record is not None:
            self._track_endpoint(obs)
        closing = record is not None and record["kind"] in ("generation_close", "terminal")
        span = self._episode(obs.timestamp)
        key = span.key if span else None
        edge = obs.kind if record is not None else None
        turn = self._spans.get("user_turn")
        turn_open = turn is not None and turn.closed_ns is None
        self._track_recovery(obs, edge, span, turn_open, events, slice_start)
        self._decisions.extend(self._guidance.observe(
            obs, edge, span, self._audible, turn_open, events,
        ))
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
                    pair.legacy_accept(obs.timestamp)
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

    def _frame_kind(self, frame: Frame) -> str | None:
        cls = type(frame)
        kind = self._types.get(cls, _UNSEEN_TYPE)
        if kind is _UNSEEN_TYPE:
            kind = next((_TYPES[base] for base in cls.__mro__ if base in _TYPES), None)
            self._types[cls] = kind
        return kind

    def wants_frame(self, frame: Frame) -> bool:
        return self._frame_kind(frame) is not None

    async def on_push_frame(self, data: FramePushed):
        try:
            frame = data.frame
            kind = self._frame_kind(frame)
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
            elif kind == "generation_open" and self._ledger.will_open_generation(frame.id, frame.broadcast_sibling_id):
                context = self._context_reader(None)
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
            self._sink.terminal_seen = self._ledger.terminal_seen
            self._sink.open_comparisons = self._ledger.open_comparisons
            if record is not None:
                if kind == "final" and not self._ledger.terminal_seen:
                    self._final_texts.append(frame.text)
                self._sink.append(record)
            for decision in self._ledger.drain_decisions():
                self._sink.append(decision)
        except Exception:
            self._sink.errors += 1


class SubscribingWorkerObserver(WorkerObserver):
    """Filter subscribed frame events before they enter the observer's queue."""

    async def on_push_frame(self, data: FramePushed):
        if not self._proxies:
            return

        frame = data.frame
        data.first_push = frame.id not in self._frames_pushed
        if data.first_push:
            self._frames_pushed[frame.id] = frame

        for proxy in self._proxies.values():
            if not data.first_push and not proxy.observer.observe_every_push:
                continue
            wants_frame = getattr(proxy.observer, "wants_frame", None)
            if callable(wants_frame) and not (data.first_push and wants_frame(frame)):
                continue
            await proxy.queue.put(data)

    async def on_process_frame(self, data: FrameProcessed):
        if not self._proxies:
            return
        for proxy in self._proxies.values():
            if not callable(getattr(proxy.observer, "wants_frame", None)):
                await proxy.queue.put(data)


class ShadowPipelineWorker(PipelineWorker):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The SDK has finished appending its own observers, in delivery order.
        self._observer = SubscribingWorkerObserver(observers=self._observer._observers)
