"""Voicemail, call screening, carrier and network-hold notices on the caller's
leg are never a caller turn. Notice wordings are the generic ones carriers and
handset assistants play; nothing here is a customer's speech."""

import asyncio
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import EndWorkerFrame, TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame

from tests.unit.test_brain_turn_taking import make_brain, settle, settle_turn, stub_turn_handler, transcript
from tests.unit.test_pickup_greeting_recovery import DOWN
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import automated_line
from voice_runtime.automated_line import (
    CALL_SCREENING, HOLD, REPEATED, UNREACHABLE, VOICEMAIL,
    AutomatedLinePolicy, AutomatedLineTracker, classify, fragment_of,
)

NOTICES = [
    (VOICEMAIL, "Your call has been forwarded to voicemail."),
    (VOICEMAIL, "Please record your message."),
    (VOICEMAIL, "When you have finished recording, you may hang up."),
    (VOICEMAIL, "Please leave your message after the beep."),
    (VOICEMAIL, "At the tone, please record your message."),
    (VOICEMAIL, "I cannot pick up the call right now. This is my Truecaller voicemail."),
    (VOICEMAIL, "बीप के बाद अपना संदेश रिकॉर्ड करें।"),
    (CALL_SCREENING, "Hi, if you record your name and reason for calling, I'll see if this person is available."),
    (CALL_SCREENING, "Your name and reason for calling. I'll see if this person is available."),
    (CALL_SCREENING, "Hi, if you record your name."),
    (CALL_SCREENING, "I'll let them know you called."),
    (UNREACHABLE, "The person you're trying to reach is not available."),
    (UNREACHABLE, "The person you're calling is busy now."),
    (UNREACHABLE, "The number you have dialed is currently switched off."),
    (UNREACHABLE, "I'm sorry, this person is not available."),
    (UNREACHABLE, "आपके द्वारा डायल किया गया नंबर अभी व्यस्त है।"),
    (UNREACHABLE, "कृपया कुछ समय पश्चात प्रयास करें।"),
    (HOLD, "The person you are speaking with has put your call on hold. Please stay on the line."),
    (HOLD, "आप जिस व्यक्ति से बात कर रहे हैं, उन्होंने आपके कॉल को होल्ड पर रखा है।"),
    (HOLD, "Your approximate hold time is less than 2 minutes."),
]
PEOPLE = [
    "please hold on", "stay on the line please", "ek minute hold kijiye", "एक मिनट रुको",
    "I am not available right now, call later", "main abhi available nahi hoon",
    "leave me a message on WhatsApp", "voicemail pe chala gaya tha", "हाँ बोलिए",
    "it said the number is not available", "my phone is switched off most of the time",
    "he said the person you are trying to reach is not available", "नंबर गलत है",
    "can you record my complaint", "मेरा कॉल होल्ड मत कीजिए", "not interested", "",
]


@pytest.mark.parametrize("kind,text", NOTICES)
def test_notices_are_recognised_by_kind(kind, text):
    assert classify(text) == kind


@pytest.mark.parametrize("text", PEOPLE)
def test_people_are_not_notices(text):
    assert classify(text) is None
    assert AutomatedLineTracker().observe(text) is None


def test_split_off_pieces_count_only_after_a_full_notice():
    tracker = AutomatedLineTracker()
    assert fragment_of("At the tone.") == VOICEMAIL
    assert tracker.observe("At the tone.") is None
    assert tracker.observe("Please stay on the line.") is None
    assert tracker.observe("Your call has been forwarded to voicemail.") == VOICEMAIL
    assert tracker.observe("At the tone.") == VOICEMAIL
    # A hold piece still needs a hold notice of its own.
    assert tracker.observe("Please stay on the line.") is None
    assert tracker.observe("The person you are speaking with has put your call on hold.") == HOLD
    assert tracker.observe("Please stay on the line.") == HOLD


def test_a_long_sentence_heard_three_times_word_for_word_is_a_recording():
    tracker = AutomatedLineTracker()
    line = "thank you for calling the front desk all our lines are busy"
    assert tracker.observe(line, now=0.0) is None
    assert tracker.observe(line, now=10.0) is None
    assert tracker.observe(line, now=20.0) == REPEATED
    assert tracker.hold_seconds(now=50.0) == 30.0
    short = AutomatedLineTracker()
    assert [short.observe("haan ji boliye") for _ in range(5)] == [None] * 5


def test_a_short_sentence_said_again_and_again_is_a_person():
    # Indic vowel signs are not word characters: counted letter by letter,
    # this five-word sentence would pass for a long one.
    tracker = AutomatedLineTracker()
    for _ in range(5):
        assert tracker.observe("गार्ड को सौंप दिया था।") is None
        assert tracker.observe("haan ji bol rahi hoon") is None


def test_a_person_speaking_ends_the_hold_run():
    tracker = AutomatedLineTracker()
    tracker.observe("The person you are speaking with has put your call on hold.", now=0.0)
    assert tracker.hold_seconds(now=40.0) == 40.0
    tracker.caller_spoke()
    assert tracker.hold_seconds(now=41.0) == 0.0


