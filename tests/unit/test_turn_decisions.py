"""Scripted push-clock comparisons for Step 4b. No media, sleeps or external I/O."""

import ast
from dataclasses import replace
from hashlib import sha256
from itertools import count
from pathlib import Path

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import FramePushed
from pipecat.processors.frame_processor import FrameDirection

from voice_runtime import turn_decisions
from voice_runtime.turn_context import TurnContextSnapshot
from voice_runtime.turn_decisions import VetoResult
from voice_runtime.turn_shadow import Observation, ShadowLedger, ShadowSink, ShadowTurnObserver


MS = 1_000_000
MODES = [
    ("local_legacy_sarvam", "vad", 1200),
    ("local_sarvam_realtime_manual", "vad", 500),
    ("sarvam_realtime_native_vad", "provider", 600),
    ("deepgram_flux", "user_turn", 400),
    ("segmented", "vad", 1200),
]
BASE_CONTEXT = TurnContextSnapshot(
    closing=False, bot_speaking=True, reply_audio_started=True, identifier_capture_active=False,
    ask_kind="none", ask_presented=False, reply_marker=0, open_turn_has_text=False,
    workflow_side_effects=False, short_word_class=None, unknown=(),
)


class Script:
    def __init__(self, mode="local_legacy_sarvam"):
        self.ledger = ShadowLedger(mode)
        self.ids = count()
        self.decisions = []

    def push(self, kind, timestamp, *, events=(), frame_id=None, **kwargs):
        # A varying observer backlog deliberately distorts every processing
        # interval. Only the pipeline timestamp may enter joins or timers.
        ordinal = next(self.ids)
        obs = Observation(kind, timestamp, timestamp + (ordinal + 1) * 7_000 * MS,
                          "DOWNSTREAM", ordinal if frame_id is None else frame_id, **kwargs)
        record = self.ledger.observe(obs, events)
        self.decisions.extend(self.ledger.drain_decisions())
        return record

    def words(self, kind, timestamp, text, word_class, ask_kind="none", **kwargs):
        return self.push(kind, timestamp, word_count=len(text.split()),
                         text_hash=sha256(text.encode()).hexdigest()[:12],
                         context=replace(BASE_CONTEXT, short_word_class=word_class, ask_kind=ask_kind,
                                         ask_presented=ask_kind != "none"), **kwargs)

    def end(self, timestamp):
        self.push("terminal", timestamp)
        return self.decisions


@pytest.mark.parametrize(("mode", "source", "cap"), MODES)
@pytest.mark.parametrize(("lag", "outcome"), [(0, "legacy_accept_vetoed"), (MS, "late_veto_ignored")])
def test_veto_availability_at_legacy_push(mode, source, cap, lag, outcome):
    s = Script(mode)
    s.push("generation_open", 0)
    s.push(f"{source}_start", MS)
    veto = VetoResult(source, 1, 1, "background_only")
    s.push("legacy_accept", 15 * MS)
    s.push("veto_result", 15 * MS + lag, veto=veto)
    d, = s.end(30 * MS)
    assert (d["legacy"], d["legacy_at_ns"], d["outcome"]) == ("accept", 15 * MS, outcome)
    assert d["candidate"] == ("vetoed" if not lag else "none")
    assert d["veto_at_ns"] == 15 * MS + lag and d["candidate_at_ns"] is None


@pytest.mark.parametrize(("span", "veto", "candidate", "outcome"), [
    (True, None, "accept", "v2_only_accept"),
    (True, VetoResult("provider", 1, 1, "echo_only"), "vetoed", "agree_continue"),
    (True, VetoResult("vad", 1, 1, "echo_only"), "accept", "v2_only_accept"),
    (True, VetoResult("provider", 2, 1, "echo_only"), "accept", "v2_only_accept"),
    (True, VetoResult("provider", 1, 2, "echo_only"), "accept", "v2_only_accept"),
    (True, VetoResult("provider", 1, 1, "mixed"), "accept", "v2_only_accept"),
    (False, None, "none", "agree_continue"),
])
def test_flux_single_final_provider_span_and_veto_scope(span, veto, candidate, outcome):
    s = Script("deepgram_flux")
    s.push("generation_open", 0)
    if span:
        s.push("provider_start", MS)
    if veto:
        s.push("veto_result", 2 * MS, veto=veto)
    s.words("final", 3 * MS, "rukiye", "attention")
    d, = s.end(4 * MS)
    assert (d["candidate"], d["outcome"]) == (candidate, outcome)
    assert d["episode_source"] == ("provider" if span else "unknown")
    assert d["candidate_at_ns"] == (3 * MS if candidate == "accept" else None)
    assert ("episode" in d["unknown"]) == (not span)
    assert "presented_readback" in d["unknown"]


