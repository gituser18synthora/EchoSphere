"""Transfers that should have happened and did not (PRODUCTION 2026-12-25/26),
on the real brain and the real flow engine. Each test names the cause it
closes. Nothing here calls a model or touches a database.

    * a yes read by the time of an older "hello" (voice_runtime.spoken_time);
    * a hello under the bot's line, the answer after it (answer_evidence);
    * a yes far quieter than the caller's voice (voice_runtime.quiet_answer);
    * the same yes, given again over the repeated question.
"""

import asyncio
import math
import time

import pytest
from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame

from tests.unit.test_brain_workflow_routing import transcript
from tests.unit.test_consent_and_final_close import (  # noqa: F401 - ``stack`` is a fixture
    DOWN, UP, at, events, flow, played, say, stack, transfer_asked,
)
from voice_runtime import spoken_time
from voice_runtime.caller_level import CallerLevelBaseline


# ── when the words were spoken ──────────────────────────────────────────────

NOW = 1000.0


def _spoken(**facts):
    given = {"now": NOW, "started": None, "stopped": None, "used": False, "words": 1, "gate_span": None}
    return spoken_time.spoken_at(**{**given, **facts})


def test_a_transcript_is_read_by_its_own_speech_episode():
    assert _spoken(started=NOW - 1.2) == (NOW - 1.2, "episode")                       # still speaking
    assert _spoken(started=NOW - 1.2, stopped=NOW - 0.4) == (NOW - 1.2, "episode")    # ended moments ago
    assert _spoken() == (NOW, "arrival")                                              # no episode at all
    assert _spoken(started=NOW - 40.0) == (NOW, "arrival")                            # nothing that old


def test_an_older_episode_is_not_the_transcripts_own():
    """The caller's hello ten seconds ago is not when this yes was said."""
    hello = {"started": NOW - 10.0, "stopped": NOW - 9.5}
    assert not spoken_time.own_episode(now=NOW, used=False, **hello)
    # the gate let the yes through 0.7 s ago, for half a second
    assert _spoken(**hello, gate_span=(NOW - 0.7, NOW - 0.2)) == (NOW - 0.7, "gate")
    # a gate that has been open through the bot's whole line: the words close it
    begun, evidence = _spoken(**hello, gate_span=(NOW - 12.0, None))
    assert evidence == "gate" and begun == pytest.approx(NOW - spoken_time.words_span(1))
    begun, _ = _spoken(**hello, gate_span=(NOW - 12.0, None), words=5)
    assert begun == pytest.approx(NOW - spoken_time.words_span(5))


def test_an_episode_is_read_once_after_it_closed():
    """A second transcript after the same closed episode is new speech."""
    closed = {"started": NOW - 1.6, "stopped": NOW - 1.0}
    assert _spoken(**closed, gate_span=(NOW - 0.5, NOW - 0.1)) == (NOW - 1.6, "episode")
    assert _spoken(**closed, used=True, gate_span=(NOW - 0.5, NOW - 0.1)) == (NOW - 0.5, "gate")


def test_a_transcript_delivered_late_is_still_old():
    """The provider delivers old speech seconds later and the gate has heard
    nothing new: the words stay where their audio was."""
    begun, evidence = _spoken(started=NOW - 9.0, stopped=NOW - 8.4, gate_span=(NOW - 9.1, NOW - 8.3))
    assert evidence == "gate" and begun == pytest.approx(NOW - 9.1)


def test_without_a_gate_nothing_can_place_the_words_and_the_old_reading_stands():
    assert _spoken(started=NOW - 10.0, stopped=NOW - 9.5) == (NOW - 10.0, "stale_episode")


class _Gate:
    """The caller-audio gate as the brain reads it."""

    def __init__(self):
        self.span = None
        self.snapshot = None

    def speech_span(self):
        return self.span

    def speech_snapshot(self):
        return self.snapshot


async def _under_the_line(brain, text):
    """Words whose transcript arrives while the bot's line is playing."""
    brain._seen_finals.clear()
    await brain.process_frame(transcript(text), DOWN)


REASON = "आपने पाइल्स के इलाज के लिए इन्क्वायरी की थी। तो क्या आप डॉक्टर से बात करना चाहेंगे?"


