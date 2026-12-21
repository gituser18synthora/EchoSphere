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


# Native Sarvam is not in this list since 2026-12-19: the local VAD owns its
# turn, so its episode and endpoint are the local ones (see the next test).
@pytest.mark.parametrize(("mode", "silence"), [
    ("deepgram_flux", "unknown"), ("unknown", "unknown"),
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


def test_native_sarvam_reads_the_local_vad_like_manual():
    script = [
        ("user_turn_start", 0), ("provider_start", 10), ("vad_start", 15), ("vad_stop", 25),
        ("vad_start", 50), ("vad_stop", 55), ("vad_start", 80), ("vad_stop", 85),
        ("provider_stop", 100), ("user_turn_stop", 300),
    ]
    native, = _end_of_thought_records("sarvam_realtime_native_vad", script)
    manual, = _end_of_thought_records("local_sarvam_realtime_manual", script)
    for key in ("cadence_ms", "legacy_silence_ms", "candidate_total_ms", "relation"):
        assert native[key] == manual[key], key
    assert native["cadence_ms"] is not None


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


def _event(kind, **fields):
    # Deliberately unrelated to every script push and observer receipt clock.
    return {"kind": kind, "at": "unparseable-wall-clock", **fields}


def _records(script, kind):
    return [r for r in script.decisions if r["kind"] == kind]


@pytest.mark.parametrize(("side_effect", "tools", "ask", "critical", "tool_input", "candidate", "outcome"), [
    (True, "none", True, True, False, "prepend_reply_then_reask_pending_question", "both_prompt_candidate_prepends"),
    (False, "none", True, False, False, "reask_pending_question", "legacy_redelivers_candidate_prompts"),
    (False, "same_turn", False, True, True, "prepend_reply_then_ask_repeat", "both_prompt_candidate_prepends"),
    (False, "previous_turn", False, False, False, "ask_repeat", "legacy_redelivers_candidate_prompts"),
    (True, "no_turn", True, None, None, "reask_pending_question", "unknown"),
])
def test_cv_c337303f00bb_cut_reply_uses_originating_turn(side_effect, tools, ask, critical, tool_input, candidate,
                                                         outcome):
    s = Script()
    tool = _event("tool_executed", result="private-tool-output")
    if tools == "previous_turn":
        s.push("user_turn_start", 0)
        s.push("user_turn_stop", MS, events=[tool, _event("orchestration_turn")])
    if tools != "no_turn":
        s.push("user_turn_start", MS + 1)
        s.push("user_turn_stop", MS + 2)
    s.push("generation_open", 2 * MS, context=replace(BASE_CONTEXT, workflow_side_effects=side_effect,
                                                      ask_presented=ask))
    s.push("vad_start", 3 * MS, events=[tool] if tools == "same_turn" else [])
    s.push("legacy_accept", 1152 * MS, context=replace(BASE_CONTEXT, workflow_side_effects=not side_effect,
                                                       ask_presented=not ask))
    s.push("generation_close", 1200 * MS, events=[tool])  # too late for this cut
    s.push("vad_stop", 1210 * MS)
    s.push("final_missing", 1260 * MS, events=[_event("stt_final_missing", generation=79)])
    assert not _records(s, "recovery_decision")
    resolved = _event("stt_repeat_requested", attempt=1, action="resume_interrupted_reply")
    s.push("tts_stop", 4000 * MS, events=[resolved, resolved])  # beyond the transcript lookback
    s.end(4050 * MS)
    assert _records(s, "recovery_decision") == [dict(
        kind="recovery_decision", generation=1, interrupted=True, timestamp=4000 * MS,
        event_time_source="read_at_push", trigger="missing_final_cut", legacy_action="resume_interrupted_reply",
        candidate_action=candidate, outcome=outcome, critical=critical, legacy_unheard=True,
        ask_presented=ask, workflow_side_effects=side_effect, tool_executed_same_turn=tool_input,
    )]
    assert "private-tool-output" not in repr(s.decisions)


@pytest.mark.parametrize(("trigger", "action", "cut", "unheard"), [
    ("notice_only", "redeliver_once", True, True),
    ("reply_still_playing", "none", False, None),
    ("provisional_released", "resume_parked", False, None),
])
def test_recovery_notice_still_playing_and_uncommitted_park(trigger, action, cut, unheard):
    s = Script()
    s.push("user_turn_start", 0)
    s.push("user_turn_stop", 1)
    s.push("generation_open", 2, context=BASE_CONTEXT)
    s.push("vad_start", MS)
    if cut:
        s.push("legacy_accept", 2 * MS)
        s.push("final", 3 * MS, events=[_event("recording_announcement_ignored", text="private notice")])
        assert not _records(s, "recovery_decision")
        events = [_event("bot_reply_resumed_after_announcement", chars=18)]
    elif trigger == "reply_still_playing":
        s.push("final_missing", 3 * MS, events=[_event("stt_final_missing", generation=72)])
        events = [_event("stt_final_missing_ignored", generation=72, reason="reply_still_playing")]
    else:
        s.push("tts_stop", 3 * MS, events=[_event("barge_in_provisional")])
        s.push("vad_stop", 3 * MS + 1)
        events = [_event("barge_in_resumed")]
    s.push("generation_close", 4 * MS, events=events)
    s.end(5 * MS)
    assert _records(s, "recovery_decision") == [dict(
        kind="recovery_decision", generation=1, interrupted=cut, timestamp=4 * MS, event_time_source="read_at_push",
        trigger=trigger, legacy_action=action, candidate_action=action, outcome="agree",
        critical=False if cut else None, legacy_unheard=unheard, ask_presented=False,
        workflow_side_effects=False, tool_executed_same_turn=False if cut else None,
    )]
    assert "private notice" not in repr(s.decisions)


def _guidance_episode(s, ms, events, *, ask=True):
    context = replace(BASE_CONTEXT, ask_presented=ask, bot_speaking=False)
    s.push("vad_start", ms * MS)
    s.push("user_turn_start", (ms + 1) * MS)
    s.push("vad_stop", (ms + 2) * MS)
    s.push("user_turn_stop", (ms + 3) * MS, context=context, events=events)
    return _records(s, "guidance_opportunity")[-1]


def _reject(reason):
    return _event("stt_segment_rejected", reason=reason, text="private rejected sentence")


def test_guidance_persistence_shared_cooldown_and_lifetime_budget():
    s = Script()
    fail = [_reject("noise_duration")]
    first = _guidance_episode(s, 0, fail * 2)
    assert (first["outcome"], first["decision"], first["reason"]) == ("failure", "suppress", "single_failure")
    excluded = _guidance_episode(s, 1000, [_reject("low_confidence")])
    assert excluded["outcome"] == "excluded"
    for at, expected, budget in [(2000, None, 1), (32_000, "cooldown", 1), (62_000, None, 2),
                                 (122_000, "budget", 2)]:
        record = _guidance_episode(s, at, fail)
        assert record["decision"] == ("suppress" if expected else "deliver")
        assert (record["reason"], record["budget_used"]) == (expected, budget)
        assert record["timestamp"] == record["event_at_ns"] == (at + 3) * MS
        assert record["event_time_source"] == "read_at_push"
        assert (record["wf_repeat"], record["clarify"]) == ("none", "none")   # plan Step 7: no longer unknown
    assert len(_records(s, "guidance_opportunity")) == 6
    assert "private rejected sentence" not in repr(s.decisions)


def _repair_turn(repair, reason=None):
    return [_event("stt_segment_appended"), _event("repair_selected", repair=repair, reason=reason),
            _event("orchestration_turn")]


def test_a_clarify_for_no_usable_content_is_a_failure_and_its_audio_starts_the_cooldown():
    """Plan Step 7: the generic clarify is a repair, not understanding."""
    s = Script()
    first = _guidance_episode(s, 0, _repair_turn("clarify", "too_short"))
    assert (first["outcome"], first["clarify"], first["wf_repeat"]) == ("failure", "selected", "none")
    s.push("generation_open", 10 * MS, context=replace(BASE_CONTEXT, ask_presented=True))
    s.push("generation_close", 100 * MS)
    second = _guidance_episode(s, 1000, [_reject("no_speech")])
    assert (second["outcome"], second["decision"], second["reason"]) == ("failure", "suppress", "cooldown")


def test_a_low_confidence_clarify_is_no_failure_but_its_audio_starts_the_cooldown():
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    low = _guidance_episode(s, 1000, _repair_turn("clarify", "low_confidence_intent:pay_now"))
    assert (low["outcome"], low["clarify"]) == ("excluded", "selected")
    s.push("generation_open", 1010 * MS, context=replace(BASE_CONTEXT, ask_presented=True))
    s.push("generation_close", 1100 * MS)
    third = _guidance_episode(s, 2000, [_reject("no_speech")])
    assert (third["outcome"], third["decision"], third["reason"]) == ("failure", "suppress", "cooldown")


def test_a_workflow_repeat_read_with_its_own_audio_is_a_delivered_failure():
    s = Script()
    context = replace(BASE_CONTEXT, ask_presented=True, bot_speaking=False)
    s.push("vad_start", 0)
    s.push("user_turn_start", MS)
    s.push("vad_stop", 2 * MS)
    s.push("user_turn_stop", 3 * MS, context=context)
    s.push("generation_open", 900 * MS, context=replace(BASE_CONTEXT, ask_presented=True),
           events=_repair_turn("wf_repeat"))
    record = _records(s, "guidance_opportunity")[-1]
    assert (record["outcome"], record["wf_repeat"], record["clarify"]) == ("failure", "delivered", "none")
    assert (record["decision"], record["reason"]) == ("suppress", "not_eligible")   # the bot is answering
    s.push("generation_close", 1000 * MS)
    later = _guidance_episode(s, 2000, [_reject("no_speech")])
    assert (later["decision"], later["reason"]) == ("suppress", "cooldown")


def test_a_repair_chosen_but_never_heard_starts_no_cooldown():
    s = Script()
    first = _guidance_episode(s, 0, _repair_turn("clarify", "empty_input"))
    assert (first["outcome"], first["decision"], first["reason"]) == ("failure", "suppress", "single_failure")
    second = _guidance_episode(s, 1000, [_reject("no_speech")])      # the caller speaks before its audio
    assert (second["outcome"], second["decision"], second["reason"]) == ("failure", "deliver", None)


def test_a_second_failure_answered_by_a_clarify_is_where_guidance_would_go():
    """The slot Step 7 would fill: the generic clarify after a first failure."""
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    slot = _guidance_episode(s, 1000, _repair_turn("clarify", "too_short"))
    assert (slot["outcome"], slot["decision"], slot["budget_used"]) == ("failure", "deliver", 1)


def test_only_the_generic_repairs_are_read():
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    other = _guidance_episode(s, 1000, _repair_turn("identity_reask", "too_short"))
    assert (other["outcome"], other["clarify"], other["wf_repeat"]) == ("understood", "none", "none")
    s.push("generation_open", 1010 * MS, context=replace(BASE_CONTEXT, ask_presented=True))
    s.push("generation_close", 1100 * MS)
    _guidance_episode(s, 2000, [_reject("no_speech")])
    second = _guidance_episode(s, 3000, [_reject("no_speech")])     # no shared cooldown from it (§5)
    assert (second["decision"], second["reason"]) == ("deliver", None)


@pytest.mark.parametrize("repair", [_event("silence_prompt", attempt=1, after_hold=False),
                                    _event("stt_repeat_requested", attempt=1, action="ask_repeat")])
def test_shared_cooldown_uses_delivered_legacy_repair_read_time(repair):
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    s.push("tts_stop", 1000 * MS, events=[repair])
    s.push("generation_open", 1005 * MS, context=replace(BASE_CONTEXT, ask_presented=True))
    s.push("generation_close", 1100 * MS)
    record = _guidance_episode(s, 21_000, [_reject("weak_signal:short_duration+single_token")])
    assert (record["reason"], record["budget_used"]) == ("cooldown", 0)


@pytest.mark.parametrize(("code", "classification", "outcome"), [
    ("no_speech", "intelligibility", "failure"), ("noise_duration", "intelligibility", "failure"),
    ("impossible_rate", "intelligibility", "failure"), ("weak_signal:single_token+brief", "intelligibility", "failure"),
    ("weak_signal:single_token+bot_audio_overlap", "excluded", "excluded"),
    *((code, "excluded", "excluded") for code in
      ("low_confidence", "unsupported_script", "unsupported_language", "empty", "recording_announcement")),
    ("new_reason_code", "unknown", "unknown"),
])
def test_guidance_keeps_only_rejection_code(code, classification, outcome):
    s = Script()
    record = _guidance_episode(s, 0, [_reject(code)])
    assert (record["rejection_reason"], record["rejection_class"], record["outcome"]) == (code, classification, outcome)
    assert "private rejected sentence" not in repr(s.decisions)


def test_guidance_missing_requires_repair_and_understanding_resets_failures():
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    success = _guidance_episode(s, 100, [_reject("no_speech"), _event("stt_segment_appended"), _event("orchestration_turn")])
    assert success["outcome"] == "understood" and success["decision"] == "suppress"
    s.push("vad_start", 200 * MS)
    s.push("vad_stop", 210 * MS)
    s.push("final_missing", 220 * MS, events=[_event("stt_final_missing", generation=47)])
    assert len(_records(s, "guidance_opportunity")) == 2
    s.push("tts_stop", 230 * MS, events=[_event("stt_repeat_requested", action="ask_repeat", attempt=1)])
    attempt = _records(s, "guidance_opportunity")[-1]
    assert (attempt["episode"], attempt["outcome"], attempt["reason"]) == (3, "failure", "single_failure")


@pytest.mark.parametrize("guard", ["hold", "closing", "pending_final", "unknown_source"])
def test_guidance_guard_and_opt_out(guard):
    failure = turn_decisions.GuidanceAttempt(("vad", 1), 1000, "failure")
    attempts = [failure, replace(failure, episode=("vad", 2), blocker=guard)]
    assert turn_decisions.guidance_decision(attempts, (), 1100, 0, False) == ("suppress", guard)
    assert turn_decisions.guidance_decision(attempts, (), 1100, 0, True) == ("suppress", "opted_out")


def test_guidance_history_limits_and_duplicate_episode():
    a = turn_decisions.GuidanceAttempt(("vad", 1), 0, "failure")
    b = replace(a, episode=("vad", 2), at_ms=60_000)
    decide = turn_decisions.guidance_decision
    assert decide([a, b], [], 60_000, 0, False) == ("deliver", None)
    assert decide([a, b], [0], 60_000, 0, False) == ("deliver", None)
    assert decide([a, b], [], 60_001, 0, False) == ("suppress", "single_failure")
    assert decide([a, a], [], 10, 0, False) == ("suppress", "single_failure")


def _cut_and_recover(s, accept_events=()):
    s.push("vad_start", 10 * MS)
    s.push("legacy_accept", 11 * MS, events=accept_events)
    # Another accept reads a tool at the same push time, after the first accept.
    s.push("legacy_accept", 11 * MS, events=[_event("tool_executed")])
    s.push("tts_stop", 12 * MS, events=[_event("stt_repeat_requested", action="resume_interrupted_reply")])
    rec, = _records(s, "recovery_decision")
    return rec


def test_same_turn_tool_survives_orchestration_marker_and_filler_generation():
    s = Script()
    s.push("user_turn_start", 0, events=[_event("irrelevant")])
    # The tool occupies the first position in the stop's unread slice.
    s.push("user_turn_stop", MS, events=[_event("tool_executed")])
    s.push("tts_stop", 2 * MS, events=[_event("orchestration_turn")])
    s.push("generation_open", 3 * MS, context=BASE_CONTEXT)  # filler
    s.push("generation_close", 4 * MS)
    s.push("generation_open", 5 * MS, context=BASE_CONTEXT)  # reply
    rec = _cut_and_recover(s)
    assert rec["generation"] == 2 and rec["tool_executed_same_turn"] is True
    assert rec["critical"] is True and rec["outcome"] == "both_prompt_candidate_prepends"


def test_previous_turn_tool_precedes_reply_turn_cursor():
    s = Script()
    s.push("user_turn_start", 0)
    s.push("user_turn_stop", MS, events=[_event("tool_executed")])
    s.push("user_turn_start", 2 * MS)
    s.push("user_turn_stop", 2 * MS)
    s.push("generation_open", 2 * MS, context=BASE_CONTEXT)
    rec = _cut_and_recover(s)
    assert rec["tool_executed_same_turn"] is False
    assert rec["critical"] is False and rec["outcome"] == "legacy_redelivers_candidate_prompts"


def test_tool_first_read_on_legacy_accept_counts():
    s = Script()
    s.push("user_turn_start", 0)
    s.push("user_turn_stop", MS)
    s.push("generation_open", 2 * MS, context=BASE_CONTEXT)
    rec = _cut_and_recover(s, [_event("tool_executed")])
    assert rec["tool_executed_same_turn"] is True
    assert rec["critical"] is True and rec["outcome"] == "both_prompt_candidate_prepends"


def test_greeting_tool_evidence_stays_unknown_without_a_preceding_user_turn_stop():
    s = Script()
    s.push("tts_stop", 0, events=[_event("orchestration_turn")])
    s.push("generation_open", MS, context=BASE_CONTEXT)
    s.push("user_turn_start", 2 * MS)
    s.push("user_turn_stop", 3 * MS, events=[_event("tool_executed")])
    rec = _cut_and_recover(s)
    assert rec["tool_executed_same_turn"] is None
    assert rec["critical"] is None and rec["outcome"] == "unknown"


def test_newer_speech_supersedes_the_old_cut_and_duplicate_control_counts_once():
    s = Script()
    s.push("generation_open", 0, context=BASE_CONTEXT)
    s.push("vad_start", MS)
    ignored = _event("stt_final_missing_ignored", generation=13, reason="reply_still_playing")
    s.push("tts_stop", 2 * MS, events=[ignored, ignored])
    s.push("legacy_accept", 3 * MS)
    s.push("vad_stop", 4 * MS, events=[_event("stt_final_missing", generation=14)])
    s.push("vad_start", 5 * MS)
    s.push("tts_stop", 6 * MS, events=[_event("stt_repeat_requested", action="resume_interrupted_reply")])
    rec, = _records(s, "recovery_decision")
    assert rec["trigger"] == "reply_still_playing" and not rec["interrupted"]


def test_guidance_resumed_speech_and_missing_dispositions():
    s = Script()
    unknown = _guidance_episode(s, 0, [_reject("noise_duration")], ask=False)
    assert (unknown["outcome"], unknown["reason"]) == ("unknown", "unknown_source")
    _guidance_episode(s, 100, [_reject("noise_duration")])
    ignored = _guidance_episode(s, 200, [_event("stt_final_missing", generation=13),
                                         _event("stt_final_missing_ignored", generation=13, reason="hold_active")])
    assert (ignored["outcome"], ignored["reason"], ignored["budget_used"]) == ("excluded", "hold", 0)
    s.push("vad_start", 300 * MS)
    s.push("tts_stop", 301 * MS, events=[_reject("no_speech")])
    s.words("final", 302 * MS, "private fresh final", None, ask_kind="choice")
    s.push("vad_stop", 303 * MS)
    rec = _records(s, "guidance_opportunity")[-1]
    assert (rec["reason"], rec["budget_used"]) == ("pending_final", 0)
    assert "private fresh final" not in repr(s.decisions)


async def test_generation_context_is_read_once_at_open_before_the_brain_rewinds():
    reads = []

    def snapshot(text):
        reads.append(text)
        return replace(BASE_CONTEXT, workflow_side_effects=True, ask_presented=True)

    events = []
    sink = ShadowSink()
    observer = ShadowTurnObserver(snapshot, ShadowLedger("segmented"), sink, lambda cursor: events[cursor:])

    async def push(frame, timestamp):
        await observer.on_push_frame(FramePushed(None, None, frame, FrameDirection.DOWNSTREAM, timestamp))

    await push(frames.UserStartedSpeakingFrame(), 0)
    await push(frames.UserStoppedSpeakingFrame(), 1)
    first, twin = frames.BotStartedSpeakingFrame(), frames.BotStartedSpeakingFrame()
    first.broadcast_sibling_id, twin.broadcast_sibling_id = twin.id, first.id
    await push(first, MS)
    await push(twin, MS)
    await push(frames.VADUserStartedSpeakingFrame(), 2 * MS)
    await push(frames.InterruptionFrame(), 3 * MS)
    events.append(_event("stt_repeat_requested", action="resume_interrupted_reply"))
    await push(frames.BotStoppedSpeakingFrame(), 4 * MS)
    assert reads == ["", None] and not sink.errors
    rec, = [r for r in sink.records if r["kind"] == "recovery_decision"]
    assert rec["critical"] is True and rec["candidate_action"] == "prepend_reply_then_reask_pending_question"


def test_guidance_selection_superseded_before_handoff_does_not_start_cooldown():
    s = Script()
    _guidance_episode(s, 0, [_reject("noise_duration")])
    s.push("tts_stop", 50 * MS, events=[_event("silence_prompt", attempt=1)])
    record = _guidance_episode(s, 100, [_reject("noise_duration")])
    assert record["decision"] == "deliver" and record["budget_used"] == 1
    guarded = _guidance_episode(s, 200, [_event("barge_in_background_suppressed"), _reject("noise_duration")])
    assert guarded["outcome"] == "excluded" and guarded["budget_used"] == 1


def test_opted_out_shadow_call_has_its_own_budget():
    scripts = [Script(), Script()]
    scripts[1].ledger = ShadowLedger("segmented", guidance_opted_out=True)
    for s, expected, budget in zip(scripts, ("deliver", "suppress"), (1, 0), strict=True):
        _guidance_episode(s, 0, [_reject("no_speech")])
        r = _guidance_episode(s, 100, [_reject("no_speech")])
        assert (r["decision"], r["budget_used"]) == (expected, budget)
        assert r["reason"] == ("opted_out" if budget == 0 else None)


def test_late_missing_repair_read_at_next_onset_cannot_prompt_over_new_speech():
    s = Script()
    _guidance_episode(s, 0, [_reject("no_speech")])
    s.push("vad_start", 100 * MS)
    s.push("vad_stop", 200 * MS)
    s.push("final_missing", 2300 * MS, events=[_event("stt_final_missing", generation=99)])
    s.push("vad_start", 2500 * MS, events=[_event("stt_repeat_requested", action="ask_repeat")])
    rec = _records(s, "guidance_opportunity")[-1]
    assert (rec["episode"], rec["outcome"], rec["reason"], rec["budget_used"]) == (2, "failure", "not_eligible", 0)


def test_appended_notice_excluded_without_clearing_the_unresolved_difficulty():
    s = Script()
    _guidance_episode(s, 0, [_reject("noise_duration")])
    notice = _guidance_episode(s, 100, [_event("stt_segment_appended"),
                                        _event("recording_announcement_ignored", text="private notice")])
    assert (notice["outcome"], notice["rejection_class"]) == ("excluded", "excluded")
    assert _guidance_episode(s, 200, [_reject("noise_duration")])["decision"] == "deliver"
    malformed = _guidance_episode(s, 300, [_reject("private free-form message")])
    assert malformed["rejection_class"] == "unknown" and malformed["rejection_reason"] is None
    assert "private" not in repr(s.decisions)


def test_only_last_three_eligible_episodes_count_toward_guidance():
    s = Script()
    for at, code in enumerate(("no_speech", "unclassified_code", "unclassified_code", "noise_duration")):
        rec = _guidance_episode(s, at * 1000, [_reject(code)])
    assert (rec["episode"], rec["decision"], rec["reason"]) == (4, "suppress", "single_failure")
    next_attempt = _guidance_episode(s, 4000, [_reject("no_speech")])
    assert next_attempt["decision"] == "deliver"