@pytest.mark.parametrize(("after_ms", "accepted"), [(1900, True), (2000, True), (2100, False)])
def test_recent_local_answer_uses_push_time(after_ms, accepted):
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    s.push("vad_stop", 5 * MS)
    final = s.words("final", (5 + after_ms) * MS, "nahi", "answer", "yes_no")
    assert final["episode"] == (1 if accepted else "unknown")
    decisions = s.end(2200 * MS)
    known, = [d for d in decisions if d["episode"] == 1]
    assert known["candidate"] == ("accept" if accepted else "none")
    if accepted:
        assert (known["ask_kind"], known["candidate_at_ns"]) == ("yes_no", (5 + after_ms) * MS)
    else:
        assert known["timestamp"] == 2005 * MS + 1
        assert decisions[-1]["candidate"] == "none" and "episode" in decisions[-1]["unknown"]


@pytest.mark.parametrize("word", ["haan", "nahi"])
def test_no_short_class_during_explanation(word):
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    s.words("final", 3 * MS, word, None)
    d, = s.end(5 * MS)
    assert d["candidate"] == "none" and d["outcome"] == "agree_continue"


@pytest.mark.parametrize(("mode", "source", "cap"), MODES)
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_first_relevant_interim_anchors_non_sliding_cap(mode, source, cap, offset):
    s = Script(mode)
    s.push("generation_open", 0)
    s.push(f"{source}_start", 5 * MS)
    s.words("interim", 7 * MS, "hmm", None)
    start = 42 * MS
    s.words("interim", start, "stop", "attention")
    s.words("interim", start + cap * MS - 2, "stop", "attention")
    completed = start + cap * MS + offset
    s.words("final", completed, "stop", "attention")
    d, = s.end(completed + MS)
    assert d["candidate"] == ("accept" if offset <= 0 else "expired")
    assert d["candidate_at_ns"] == (completed if offset <= 0 else None)


def test_one_comparison_per_episode_even_with_multiple_finals():
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    for at in range(3, 6):
        s.words("final", at * MS, "stop", "attention")
    s.push("legacy_accept", 8 * MS)
    s.push("vad_stop", 10 * MS)
    s.push("vad_start", 15 * MS)
    s.words("final", 20 * MS, "haan", None)
    s.push("generation_close", 30 * MS)
    d1, d2 = s.end(32 * MS)
    assert [d["episode"] for d in (d1, d2)] == [1, 2]
    assert d1["generation"] == d2["generation"] == 1
    assert (d1["outcome"], d1["candidate_at_ns"], d1["legacy_at_ns"], d1["delay_ms"]) == (
        "agree_accept", 3 * MS, 8 * MS, -5,
    )
    assert d2["outcome"] == "agree_continue"


@pytest.mark.parametrize(("mode", "source", "missing"), [
    ("deepgram_flux", None, "episode"), ("unknown", "user_turn", "turn_mode"),
])
def test_incomplete_evidence_preserves_legacy(mode, source, missing):
    s = Script(mode)
    s.push("generation_open", 0)
    if source:
        s.push(f"{source}_start", MS)
    s.words("final", 5 * MS, "stop", "attention")
    s.push("legacy_accept", 6 * MS)
    d, = s.end(7 * MS)
    assert d["candidate"] == "none" and missing in d["unknown"]
    assert (d["outcome"], d["legacy_at_ns"]) == ("legacy_accept_no_veto", 6 * MS)


def test_preferred_source_seen_prevents_fallback_and_speech_must_overlap_generation():
    s = Script()
    s.push("vad_start", 0)
    s.push("vad_stop", MS)
    s.push("generation_open", 2 * MS)
    s.words("final", 3 * MS, "stop", "attention")
    s.push("provider_start", 2003 * MS)
    event = s.words("final", 2004 * MS, "stop", "attention")
    assert event["episode"] == "unknown"
    d, = s.end(2010 * MS)
    assert d["candidate"] == "none" and d["episode"] == "unknown"


