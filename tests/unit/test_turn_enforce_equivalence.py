"""Step 6a6. Compare the default local Silero / legacy Sarvam decisions offline."""

import ast
import asyncio
import time
from collections import Counter
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import FramePushed
from pipecat.turns.types import ProcessFrameResult

from shared.config import get_settings
from shared.orchestration import lang
from tests.unit import test_closing_lifecycle as closing
from tests.unit import test_turn_shadow_production_mode as clips
from tests.unit.test_turn_admission_settings import _admit, _config
from tests.unit.test_turn_contact_rule import StubBrain
from voice_runtime import barge_in, turn_decisions, turn_shadow
from voice_runtime.audio_gate import CallerAudioGate
from voice_runtime.caller_level import CallerLevelBaseline
from voice_runtime.identifier_capture import IdentifierCapture
from voice_runtime.turn_context import ASK_KINDS, BrainTurnContext


MS = 1_000_000
MODE = "local_legacy_sarvam"
AGREEMENTS = {"agree_accept", "agree_continue", "legacy_accept_no_veto"}


@pytest.mark.parametrize("smart_turn", [False, True], ids=["default", "smart"])
@pytest.mark.parametrize("clip_id", list(clips.CLIPS))
def test_replay_decisions(clip_id, smart_turn, record_property):
    # Keep the harness's digest, offline transport, skip and privacy boundaries.
    with clips.private_clip(clip_id) as (clip, path):
        run = clips.replay("shadow", clip, path, smart_turn=smart_turn)
        sink = run.sink
        clips.check(sink is not None and sink.terminal_seen, "incomplete shadow run")
        clips.check(sink.errors == sink.dropped == sink.open_comparisons == 0, "shadow integrity")
        accepts, stops, ends, counts = Counter(), [], [], Counter()
        failures = []
        for index, record in enumerate(sink.records):
            kind = record["kind"]
            if kind == "speech_close" and record["source"] == "user_turn":
                stops.append((record["span"], record["timestamp"]))
            if kind not in ("interrupt_decision", "end_of_thought"):
                continue
            label = f"{kind}[{index}]"
            clips.check(record["turn_mode"] == MODE, f"{label} mode")
            if kind == "interrupt_decision":
                outcome = record["outcome"]
                counts[outcome] += 1
                if outcome not in AGREEMENTS:
                    failures.append(f"{label} {outcome}")
                if record["legacy"] == "accept":
                    accepts[record["generation"], record["legacy_at_ns"]] += 1
            else:
                ends.append((record["user_turn"], record["timestamp"]))
                relation = record["relation"]
                counts[relation] += 1
                if record["extra_ms"] != 0:
                    failures.append(f"{label} nonzero extra pause")
                legacy = record["legacy_silence_ms"]
                candidate = record["candidate_total_ms"]
                if not (isinstance(legacy, (int, float)) and isinstance(candidate, (int, float))
                        and candidate <= legacy and relation in ("same", "earlier")):
                    failures.append(f"{label} end comparison {relation}")
        record_property("decision_counts", dict(counts))
        clips.check(accepts == Counter(run.audit.accepts), "missing or duplicate legacy accept")
        clips.check(ends == stops, "missing or duplicate turn end")
        clips.check(not failures, ", ".join(failures))


def admission(policy):
    config = _config()
    config.stt.update(provider="sarvam", model="saaras:v3")
    settings = get_settings().model_copy(update={"turn_policy": policy, "sarvam_realtime_stt": False})
    result = _admit(config, "telephony", settings)
    assert result.turn_mode == MODE
    return result


@pytest.fixture(scope="module")
def defaults():
    result = admission("shadow")
    assert result.policy == "shadow" and not result.tenant_keys
    return result.turn