async def _at_the_question(brain):
    """The reason for the call with its question, as the dialer's sentence
    fills it in production, heard to its end."""
    await say(brain, "हाँ बोलिए")
    assert brain._reply_nodes == ["n_hub_context"]
    brain._last_bot_reply = brain._reply_text = REASON
    await played(brain)


def _hello_ten_seconds_ago(brain):
    now = time.monotonic()
    brain._last_vad_started_at, brain._last_vad_stopped_at = now - 10.0, now - 9.5
    brain._vad_history.append([now - 10.0, now - 9.5])


@pytest.mark.asyncio
async def test_a_yes_after_the_question_is_not_read_by_the_time_of_an_older_hello(stack):
    """17 production calls: the "हाँ" had no speech episode of its own, the
    newest one was the hello said under the line, and the yes was put back
    before the question."""
    brain = stack()
    gate = brain._audio_gate = _Gate()
    await _at_the_question(brain)
    _hello_ten_seconds_ago(brain)
    gate.span = (time.monotonic(), None)          # the gate opens for the yes once the line has ended
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert transfer_asked(brain)
    assert not events(brain, "answer_spoken_before_question")
    placed = events(brain, "segment_spoken_without_episode")[-1]
    assert placed["evidence"] == "gate" and placed["spoken_ms_ago"] < 1500 < placed["episode_ms_ago"]


@pytest.mark.asyncio
async def test_a_yes_the_gate_heard_under_the_line_is_still_before_the_question(stack):
    """The protection stays: words the gate heard while the line was still
    far from its question are no answer to it."""
    brain = stack()
    gate = brain._audio_gate = _Gate()
    await say(brain, "हाँ बोलिए")
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    _hello_ten_seconds_ago(brain)
    started = brain._reply_audio_started_at
    gate.span = (started + 0.05, started + 0.1)          # as the line began
    await _under_the_line(brain, "हाँ")
    position = vars(brain)["_spoken_positions"][-1][0]
    assert position < 1.0 and position != math.inf


# ── words before the question, then words after the line ────────────────────

async def _yes_before_the_question(brain):
    """"हाँ" as the reason line begins, on record as spoken before its question."""
    await say(brain, "हाँ बोलिए")
    brain._last_bot_reply = brain._reply_text = REASON
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await _under_the_line(brain, "हाँ।")
    brain._reply_tts_complete = True
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)


@pytest.mark.asyncio
async def test_a_yes_after_the_line_answers_it_whatever_was_said_before_the_question(stack):
    """The newest words of the turn decide where it was spoken: a "हाँ।"
    before the question does not put the "जी।" after the line before it too."""
    brain = stack()
    await _yes_before_the_question(brain)
    await say(brain, "जी।", option="interested", signal="affirm")
    assert not events(brain, "answer_spoken_before_question") and not events(brain, "unheard_reply_not_answered")
    assert transfer_asked(brain) and events(brain, "consent_gate")[-1]["reason"] == "plain_yes"


@pytest.mark.asyncio
async def test_words_before_the_question_alone_still_have_it_asked_again(stack):
    brain = stack()
    await _yes_before_the_question(brain)
    if brain._pending_segments:
        await brain._consume_pending_turn()
    if brain._generation is not None:
        await brain._generation
    assert events(brain, "answer_spoken_before_question") and not transfer_asked(brain)


@pytest.mark.asyncio
async def test_a_hello_after_the_line_keeps_the_question_unheard(stack):
    brain = stack()
    await _yes_before_the_question(brain)
    await say(brain, "हेलो?")
    assert not transfer_asked(brain)


# ── a hello under the line, the answer after it ─────────────────────────────

@pytest.mark.asyncio
async def test_a_hello_under_the_line_is_no_part_of_the_answer_given_after_it(stack):
    """cv ...643960cb8f4f: "हलो।" under the line, "हाँ।" 1.1 s after the
    question. Read as "हलो। हाँ।" the question was asked again."""
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await _under_the_line(brain, "हलो।")
    brain._reply_tts_complete = True
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)
    await say(brain, "हाँ।", option="interested", signal="affirm")
    assert events(brain, "hello_before_answer_set_aside")[-1]["answer"] == "हाँ।"
    # Not asked the whole question again, and not transferred on a bare yes
    # from a caller who talked under the question: the one short question.
    assert not events(brain, "unheard_reply_not_answered")
    assert events(brain, "consent_gate")[-1]["reason"] == "leaning_yes" and not transfer_asked(brain)
    assert brain._pending_hub_edges.node == "n_hub_confirm"
    await played(brain)
    await say(brain, "हाँ।", option="interested", signal="affirm")
    assert transfer_asked(brain) and events(brain, "consent_gate")[-1]["reason"] == "plain_yes"


