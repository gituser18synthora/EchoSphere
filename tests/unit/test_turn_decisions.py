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


@pytest.mark.parametrize(("ask", "continued", "uncued", "maximum", "cap"), [
    ("choice", "Monday ya", "Mon", 150, 3150),
    ("number", "12 34", "haan", 350, 3350),
    ("date", "July aur", "July", 250, 3250),
    ("time", "three and", "three", 250, 3250),
    ("free_text", "Main Street,", "Main Street", 500, 3500),
    ("yes_no", "yes and", "haan", 0, 3000),
    ("hub", "Monday ya", "Mon", 0, 3000),
    ("none", "three and", "three", 0, 3000),
    ("unrecognized", "July aur", "July", 0, 3000),
])
def test_end_of_thought_rows(ask, continued, uncued, maximum, cap):
    positive = turn_decisions.endpoint_features(continued, (), None)
    zero = turn_decisions.endpoint_features(uncued, (), None)
    assert positive.cue and not positive.complete
    assert not zero.cue
    assert zero.complete == zero.short == (uncued == "haan")
    assert turn_decisions.extra_pause_ms(ask, positive, 2000, 3000) == (
        maximum, cap, "cue" if maximum else "no_condition",
    )
    assert turn_decisions.extra_pause_ms(ask, zero, 2000, 3000) == (
        0, cap, "complete" if zero.short else "no_condition",
    )


@pytest.mark.parametrize(("text", "option"), [(" MONDAY ya ", "monday YA"), ("straße ٢ ", " STRASSE ٢")])
def test_exact_choice_beats_an_unfinished_word_or_trailing_digit(text, option):
    features = turn_decisions.endpoint_features(text, ("other", option), None)
    assert features.cue and features.exact_option and features.word_count == 2
    assert turn_decisions.extra_pause_ms("choice", features, 2000, 3000) == (0, 3150, "no_condition")
    assert not turn_decisions.exact_option(text, (option + "x",))
    assert not turn_decisions.exact_option(text, ())


def test_endpoint_decimal_digit_and_complete_precedence():
    assert turn_decisions.endpoint_features("value ٢  ", (), None).ends_with_digit
    assert not turn_decisions.endpoint_features("value ²  ", (), None).ends_with_digit
    assert not turn_decisions.endpoint_features("   ", (), None).ends_with_digit
    complete = turn_decisions.endpoint_features("The street ends here.", (), None)
    assert complete.complete and not complete.short and not complete.cue
    assert turn_decisions.extra_pause_ms("free_text", complete, 2000, 3000) == (0, 3500, "complete")
    short_with_cue = turn_decisions.endpoint_features("haan,", (), None)
    assert short_with_cue.short and short_with_cue.cue
    assert turn_decisions.extra_pause_ms("choice", short_with_cue, 2000, 3000) == (0, 3150, "complete")


@pytest.mark.parametrize(("base", "cadence", "extra", "reason"), [
    (2400, 4000, 500, "cue"),   # row maximum
    (800, 2000, 200, "cue"),    # one quarter of the base
    (1000, 1080, 80, "cue"),    # caller cadence minus the base
    (1000, 900, 0, "cue"),
    (1000, None, 0, "unknown_cadence"),
    (None, 2000, 0, "unknown_base_pause"),
])
def test_extension_bounds(base, cadence, extra, reason):
    features = turn_decisions.endpoint_features("Main Street,", (), None)
    assert turn_decisions.extra_pause_ms("free_text", features, base, cadence) == (extra, 3500, reason)


@pytest.mark.parametrize(("delay", "expected_ms"), [(None, None), (0, 0), (1.25, 1250)])
def test_identifier_precedes_endpoint_shortcuts(delay, expected_ms):
    for text, ordinary in (("12 34", (350, 3350, "cue")), ("haan", (0, 3350, "complete"))):
        features = turn_decisions.endpoint_features(text, (), delay)
        assert features.identifier_delay_ms == expected_ms
        assert turn_decisions.extra_pause_ms("number", features, 2000, 3000) == (
            ordinary if delay is None else (0, 3350, "identifier")
        )


@pytest.mark.parametrize(("gaps", "cadence"), [
    ([], None), ([100], None), ([100, 200], 150), ([800, 100, 600], 600),
    ([99, 100, 800, 600], 600),
])
def test_cadence_uses_only_the_last_three_gaps(gaps, cadence):
    assert turn_decisions.within_thought_pause_ms(gaps) == cadence