def strategy_for(brain, turn, **hooks):
    level = brain._caller_level
    return barge_in.WordConfirmedBargeInStrategy(
        min_words=round(turn["barge_in_min_words"]),
        vad_fallback_secs=turn["barge_in_vad_fallback_secs"],
        provisional_duck=turn["barge_in_duck_enabled"] >= 0.5,
        commit_secs=turn["barge_in_commit_secs"],
        require_transcript=turn["barge_in_require_transcript"] >= 0.5,
        meaningful_words=round(turn["barge_in_meaningful_words"]),
        start_protection=turn["background_start_protection"] >= 0.5,
        short_final_context=brain._short_barge_in_context,
        speech_classifier=(lambda: level.classify_live(brain._audio_gate)) if level else None,
        enforce_background=bool(level and level.enforce),
        caller_reference_ready=lambda: bool(level and level.established),
        **hooks,
    )


def final(text):
    return frames.TranscriptionFrame(text=text, user_id="synthetic", timestamp="t", finalized=True)


# Exercise the full class cross product even where the real brain would
# decline a hint (e.g. no pending question). Also run the real context reader.
FINALS = (
    ("stop", "attention", "stop"),
    ("yes", "answer", "answer"),
    ("hello", "attention", "contact"),
    ("cobalt lantern", "other", "other"),
    ("", None, None),
)
AGES = (None, 1900, 2000, 2001)


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(ns=0, time=time.time, perf_counter=time.perf_counter)
    clock.monotonic = lambda: clock.ns / 1_000_000_000
    clock.monotonic_ns = lambda: clock.ns
    monkeypatch.setattr(barge_in, "time", clock)
    return clock


async def clock_final(brain, defaults, clock, text, age_ms, audible, case):
    strategy = strategy_for(brain, defaults)
    starts = []

    @strategy.event_handler("on_user_turn_started")
    async def started(_, params):
        if params.enable_interruptions:
            starts.append(clock.ns)

    clock.ns = 1000 * MS
    if audible:
        await strategy.process_frame(frames.BotStartedSpeakingFrame())
    clock.ns += 100 * MS
    opened = clock.ns
    await strategy.process_frame(frames.VADUserStartedSpeakingFrame())
    clock.ns += (500 if brain._caller_level else 250) * MS
    closed = None
    if age_ms is not None:
        closed = clock.ns
        await strategy.process_frame(frames.VADUserStoppedSpeakingFrame())
        clock.ns += age_ms * MS
    # A quiet VAD start is not an interruption on the final.
    assert starts == ([] if audible else [opened]), case
    starts.clear()
    span = turn_decisions.SpeechSpan("vad", 1, opened, closed)
    episode = turn_decisions.episode_span("vad", {"vad": span}, clock.ns, turn_shadow._LOOKBACK_NS)
    assert (episode is not None) == (age_ms is None or age_ms <= 2000), case
    frame = final(text)
    context = BrainTurnContext(brain).snapshot(frame.text)
    assert not context.unknown, case
    candidate = turn_decisions.short_word_decision(context.short_word_class, episode, audible)
    decision_at = clock.ns
    result = await strategy.process_frame(frame)
    assert (result == ProcessFrameResult.STOP) == bool(starts), case
    assert not starts or starts == [decision_at], case
    return context, candidate == "accept", bool(starts)


@pytest.mark.parametrize("class_fixture", [True, False], ids=["all-classes", "brain-context"])
async def test_short_final_is_never_accepted_ahead_of_legacy(clock, defaults, class_fixture, record_property):
    counts = Counter()
    for ask, (text, hint, expected), age_ms, audible in product(
        sorted(ASK_KINDS), FINALS, AGES, (False, True),
    ):
        case = (ask, expected, age_ms, audible)
        brain = StubBrain(ask)
        brain._bot_speaking = brain._reply_audio_started = audible
        if class_fixture:
            brain._short_barge_in_context = lambda _, value=hint: value
        context, candidate, legacy = await clock_final(brain, defaults, clock, text, age_ms, audible, case)
        assert context.ask_kind == ask, case
        if class_fixture:
            assert context.short_word_class == expected, case
        assert not candidate or legacy, case
        counts["cases"] += 1
        counts["candidate"] += candidate
        counts["legacy"] += legacy
    record_property("grid", dict(counts))
    assert counts["candidate"] == (2 * len(ASK_KINDS) if class_fixture else len(ASK_KINDS) + 2) * 3