@pytest.mark.asyncio
async def test_a_hello_under_the_line_is_set_aside_from_a_request_given_after_it(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await _under_the_line(brain, "हलो।")
    brain._reply_tts_complete = True
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)
    await say(brain, "डॉक्टर से बात करा दीजिए।", option="interested", signal="agent_request")
    assert events(brain, "hello_before_answer_set_aside")[-1]["kept"] is False
    assert transfer_asked(brain) and events(brain, "consent_gate")[-1]["reason"] == "own_request"


@pytest.mark.asyncio
async def test_a_hello_after_the_answer_keeps_the_turn_as_it_is(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await played(brain)
    brain._seen_finals.clear()
    await brain.process_frame(transcript("हाँ।"), DOWN)
    await say(brain, "हेलो?")
    assert not events(brain, "hello_before_answer_set_aside") and not transfer_asked(brain)


@pytest.mark.asyncio
async def test_an_answer_under_the_line_is_not_freed_by_a_hello_before_it(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await _under_the_line(brain, "हलो।")
    await _under_the_line(brain, "हाँ।")
    assert brain._pending_segments[-2:] == ["हलो।", "हाँ।"] or not brain._pending_segments
    from voice_runtime import answer_evidence
    assert answer_evidence.answer_after_hello(brain, ["हलो।", "हाँ।"]) == ["हलो।", "हाँ।"]


@pytest.mark.asyncio
async def test_the_same_yes_on_a_line_without_a_gate_is_read_as_before(stack):
    """Nothing can place the words there, so nothing is changed there: the
    question is asked again (and the test above is shown to test the fix)."""
    brain = stack()
    await _at_the_question(brain)
    _hello_ten_seconds_ago(brain)
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert not transfer_asked(brain)
    assert events(brain, "answer_spoken_before_question")[-1]["reason"] == "question_not_started"


# ── a yes far quieter than the caller's voice ───────────────────────────────

VOICE, QUIET = -20.0, -42.0


def _guarded(brain):
    """The background guard in force, the caller's level known."""
    gate = brain._audio_gate = _Gate()
    level = brain._caller_level = CallerLevelBaseline(margin_db=12.0, min_segments=3, enforce=True)
    for _ in range(3):
        level.observe_trusted(VOICE)
    assert level.established
    return gate


async def _say_at(brain, gate, text, level, **decision):
    gate.snapshot = {"snr_db": 30.0, "speech_dbfs": level, "during_bot_audio": False, "segment_ms": 500.0,
                     "live": False}
    await say(brain, text, **decision)


def _levels(brain):
    return [(row["action"], row["reason"]) for row in events(brain, "caller_level_segment")]


@pytest.mark.asyncio
async def test_a_quiet_yes_right_after_the_question_gets_the_short_question_not_the_whole_one(stack):
    """cv ...ea078930d7a2: "हाँ जी।" 18 dB under the caller's level, 1.9 s
    after the question. The whole question was asked again; the caller hung
    up. The flow has a shorter next step."""
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _say_at(brain, gate, "हाँ जी।", QUIET)
    assert _levels(brain)[-1] == ("accepted", "background_quiet_to_confirm")
    assert events(brain, "caller_level_segment")[-1]["trained"] is False       # nothing learned from it
    assert events(brain, "consent_evidence")[-1]["quiet"] is True
    assert events(brain, "consent_gate")[-1] == {
        "node": "n_hub_context", "clear": False, "reason": "quiet_voice", "to": "n_hub_confirm"}
    assert not transfer_asked(brain) and at(brain) == "n_hub_confirm"
    assert brain._last_bot_reply == flow.CONFIRM_HI
    assert not events(brain, "quiet_answer_reasked")


@pytest.mark.asyncio
@pytest.mark.parametrize("level", [QUIET, VOICE])
async def test_the_answer_to_that_short_question_decides(stack, level):
    """Quiet again, it is the caller answering a second time; at the
    caller's own level it is an answer like any other."""
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _say_at(brain, gate, "हाँ जी।", QUIET)
    await played(brain)
    await _say_at(brain, gate, "हाँ।", level)
    assert transfer_asked(brain)
    assert events(brain, "consent_gate")[-1]["reason"] == "plain_yes"
    if level == QUIET:
        assert _levels(brain)[-1] == ("accepted", "background_quiet_repeated_answer")


@pytest.mark.asyncio
async def test_a_quiet_no_to_the_short_question_transfers_nobody(stack):
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _say_at(brain, gate, "हाँ जी।", QUIET)
    await played(brain)
    await _say_at(brain, gate, "नहीं।", QUIET)
    assert not transfer_asked(brain) and _levels(brain)[-1][0] == "held"


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["a no", "talk", "late", "unheard", "second voice", "under the line"])
async def test_every_other_quiet_word_is_held_as_before(stack, why):
    """The guard is not weakened: only a timely plain yes to a question that
    was heard, with nothing else unexplained on the line, takes that step."""
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    if why != "unheard":
        await played(brain)
    text = {"a no": "नहीं।", "talk": "टीवी बंद कर दो ज़रा"}.get(why, "हाँ जी।")
    if why == "late":
        brain._bot_line._stopped_at -= 30.0
    if why == "second voice":
        brain._suspect_segments.append({"text": "खाना खा लो", "at": time.monotonic(), "during_bot_audio": False})
    if why == "under the line":
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await _say_at(brain, gate, text, QUIET - 10.0 if why == "under the line" else QUIET)
    assert _levels(brain)[-1][0] == "held"
    assert not events(brain, "quiet_answer_to_confirm") and not transfer_asked(brain)
    assert at(brain) == "n_hub_context"


@pytest.mark.asyncio
async def test_a_flow_without_the_consent_rule_keeps_the_repeat(stack):
    brain = stack(declared=False)
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _say_at(brain, gate, "हाँ जी।", QUIET)
    await asyncio.sleep(0.4)
    assert _levels(brain)[-1] == ("held", "background_quiet")
    assert events(brain, "quiet_answer_reasked") and not events(brain, "quiet_answer_to_confirm")


@pytest.mark.asyncio
async def test_the_repeated_question_is_the_hubs_own_and_an_answer_over_it_counts(stack):
    """cv ...c54d48c3ac9f: the yes given again over the repeated question was
    dropped as an acknowledgement of something earlier."""
    brain = stack(declared=False)
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _say_at(brain, gate, "हाँ जी।", QUIET)
    await asyncio.sleep(0.4)
    assert events(brain, "quiet_answer_reasked")
    assert brain._reply_nodes == ["n_hub_context"]
    from voice_runtime import overlap_speech
    assert overlap_speech._asked_before(brain)


# ── a word the voice detector never heard, on a line whose gate stays open ───

async def _a_late_word(brain, gate, *, gate_open):
    """A transcript long after the last turn closed, with no speech episode."""
    now = time.monotonic()
    brain._last_turn_closed_at = now - 9.0
    brain._turn_closes.append(now - 9.0)
    brain._vad_history.append([now - 20.0, now - 19.0])
    brain._bot_line._stopped_at = now - 5.0               # the question ended five seconds ago
    gate.span = (now - 17.0, None if gate_open else now - 15.0)
    gate.snapshot = {"snr_db": 30.0, "speech_dbfs": VOICE, "during_bot_audio": False, "segment_ms": 17000.0,
                     "live": gate_open}
    await say(brain, "जी।")


@pytest.mark.asyncio
async def test_a_yes_on_a_line_whose_gate_never_shut_is_not_old_speech(stack):
    """cv ...aaa360e83863: dropped as a transcript delivered late, although
    the gate had been passing the caller's line for 17 seconds."""
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _a_late_word(brain, gate, gate_open=True)
    assert not events(brain, "stt_final_late")
    assert events(brain, "quiet_answer_to_confirm")[-1]["why"] == "no_speech_episode"
    assert events(brain, "consent_gate")[-1]["reason"] == "quiet_voice"
    assert not transfer_asked(brain) and at(brain) == "n_hub_confirm"


@pytest.mark.asyncio
async def test_the_same_word_with_the_gate_shut_is_old_speech_as_before(stack):
    brain = stack()
    gate = _guarded(brain)
    await _say_at(brain, gate, "हाँ बोलिए", VOICE)
    await played(brain)
    await _a_late_word(brain, gate, gate_open=False)
    assert events(brain, "stt_final_late") and at(brain) == "n_hub_context" and not transfer_asked(brain)