def _end_of_thought_records(mode, sequence, base=1000):
    ledger = ShadowLedger(mode, base_pause_ms=base)
    features = turn_decisions.endpoint_features("Main Street,", (), None)
    context = replace(BASE_CONTEXT, ask_kind="free_text", ask_presented=True)
    records = []
    for frame_id, (kind, at_ms) in enumerate(sequence):
        ledger.observe(Observation(
            kind, at_ms * MS, (at_ms + 800 * frame_id) * MS, "DOWNSTREAM", frame_id,
            context=context if kind == "user_turn_stop" else None,
            endpoint_features=features if kind == "user_turn_stop" else None,
        ))
        records.extend(r for r in ledger.drain_decisions() if r["kind"] == "end_of_thought")
    return records


@pytest.mark.parametrize("mode", ["local_legacy_sarvam", "local_sarvam_realtime_manual", "segmented"])
def test_only_within_turn_vad_gaps_contribute_to_call_cadence(mode):
    one, two, three = _end_of_thought_records(mode, [
        ("vad_start", 0), ("vad_stop", 10),                       # before the user turn
        ("user_turn_start", 20), ("vad_start", 100), ("vad_stop", 200),
        ("vad_start", 1000), ("vad_stop", 1010),                  # first gap 800 ms
        ("generation_open", 1100), ("generation_close", 1200),
        ("vad_start", 2000), ("vad_stop", 2010),                  # exclude 990 ms
        ("user_turn_stop", 2110),
        ("user_turn_start", 2500), ("vad_start", 3000), ("vad_stop", 3100),
        ("vad_start", 4500), ("vad_stop", 4600),                  # second gap 1400 ms
        ("user_turn_stop", 5100), ("user_turn_stop", 5101),       # duplicate stop
        ("user_turn_start", 6000), ("user_turn_stop", 6200),      # no fresh physical close
    ])
    assert (one["cadence_ms"], one["reason"], one["extra_ms"]) == (None, "unknown_cadence", 0)
    assert (one["legacy_silence_ms"], one["candidate_total_ms"], one["relation"]) == (100, 100, "same")
    assert (two["cadence_ms"], two["extra_ms"], two["reason"]) == (1100, 100, "cue")
    assert (two["legacy_silence_ms"], two["candidate_total_ms"], two["relation"]) == (500, 600, "later")
    assert two["ask_kind"] == "free_text" and two["word_count"] == 2
    assert three["legacy_silence_ms"] == three["candidate_total_ms"] == three["relation"] == "unknown"


@pytest.mark.parametrize(("mode", "silence"), [
    ("sarvam_realtime_native_vad", 200), ("deepgram_flux", "unknown"), ("unknown", "unknown"),
])
def test_remote_endpoint_never_infers_local_vad_cadence(mode, silence):
    end, = _end_of_thought_records(mode, [
        ("user_turn_start", 0), ("provider_start", 10), ("vad_start", 15), ("vad_stop", 25),
        ("vad_start", 50), ("vad_stop", 55), ("vad_start", 80), ("vad_stop", 85),
        ("provider_stop", 100), ("user_turn_stop", 300),
    ])
    assert end["cadence_ms"] is None and "cadence_ms" in end["unknown"]
    assert end["legacy_silence_ms"] == end["candidate_total_ms"] == silence
    assert end["relation"] == ("unknown" if silence == "unknown" else "same")


def test_open_vad_span_only_supplies_silence_after_its_close():
    first, second = _end_of_thought_records("segmented", [
        ("user_turn_start", 0), ("vad_start", 10), ("user_turn_stop", 20),
        ("user_turn_start", 40), ("vad_stop", 60), ("user_turn_stop", 90),
    ])
    assert first["legacy_silence_ms"] == "unknown"
    assert second["legacy_silence_ms"] == 30


@pytest.mark.parametrize(("silence", "total", "relation"), [
    (3249, 3499, "later"), (3250, 3500, "later"), (3251, 3500, "later"),
    (3499, 3500, "later"), (3500, 3500, "same"), (3501, 3500, "earlier"),
])
def test_endpoint_total_is_clamped_at_the_row_cap(silence, total, relation):
    end, = _end_of_thought_records("segmented", [
        ("user_turn_start", 0), ("vad_start", 0), ("vad_stop", 100),
        ("vad_start", 2100), ("vad_stop", 2200), ("vad_start", 4200), ("vad_stop", 4300),
        ("user_turn_stop", 4300 + silence),
    ])
    assert (end["cadence_ms"], end["extra_ms"], end["hard_cap_ms"]) == (2000, 250, 3500)
    assert (end["legacy_silence_ms"], end["candidate_total_ms"], end["relation"]) == (silence, total, relation)