# Candidate-only accepts. Each row below must be reached in its named state.
# In particular, none of these is an allowed outcome on an arbitrary replay.
KNOWN_DIFFERENCES = {
    "probe_contact": "Presence answers the probe in shadow, but legacy holds a contact check first.",
    "questioning_yes": "Question punctuation routes a bare affirmative to the same contact hold.",
    "hum_yes": "The label is affirmative, but the arbiter rules out a pure hum before asking the brain.",
    "gate_changed": "Only the strategy reads the suspect segment while the level guard enforces.",
    "close_committed": "The observer reads the open goodbye and the strategy reads the committed latch.",
    "second_stop": "A second VAD stop clears legacy recency but the ledger deduplicates it.",
    "queued_final": "Push time is inside the lookback, processing time is outside.",
}


def test_the_known_differences_are_exactly_these():
    # Reviewer's edit (Step 6a6, round 3): the scheduled-read test takes its cases from the
    # table, so a row taken out would only drop its own case. The names are pinned here.
    assert set(KNOWN_DIFFERENCES) == {
        "probe_contact", "questioning_yes", "hum_yes", "gate_changed", "close_committed", "second_stop",
        "queued_final",
    }


# Rule vocabulary only. Pin the intersection independently of the hum classifier.
HUM_YES = {"হুম", "ಹೂ", "ಹೂಂ"}


def pin_grid_row(counts, case, candidate, legacy, *, short, ordinary=False, difference=None):
    # An ordinary transcript is legacy's decision. With no veto, shadow honours it.
    # Pin both directions, including the disappearance of a known difference.
    if difference:
        assert difference in KNOWN_DIFFERENCES and short and not ordinary, case
        counts[difference] += 1
    assert (candidate, legacy) == (short, ordinary or (short and not difference)), (
        case, difference, KNOWN_DIFFERENCES.get(difference),
    )
    counts.update(cases=1, candidate=int(candidate), legacy=int(legacy))


def caller_level(defaults, enforce):
    level = CallerLevelBaseline(
        margin_db=defaults["background_speech_margin_db"],
        bot_audio_allowance_db=defaults["background_bot_audio_allowance_db"],
        min_segments=round(defaults["background_baseline_min_segments"]),
        enforce=enforce,
    )
    for _ in range(level.min_segments):
        level.observe_trusted(-12)
    assert level.established
    return level


def segment(gate, suspect, live):
    gate._open = True
    gate._begin_segment()
    gate._accumulate_segment(-39 if suspect else -12, 500)
    if not live:
        gate._close_segment()
        gate._open = False


async def test_short_final_state_grid(clock, defaults, record_property):
    counts = Counter()
    for enforce, suspect, age in product((False, True), (False, True), AGES):
        level, gate = caller_level(defaults, enforce), CallerAudioGate()
        segment(gate, suspect, live=age is None)
        assert level.classify(gate.speech_snapshot()["speech_dbfs"], during_bot_audio=True).suspect is suspect
        live = level.classify_live(gate)
        assert (live.suspect if live else None) is (suspect if age is None else None)
        flags = product((False, True), repeat=5)
        for ask, (text, _, word), (audible, probe, heard, capture, latched) in product(
            sorted(ASK_KINDS), FINALS, flags,
        ):
            case = (ask, word, age, audible, probe, heard, capture, latched, enforce, suspect)
            brain = StubBrain(ask, probe=probe, heard=heard)
            brain._caller_level, brain._audio_gate = level, gate
            brain._bot_speaking = brain._reply_audio_started = audible
            brain._closing = latched
            if capture:
                brain._identifier_capture = IdentifierCapture("sample", "code", "reference", {})
            context, candidate, legacy = await clock_final(brain, defaults, clock, text, age, audible, case)
            assert (context.ask_kind, context.closing, context.identifier_capture_active) == (
                ask, latched, capture,
            ), case
            recent = audible and (age is None or age <= 2000)
            eligible = recent and not latched and not (enforce and suspect)
            answer = word == "answer" and (probe or (heard and ask in ("yes_no", "hub")))
            contact = word == "contact" and probe
            pin_grid_row(
                counts, case, candidate, legacy,
                short=eligible and (word == "stop" or (not capture and (answer or contact))),
                ordinary=recent and word == "other" and not (enforce and suspect and age is None),
                difference="probe_contact" if eligible and not capture and contact else None,
            )
    assert counts["probe_contact"] == len(ASK_KINDS) * 2 * 3 * 3  # heard × recent × passing level states
    record_property("grid", dict(counts))