def test_policy_from_settings():
    policy = AutomatedLinePolicy.from_settings(SimpleNamespace(
        automated_line_detection_enabled=False, automated_hold_max_seconds="1",
    ))
    assert not policy.enabled and policy.hold_max_seconds == 10.0
    assert AutomatedLinePolicy.from_settings(SimpleNamespace()) == AutomatedLinePolicy()


# ── in the call ─────────────────────────────────────────────────────────────


@pytest.fixture
async def brain():
    instance = make_brain(language="en-IN", languages=("en-IN", "hi-IN"))
    yield instance
    await instance.cleanup()


def ends(brain):
    return [frame.reason for frame in brain._pushed if isinstance(frame, EndWorkerFrame)]


def said(brain):
    return [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]


async def hear(brain, text, language="en-IN"):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text, language=language), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    await settle_turn()


@pytest.mark.parametrize("kind,text,disposition", [
    (VOICEMAIL, "Your call has been forwarded to voicemail.", "voicemail"),
    (CALL_SCREENING, "Hi, if you record your name and reason for calling, I'll see if this person is available.", "call_screening"),
    (UNREACHABLE, "The person you're trying to reach is not available.", "unreachable"),
])
async def test_a_machine_ends_the_call_without_a_turn(brain, kind, text, disposition):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text)
    assert handled == [] and said(brain) == []
    assert ends(brain) == ["automated_line:" + kind]
    assert brain._recorder.disposition == disposition
    assert brain._recorder.call_state["automated_line"] == kind
    assert ("automated_line_detected", {"notice": kind, "source": "segment"}) in brain._recorder.events
    assert brain._closing and brain._pending_segments == []


async def test_a_notice_delivered_in_pieces_ends_the_call_as_one_turn(brain):
    """An assistant's report, split by the recognizer into sentences that
    are ordinary words on their own."""
    brain._take_decision = None
    for piece in ("Asha's phone is.", "Unreachable right now.", "I will pass on.", "What you said to her?"):
        await brain.process_frame(transcript(piece, language="en-IN"), DOWN)
    await settle_turn()
    await asyncio.sleep(0.3)
    if brain._generation is not None:
        await brain._generation
    assert ends(brain) and ends(brain)[0].startswith("automated_line:")
    assert said(brain) == [] and not brain._transfer_requested
    assert [turn.route for turn in brain._recorder.turns] == ["automated_line"]


async def test_a_hold_notice_is_waited_through_in_silence(brain):
    handled, _ = stub_turn_handler(brain)
    notice = "The person you are speaking with has put your call on hold. Please stay on the line."
    await hear(brain, notice)
    await hear(brain, "Please stay on the line.")
    assert handled == [] and said(brain) == [] and ends(brain) == []
    assert brain._recorder.event_kinds().count("network_hold_announcement") == 2
    assert automated_line.hold_in_progress(brain)
    # No "can you hear me?" into the hold: the silence ladder stands down.
    await brain._on_silence_timeout()
    assert said(brain) == [] and brain._silence_prompts == 0


async def test_the_person_coming_back_resumes_the_call(brain):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    task = brain._automated_hold_task
    assert task is not None
    await hear(brain, "haan boliye, main aa gaya", language="hi-IN")
    await settle()
    assert handled == ["haan boliye, main aa gaya"]
    assert not automated_line.hold_in_progress(brain)
    assert brain._automated_hold_task is None and (task.cancelled() or task.done())
    assert ends(brain) == []


async def test_a_hold_that_outlasts_its_limit_ends_the_call(brain):
    brain._automated_line_policy = AutomatedLinePolicy(hold_max_seconds=0.15)
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    await asyncio.sleep(0.4)
    assert ends(brain) == ["automated_line:hold"]
    assert brain._recorder.disposition == "on_hold"
    assert "automated_hold_timeout" in brain._recorder.event_kinds()
    assert handled == [] and said(brain) == []


@pytest.mark.parametrize("text", ["ek minute hold kijiye", "please hold on", "stay on the line please"])
async def test_a_person_asking_to_wait_is_still_a_caller_turn(brain, text):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text, language="hi-IN")
    assert handled == [text] and ends(brain) == []
    assert not automated_line.hold_in_progress(brain)


async def test_no_hold_task_survives_the_call():
    brain = make_brain(language="en-IN", languages=("en-IN",))
    stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    task = brain._automated_hold_task
    assert task is not None and not task.done()
    await brain.cleanup()
    await settle()
    assert task.cancelled() and brain._automated_hold_task is None


async def test_detection_can_be_switched_off():
    brain = make_brain(language="en-IN", languages=("en-IN",))
    brain._automated_line = None
    try:
        handled, _ = stub_turn_handler(brain)
        await hear(brain, "The person you're trying to reach is not available.")
        for _ in range(100):
            if handled:
                break
            await asyncio.sleep(0.02)
        assert handled == ["The person you're trying to reach is not available."]
        assert ends(brain) == []
    finally:
        await cleanup(brain)