async def test_legacy_events_are_read_incrementally_even_at_terminal():
    events = [{"kind": "irrelevant"}]
    cursors = []

    def reader(cursor):
        cursors.append(cursor)
        return events[cursor:]

    sink = ShadowSink()
    observer = ShadowTurnObserver(lambda _: BASE_CONTEXT, ShadowLedger("segmented"), sink, reader)

    async def push(frame, at):
        await observer.on_push_frame(FramePushed(None, None, frame, FrameDirection.DOWNSTREAM, at))

    await push(frames.BotStartedSpeakingFrame(), MS)
    await push(frames.VADUserStartedSpeakingFrame(), 2 * MS)
    events.append({"kind": "barge_in_provisional"})
    await push(frames.InputAudioRawFrame(bytes(8), 16000, 1), 3 * MS)
    await push(frames.InterruptionFrame(), 4 * MS)
    events.extend([
        {"kind": "barge_in_confirmed", "reason": "transcript"},
        {"kind": "barge_in_resumed"},
        {"kind": "barge_in_background_shadow"},
        {"kind": "barge_in_background_suppressed"},
    ])
    await push(frames.EndFrame(), 5 * MS)
    assert cursors == [0, 1, 1, 2]
    assert len(events) == 6 and sink.errors == 0
    d, = [r for r in sink.records if r["kind"] == "interrupt_decision"]
    assert (d["legacy_reason"], d["legacy_at_ns"], d["provisional"], d["resumed"]) == ("transcript", 4 * MS, True, True)
    assert set(d["background_events"]) == {"barge_in_background_shadow", "barge_in_background_suppressed"}
    assert d["veto"] == "none" and d["outcome"] == "legacy_accept_no_veto"


def test_rules_are_clock_free_and_have_no_effectful_ports():
    tree = ast.parse(Path(turn_decisions.__file__).read_text())
    forbidden = {"push_frame", "queue_frame", "queue_frames", "broadcast_frame", "broadcast_interruption",
                 "create_task", "add_event", "flush_event", "flush_event_soon", "cancel", "setattr"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            prefix = f"{node.module}." if isinstance(node, ast.ImportFrom) else ""
            names = [prefix + alias.name for alias in node.names]
            for name in names:
                assert name.split(".")[0] != "pipecat"
                assert name != "voice_runtime.brain" and not name.startswith("voice_runtime.brain.")
        if isinstance(node, ast.Attribute):
            assert node.attr not in forbidden
        if isinstance(node, ast.Call):
            called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)
            assert called not in forbidden | {"time", "monotonic", "monotonic_ns", "perf_counter", "now"}


def test_late_veto_cannot_undo_legacy_but_is_available_to_a_later_short_decision():
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    s.push("legacy_accept", 2 * MS)
    s.push("veto_result", 3 * MS, veto=VetoResult("vad", 1, 1, "echo_only"))
    s.words("final", 4 * MS, "stop", "attention")
    d, = s.end(5 * MS)
    assert (d["outcome"], d["legacy_at_ns"], d["candidate"], d["candidate_at_ns"]) == (
        "late_veto_ignored", 2 * MS, "vetoed", None,
    )


def test_each_audible_generation_is_scored_once_inside_continuous_speech():
    s = Script()
    s.push("vad_start", 0)
    s.push("generation_open", MS)
    s.push("legacy_accept", 2 * MS)
    s.words("final", 3 * MS, "stop", "attention")
    s.push("generation_close", 4 * MS)
    s.push("generation_open", 5 * MS)
    s.words("final", 6 * MS, "stop", "attention")
    s.push("veto_result", 7 * MS, veto=VetoResult("vad", 1, 1, "echo_only"))
    d1, d2 = s.end(8 * MS)
    assert (d1["generation"], d1["outcome"], d1["delay_ms"]) == (1, "agree_accept", 1)
    assert (d2["generation"], d2["outcome"], d2["veto"]) == (2, "v2_only_accept", "none")
    assert d1["episode"] == d2["episode"] == 1


def test_duplicate_frame_ids_do_not_reopen_expired_comparisons():
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    s.words("final", 2 * MS, "stop", "attention", frame_id=100)
    s.push("vad_stop", 3 * MS)
    assert s.words("final", 2100 * MS, "stop", "attention", frame_id=100) is None
    d, = s.end(2110 * MS)
    assert d["episode"] == 1 and d["candidate"] == "accept"


def test_terminal_freezes_decisions_but_preserves_late_frame_observations():
    s = Script()
    s.push("generation_open", 0)
    s.push("vad_start", MS)
    s.push("terminal", 2 * MS)
    late = s.words("final", 3 * MS, "stop", "attention")
    assert late["kind"] == "final" and late["timestamp"] == 3 * MS
    d, = s.end(4 * MS)
    assert (d["candidate"], d["timestamp"]) == ("none", 2 * MS)