async def goodbye(kind):
    if kind == "workflow":
        brain, _, _ = await closing.closing_brain()
    else:
        brain, _, _ = closing.call()
        brain._pending_ask_shape = {"kind": "yes_no"}
        await closing.begin_with_audio(brain, kind)
        assert brain._close_intent.kind == kind
    assert not brain._closing and brain._pending_workflow_close
    return brain


async def commit_goodbye(brain, stopped):
    await brain.process_frame(stopped, closing.UP)
    await closing.played(brain)
    await asyncio.wait_for(brain._workflow_close_task, 2)
    assert brain._closing and not brain._pending_workflow_close and closing.endings(brain)


@pytest.mark.parametrize("kind", ["hangup", "no_response", "decision", "policy", "do_not_call", "workflow"])
async def test_goodbye_at_playback_and_commit(kind, clock, monkeypatch, defaults, record_property):
    monkeypatch.setattr("voice_runtime.brain._WORKFLOW_CLOSE_GRACE_S", 0)
    brain = await goodbye(kind)
    counts = Counter()
    try:
        await brain.process_frame(frames.BotStartedSpeakingFrame(), closing.UP)
        assert (brain._hearing_probe_pending is not None) == (kind == "hangup")
        for committed in (False, True):
            if committed:
                await commit_goodbye(brain, frames.BotStoppedSpeakingFrame())
            assert brain._bot_speaking is not committed
            for (text, _, word), age in product(FINALS, AGES):
                case = (kind, committed, word, age)
                ctx, candidate, legacy = await clock_final(brain, defaults, clock, text, age, not committed, case)
                assert ctx.closing is committed, case
                if not committed:
                    assert ctx.ask_kind == ("none" if kind in ("do_not_call", "workflow") else "yes_no"), case
                eligible = not committed and (age is None or age <= 2000)
                contact = kind == "hangup" and word == "contact"
                pin_grid_row(
                    counts, case, candidate, legacy,
                    short=eligible and (word == "stop" or contact or (kind == "hangup" and word == "answer")),
                    ordinary=eligible and word == "other",
                    difference="probe_contact" if eligible and contact else None,
                )
    finally:
        await closing.cleanup(brain)
    record_property("grid", dict(counts))


async def test_single_affirmative_during_hangup(clock, defaults, record_property):
    vocabulary = {w for w in lang.union("bare_yes") if len(w.split()) == 1}
    agreement_only = lang.union("agreement_words") - lang.union("presence_words")
    assert HUM_YES < vocabulary
    brain = await goodbye("hangup")
    counts = Counter()
    try:
        await brain.process_frame(frames.BotStartedSpeakingFrame(), closing.UP)
        for i, word in enumerate(sorted(vocabulary)):
            for questioning in (False, True):
                text = word + ("?" if questioning else "")
                case = ("bare_yes", i, questioning)
                assert brain._bare_yes_no_turn(text, None), case
                ctx, candidate, legacy = await clock_final(brain, defaults, clock, text, 100, True, case)
                # At the start of the goodbye the ask is unheard. Only a presence
                # reply qualifies, even though the entire vocabulary is affirmative.
                presence = word not in agreement_only
                assert ctx.ask_kind == "yes_no", case
                assert ctx.short_word_class == ("answer" if presence else None), case
                difference = None
                if word in HUM_YES:
                    difference = "hum_yes"
                elif questioning and presence:
                    difference = "questioning_yes"
                pin_grid_row(counts, case, candidate, legacy, short=presence, difference=difference)
    finally:
        await closing.cleanup(brain)
    record_property("grid", dict(counts))


