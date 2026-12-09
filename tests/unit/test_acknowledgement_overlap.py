"""Synthetic frame replays with an explicit timeline for playback, VAD and STT."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TranscriptionFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)

from shared.orchestration.deterministic_answers import acknowledgement_only
from tests.unit.test_brain_turn_taking import settle_turn, stub_turn_handler
from tests.unit.test_held_segment_guard import DOWN, kinds, make_brain, say
from voice_runtime import brain as brain_module, overlap_speech
from voice_runtime.overlap_speech import ask_span, opens_with_its_ask
from voice_runtime.recording import TurnRecord


@pytest.mark.parametrize("text", [
    "yes", "no", "okay", "achha", "hmm", "theek hai", "हाँ जी", "अच्छा अच्छा",
    "हाँ।अच्छा।ठीक है।", "Yes. No! Okay. Hmm.", "ஆமாம்", "சரி சரி", "അതെ", "ശരി ശരി",
])
def test_acknowledgements(text):
    assert acknowledgement_only(text)


@pytest.mark.parametrize("text", [
    "", "hello?", "please wait", "rukiye", "no?", "hmm?", "yes？", "yes. Can you wait?",
    "okay, please send it", "yes tomorrow", "yes.no.yes.no.yes.", "yes yes yes yes yes yes yes",
])
def test_other_speech(text):
    assert not acknowledgement_only(text)


@pytest.mark.parametrize(("text", "duration", "closing_request", "span", "first"), [
    ("One? Two? End.", 12, False, (6, 8), False),
    ("Ask? End.", 8, False, (6, 8), True),
    ("OK?", .25, False, (1, 1), True),
    ("Continue.", 10, False, None, False),
    ("Continue.", 10, True, (2.5, 10), True),
    ("One. Two.", 2, True, (1.5, 1), False),
    ("Can you come at 10.30 tomorrow?", 4, False, (2, 4), True),
    ("Does the parcel weigh 5.5 kg?", 4, False, (2, 4), True),
    ("Can I send it to a.b@example.org?", 4, False, (2, 4), True),
    ("जी।हाँ?", 7, False, (2, 4), False),
    ("Ask?", 0, True, None, True),
    ("", 10, True, None, False),
])
def test_window_and_first_sentence(text, duration, closing_request, span, first):
    actual = ask_span(text, duration, request=closing_request)
    if span is None:
        assert actual is None
    else:
        assert actual == pytest.approx(span)
    assert opens_with_its_ask(text, request=closing_request) is first


# Equal sentence lengths: on a 12-second line the question starts at 6
# and its answer window at 10. Frame times do not depend on machine load.
INTRO = "The file is ready."
ASK = "Is the file ready?"
LINE = f"{INTRO} {ASK}"
DROP = "stale_held_short_dropped"
RECOVER = "stale_held_short_recovered"


class Call:
    def __init__(self, guard, monkeypatch):
        self.now = 0.0
        mono, wall = time.monotonic(), time.time()
        self.clock = SimpleNamespace(monotonic=lambda: mono + self.now,
                                     time=lambda: wall + self.now, perf_counter=time.perf_counter)
        monkeypatch.setattr(brain_module, "time", self.clock)
        monkeypatch.setattr(overlap_speech, "time", self.clock)
        self.brain, self.gate, _ = make_brain(guard=guard)
        self.brain._unheard_reply_guard = guard
        self.brain._active_workflow = "document"
        self.brain._pending_workflow_question = ASK
        self.brain._pending_ask_shape = {"kind": "yes_no"}
        self.brain._reply_nodes = ["file"]
        self.handled, self.dispatched = stub_turn_handler(self.brain)

    async def start(self, *texts):
        for text in texts:
            self.brain._recorder.add_turn(TurnRecord(role="bot", text=text, timestamp=self.clock.time()))
        self.brain._reply_text = " ".join(texts)
        await self.brain.process_frame(BotStartedSpeakingFrame(), DOWN)

    async def onset(self, at):
        self.now = at
        await self.brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
        await self.brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)

    async def word(self, at, text="yes"):
        await self.onset(at)
        await say(self.brain, self.gate, text, during_bot=self.brain._bot_speaking)

    async def stop(self, at=12):
        self.now = at
        await self.brain.process_frame(BotStoppedSpeakingFrame(), DOWN)

    def events(self, kind):
        return [data for name, data in self.brain._recorder.events if name == kind]


@pytest.fixture(params=[False, True], ids=["guards-off", "guards-on"])
def call(request, monkeypatch):
    return Call(request.param, monkeypatch)


@pytest.mark.parametrize("at", [1, 6.5], ids=["intro", "question-head"])
async def test_listener_does_not_answer(call, at):
    await call.start(LINE)
    await call.word(at)
    await call.stop()
    await settle_turn()
    assert not call.handled and call.brain._unheard_reply is None
    assert call.events(DROP) == [dict(words=1, reason="acknowledgement_before_ask", text="yes",
                                      age_ms=(12 - at) * 1000, max_age_ms=2000,
                                      ask_ms=6000, pending_kind="yes_no")]
    assert not call.brain._pending_segments and call.brain._last_buffered_final is None
    assert not call.brain._pending_level_samples and not call.brain._pending_turn_audio
    assert call.brain._pending_language is None and call.brain._silence_task is not None


@pytest.mark.parametrize("word", ["no", "हाँ जी। हाँ जी।"])
async def test_answer_in_the_window_is_dispatched_once(call, word):
    await call.start(LINE)
    await call.word(10.5, word)
    await call.stop()
    await settle_turn()
    assert call.handled == [word] and call.brain._unheard_reply is None


async def test_early_word_waits_then_dispatches_with_reask(call):
    await call.start(LINE)
    await call.word(8)
    await call.stop()
    await settle_turn()
    record = call.brain._unheard_reply
    assert record["reason"] == "held_answer_before_question_end" and record["text"] == ASK
    assert call.events(RECOVER)[-1]["action"] == "repeat_pending_question"
    assert call.brain._bot_line.grace == 1.5 and not call.handled
    await asyncio.wait_for(call.dispatched.wait(), 2.5)
    assert call.handled == ["yes"] and call.brain._unheard_reply is record


@pytest.mark.parametrize(("answer", "began", "cleared"), [
    ("yes", 12.3, True), ("the second copy please", 12.3, True),
    ("no", 10.25, True), ("no", 9.75, False),
])
async def test_new_words_resolve_the_early_word_by_speech_time(call, answer, began, cleared):
    await call.start(LINE)
    await call.word(8)
    if began < 12:  # VAD precedes the bot stop, the corresponding final arrives after.
        await call.onset(began)
    await call.stop()
    assert call.brain._unheard_reply is not None
    if began > 12:
        await call.onset(began)
    # The second final has its own provider segment identity, even for two
    # identical words. say() uses the same timestamp for every test final.
    call.gate.snapshot["during_bot_audio"] = began < 12
    await call.brain.process_frame(TranscriptionFrame(text=answer, user_id="u", timestamp="t2"), DOWN)
    assert (call.brain._unheard_reply is None) is cleared
    actions = [e["action"] for e in call.events(RECOVER)]
    assert ("answered_after_question" in actions) is cleared
    await asyncio.wait_for(call.dispatched.wait(), 2.5)
    assert call.handled == [f"yes {answer}"]


async def test_no_ask(call):
    call.brain._active_workflow = None
    await call.start(INTRO)
    await call.word(11)
    await call.stop()
    assert call.events(DROP)[-1]["reason"] == "acknowledgement_without_ask"
    assert not call.handled and call.brain._unheard_reply is None


@pytest.mark.parametrize("intro", [False, True])
async def test_previously_heard_question(call, intro):
    call.brain._heard_nodes.append("file")
    await call.start(LINE if intro else ASK)
    assert call.brain._short_barge_in_context("yes") == (None if intro else "answer")
    call.brain._reply_tts_complete = True  # heard marker at stop must retain the earlier evidence
    await call.word(.25)
    await call.stop()
    assert call.brain._reply_reasked
    await settle_turn()
    assert call.handled == ([] if intro else ["yes"])
    assert call.brain._unheard_reply is None


@pytest.mark.parametrize(("at", "answered"), [(1, False), (9.6, True)])
async def test_workflow_closing_request(call, at, answered):
    await call.start("The copy has been prepared and will be sent tomorrow. Please confirm.")
    await call.word(at)
    await call.stop()
    await settle_turn()
    assert call.handled == (["yes"] if answered else [])
    assert call.brain._unheard_reply is None


@pytest.mark.parametrize(("at", "reason"), [(1, "acknowledgement_before_ask"), (8, "acknowledgement_early_in_ask")])
async def test_answer_then_waiting_question(call, at, reason):
    call.brain._reply_nodes = []  # side answer and resumed question, no new workflow step
    await call.start(INTRO, ASK)
    await call.word(at)
    await call.stop()
    assert call.events(DROP)[-1]["reason"] == reason
    assert not call.brain._pending_segments and call.brain._unheard_reply is None


@pytest.mark.parametrize(("at", "early"), [(11, False), (8, True)])
async def test_continuing_audio_retires_kept_word_and_any_repeat(call, at, early):
    await call.start(INTRO, ASK)
    await call.word(at)
    await call.stop()
    assert (call.brain._unheard_reply is not None) is early
    assert call.brain._bot_line.grace == (1.5 if early else .8)
    assert call.brain._finalize_pending()
    call.now += .2
    await call.start()
    assert not call.brain._finalize_pending() and not call.brain._pending_segments
    assert not call.handled and call.brain._unheard_reply is None
    event = call.events(DROP)[-1]
    assert event["next_part"] and event["reason"] == "acknowledgement_before_ask"
    assert event["age_ms"] == (12 - at) * 1000


async def test_answer_at_end_of_multitext_line_waits_for_possible_next_part(call):
    await call.start(INTRO, ASK)
    await call.word(11)
    await call.stop()
    await settle_turn()
    assert not call.handled and call.brain._bot_line.grace == .8
    await asyncio.wait_for(call.dispatched.wait(), 1.8)
    assert call.handled == ["yes"]


async def test_a_playback_hold_is_excluded_from_the_age_and_the_line(call):
    await call.start(LINE)
    await call.word(8.5)
    call.now = 9
    call.brain._note_reply_playback_pause(True)
    call.now = 11
    call.brain._note_reply_playback_pause(False)
    await call.stop()
    await settle_turn()
    assert call.brain._bot_line.played(call.brain._bot_line._started_at) == 10
    assert call.handled == ["yes"] and call.brain._unheard_reply is None


@pytest.mark.parametrize(("turn_change", "quiet", "new"), [(True, .1, True), (False, 1.6, True), (False, .1, False)])
async def test_lines_are_scoped_to_turn_and_quiet_gap(call, turn_change, quiet, new):
    await call.start(INTRO)
    await call.stop(2)
    call.brain._turn_counter += int(turn_change)
    call.now += quiet
    await call.start(ASK)
    assert call.brain._bot_line.texts(call.brain._recorder) == ([ASK] if new else [INTRO, ASK])


async def test_no_recorded_line_delegates_to_tenant_guard(call):
    call.brain._active_workflow = None
    await call.start()
    await call.word(.5)
    await call.stop()
    await settle_turn()
    assert bool(call.handled) is not call.brain._held_segment_guard
    assert (DROP in kinds(call.brain)) is call.brain._held_segment_guard
    assert not call.events(RECOVER)


async def test_early_word_without_workflow_keeps_ordinary_model_turn(call):
    call.brain._active_workflow = None
    await call.start(LINE)
    await call.word(8)
    await call.stop()
    await settle_turn()
    assert call.handled == ["yes"] and call.brain._unheard_reply is None


async def test_fragment_cleanup_cannot_turn_a_digit_into_a_listener_ack(call):
    await call.start(LINE)
    await call.word(2, "yes 7")
    await call.stop()
    await settle_turn()
    assert not call.events(DROP)
    if call.brain._held_segment_guard:
        # The older age guard owns the recovery here. It has no ask-span measurement.
        recovery, = call.events(RECOVER)
        assert recovery["action"] == "repeat_pending_question" and "ask_ms" not in recovery
    else:
        assert not call.events(RECOVER)
        assert call.handled == ["yes 7"]


async def test_continuing_line_preserves_a_substantive_late_final(call):
    await call.start(INTRO, ASK)
    await call.word(10.5)
    await call.onset(11.5)
    await call.stop()
    # Distinct content from the tail arrives during the pause. When the next
    # part starts, the buffered turn is no longer just the acknowledgement.
    await say(call.brain, call.gate, "tomorrow")
    call.now += .1
    await call.start()
    assert not call.events(DROP)
    await call.stop(15)
    await asyncio.wait_for(call.dispatched.wait(), 2)
    assert call.handled == ["yes tomorrow"]


@pytest.mark.parametrize("first_at", [11.2, 8], ids=["answer-window", "early-reask"])
@pytest.mark.parametrize("gap_word", ["haan", "tomorrow"], ids=["acknowledgement", "content"])
async def test_words_spoken_in_gap_before_next_part(call, first_at, gap_word):
    await call.start(INTRO, ASK)
    await call.word(first_at)
    await call.stop(12)
    assert call.brain._finalize_pending()
    await call.word(12.1, gap_word)
    assert call.brain._pending_segments == ["yes", gap_word]
    if first_at == 8:
        assert call.events(RECOVER)[-1]["action"] == "answered_after_question"

    call.now = 12.2
    await call.start()
    if gap_word == "haan":
        event, = call.events(DROP)
        assert event["next_part"] and event["words"] == 2
        assert event["reason"] == "acknowledgement_before_ask"
        assert not call.brain._finalize_pending() and not call.brain._pending_segments
        await call.stop(15)
        await settle_turn()
        assert not call.handled
    else:
        await call.stop(15)
        await asyncio.wait_for(call.dispatched.wait(), 2)
        assert call.handled == ["yes tomorrow"] and not call.events(DROP)