async def check_uninterrupted_final(brain, schedule, frame, stopped):
    """Separate the arbiter hold from what the real brain does with that very final."""
    await brain.process_frame(frame, closing.DOWN)
    held = closing.events(brain, "stt_segment_held_during_bot_audio")
    if schedule == "close_committed":
        assert not held and closing.events(brain, "post_hangup_transcript_dropped")
        return
    if schedule == "hum_yes":
        assert not held and closing.events(brain, "stt_segment_rejected")
        return
    assert len(held) == 1
    await brain.process_frame(stopped, closing.UP)
    await brain._cancel_finalize()
    assert brain._pending_segments
    await brain._consume_pending_turn()
    if brain._generation is not None:
        await brain._generation
    if schedule == "probe_contact":
        assert closing.events(brain, "closing_reopened") == [{"close": "hangup", "by": "attention"}]
    else:
        assert brain._bare_yes_no_turn(frame.text, None)
        assert closing.events(brain, "closing_retained") == [{"close": "hangup", "by": "reaction"}]


@pytest.mark.parametrize("schedule, outcome", [
    ("ordinary", "agree_accept"),
    ("at_boundary", "agree_accept"),
    ("both_suspect", "agree_continue"),
    ("guard_off", "agree_accept"),
    ("observer_suspect", "legacy_accept_no_veto"),
    *((name, "v2_only_accept") for name in KNOWN_DIFFERENCES),
])
async def test_hangup_final_at_the_two_readers(schedule, outcome, clock, defaults, monkeypatch):
    """One push timestamp. Schedule the observer's independent read on either side of arbitration."""
    monkeypatch.setattr(turn_shadow, "time", clock)
    monkeypatch.setattr("voice_runtime.brain.time", clock)
    monkeypatch.setattr("voice_runtime.brain._WORKFLOW_CLOSE_GRACE_S", 0)
    brain = await goodbye("hangup")
    try:
        sink = turn_shadow.ShadowSink()
        observer = turn_shadow.ShadowTurnObserver(
            BrainTurnContext(brain).snapshot, turn_shadow.ShadowLedger(MODE), sink,
        )

        async def observe(frame, timestamp):
            bot = isinstance(frame, (frames.BotStartedSpeakingFrame, frames.BotStoppedSpeakingFrame))
            await observer.on_push_frame(FramePushed(None, None, frame, closing.UP if bot else closing.DOWN, timestamp))

        reads = []
        hint = brain._short_barge_in_context

        def read(text):
            result = hint(text)
            reads.append((brain._closing, result))
            return result

        monkeypatch.setattr(brain, "_short_barge_in_context", read)
        changing_gate = schedule in ("gate_changed", "guard_off", "observer_suspect")
        if changing_gate or schedule == "both_suspect":
            brain._caller_level = caller_level(defaults, enforce=schedule != "guard_off")
            brain._audio_gate = CallerAudioGate()
            segment(brain._audio_gate, suspect=True, live=False)
        strategy = strategy_for(
            brain, defaults, on_contact_check=lambda: brain._recorder.add_event("barge_in_contact_check_held"),
        )
        starts = []

        @strategy.event_handler("on_user_turn_started")
        async def started(_, params):
            assert params.enable_interruptions
            starts.append(clock.ns)

        timeline = [
            (1000, frames.BotStartedSpeakingFrame()),
            (1100, frames.VADUserStartedSpeakingFrame()),
            (1600, frames.VADUserStoppedSpeakingFrame()),
        ]
        if schedule == "second_stop":
            timeline.append((1610, frames.VADUserStoppedSpeakingFrame()))
        for ms, frame in timeline:
            clock.ns = ms * MS
            await observe(frame, clock.ns)
            await strategy.process_frame(frame)
            await brain.process_frame(frame, closing.UP if ms == 1000 else closing.DOWN)
        assert not starts and brain._bot_speaking and brain._hearing_probe_pending is not None
        words = {"probe_contact": "hello", "questioning_yes": "yes?", "hum_yes": min(HUM_YES)}
        frame = final(words.get(schedule, "yes"))
        stopped = frames.BotStoppedSpeakingFrame()
        age = {"at_boundary": 2000, "queued_final": 2000, "close_committed": 1900}.get(schedule, 100)
        pushed = clock.ns = (1600 + age) * MS
        # The gate can contain the next segment by the time the queued observer
        # calls snapshot. The opposite schedule is a legacy-only control.
        legacy_first = schedule in ("gate_changed", "guard_off")
        if legacy_first:
            result = await strategy.process_frame(frame)
        else:
            await observe(frame, pushed)
        if changing_gate:
            clock.ns += 500 * MS
            segment(brain._audio_gate, suspect=False, live=True)
        elif schedule == "close_committed":
            await commit_goodbye(brain, stopped)
        elif schedule == "queued_final":
            clock.ns += MS
        if legacy_first:
            await observe(frame, pushed)
        else:
            result = await strategy.process_frame(frame)
        assert (result == ProcessFrameResult.STOP) == bool(starts)
        assert not starts or starts == [pushed if legacy_first else clock.ns]
        if starts:
            await observe(frames.InterruptionFrame(), starts[0])
        clock.ns += MS
        await observe(stopped, clock.ns)
        assert sink.errors == sink.dropped == sink.open_comparisons == 0
        decision, = [r for r in sink.records if r["kind"] == "interrupt_decision"]
        observed, = [r for r in sink.records if r["kind"] == "final"]
        assert observed["word_count"] == 1 and decision["ask_kind"] == "yes_no"
        assert observed["short_word_class"] == (None if schedule in ("both_suspect", "observer_suspect") else "answer")
        assert decision["outcome"] == outcome, KNOWN_DIFFERENCES.get(schedule)
        assert (decision["legacy"] == "accept") == bool(starts)
        if outcome == "v2_only_accept":
            assert schedule in KNOWN_DIFFERENCES and decision["candidate_at_ns"] == pushed and not starts
        contact = schedule in ("questioning_yes", "probe_contact")
        assert bool(closing.events(brain, "barge_in_contact_check_held")) == contact
        if schedule == "close_committed":
            assert reads == [(False, "attention"), (True, None)]
        elif schedule in ("gate_changed", "observer_suspect"):
            assert reads == [(False, None), (False, "attention")]
        elif schedule == "both_suspect":
            assert reads == [(False, None)] * 2
        else:
            # Contact and missing recent VAD short-circuit before the legacy hint.
            assert reads == [(False, "attention")] * (1 if contact or not starts else 2)

        if outcome == "v2_only_accept":
            await check_uninterrupted_final(brain, schedule, frame, stopped)
    finally:
        await closing.cleanup(brain)


@pytest.mark.parametrize("include_hello", [False, True], ids=["contact_words", "additional_hello_words"])
async def test_contact_vocabulary_is_held_by_legacy(include_hello, defaults, monkeypatch, record_property):
    # Both contact_check_only and the brain's hello_only supply the contact class.
    # Independently try every ordered phrase, including repeats and mixed scripts.
    contact = lang.union("contact_words")
    extra = lang.union("hello_words") - contact
    assert contact
    vocabulary = sorted(contact | extra if include_hello else contact)
    brain = StubBrain("choice")
    context = BrainTurnContext(brain)
    strategy = strategy_for(brain, defaults)
    monkeypatch.setattr(barge_in, "time", SimpleNamespace(monotonic=lambda: 10.0))
    await strategy.process_frame(frames.BotStartedSpeakingFrame())
    checked = 0
    mismatches = Counter()
    first = None
    for length in (1, 2, 3):
        for words in product(vocabulary, repeat=length):
            if include_hello and extra.isdisjoint(words):
                continue  # Already covered in the contact_words row.
            text = " ".join(words)
            snapshot = context.snapshot(text)
            assert not snapshot.unknown
            if snapshot.short_word_class != "contact":
                continue
            await strategy.process_frame(frames.VADUserStartedSpeakingFrame())
            await strategy.process_frame(frames.VADUserStoppedSpeakingFrame())
            result = await strategy.process_frame(final(text))
            held = barge_in.attention_only(text)
            if not held or result != ProcessFrameResult.CONTINUE:
                mismatches[length, held, result.name] += 1
                if first is None:
                    first = (words, held, result.name)
            checked += 1
    record_property("contacts", checked)
    assert not mismatches, (first, mismatches)
    if not include_hello:
        assert checked > 0


@pytest.mark.parametrize("ask", sorted(ASK_KINDS))
def test_no_extra_pause_without_cadence(ask, defaults):
    for flags, delay, words in product(product((False, True), repeat=5), (None, 0, 600), (0, 1, 4)):
        features = turn_decisions.EndpointFeatures(*flags, delay, words)
        for base in (None, 0, defaults["user_speech_timeout"] * 1000, 2000):
            extra, _, _ = turn_decisions.extra_pause_ms(ask, features, base, None)
            assert extra == 0, (ask, features, base)


def test_known_cadence_with_a_continuation_cue(defaults):
    maximum = {"choice": 150, "number": 350, "date": 250, "time": 250, "free_text": 500,
               "hub": 0, "yes_no": 0, "none": 0}
    assert maximum.keys() == ASK_KINDS
    features = turn_decisions.EndpointFeatures(
        cue=True, complete=False, short=False, ends_with_digit=True, exact_option=False,
        identifier_delay_ms=None, word_count=2,
    )
    base = defaults["user_speech_timeout"] * 1000
    for ask, limit in maximum.items():
        for pause, cadence in ((base, base - 1), (base, base), (base, base + 1),
                               (base, base + 100), (base, base + 500), (2000, 3000)):
            extra, _, _ = turn_decisions.extra_pause_ms(ask, features, pause, cadence)
            assert extra == min(limit, pause / 4, max(0, cadence - pause)), (ask, pause, cadence)


def runtime_sources(token):
    root = Path(__file__).resolve().parents[2]
    for folder in ("voice_runtime", "shared", "backend"):
        for path in (root / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if token in source:
                yield path.relative_to(root), ast.parse(source, filename=str(path))


def test_no_veto_producer():
    for path, tree in runtime_sources("VetoResult"):
        names = {"VetoResult"}
        names.update(node.asname for node in ast.walk(tree)
                     if isinstance(node, ast.alias) and node.name == "VetoResult" and node.asname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                target = node.func
                constructs = (isinstance(target, ast.Name) and target.id in names
                              or isinstance(target, ast.Attribute) and target.attr == "VetoResult")
                assert not constructs, f"{path}:{node.lineno} read the Step 6a6 owner decision before adding a veto"


def test_enforce_is_unavailable():
    result = admission("enforce")
    assert result.policy_requested == "enforce"
    assert (result.policy, result.policy_fallback_reason) == ("legacy", "policy_not_available")


def test_no_runtime_import_of_enforce():
    for path, tree in runtime_sources("turn_enforce"):
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom):
                    modules.append(node.module or "")
                assert all("turn_enforce" not in module.split(".") for module in modules), (path, node.lineno)
