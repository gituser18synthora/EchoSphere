"""An affirmation can answer the opening gate only after its question was audible."""

import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
)

from shared.orchestration.intent_classifier import IntentClassification
from shared.orchestration.router import RouteDecision, RouteKind, TurnRouter
from tests.unit.test_brain_turn_taking import transcript
from tests.unit.test_greeting_question_heard_timing import LATE_CUT_S, greet_with_completed_audio
from tests.unit.test_pickup_greeting_recovery import DOWN, GREETING, QUESTION, brain, cut, greet, hello_turn, spoken
from voice_runtime import turn_recovery
from voice_runtime.frames import GreetingPlayedFrame


INTENTS = [{"name": "confirm", "route": "workflow:survey", "samples": ["yes", "haan"]}]


@pytest.fixture
def gated(brain):
    brain._config.intents = INTENTS
    brain._router = TurnRouter(intents=INTENTS, has_knowledge_bases=False)
    brain._workflows = object()
    brain._handle_workflow = AsyncMock()
    brain._generate_reply = AsyncMock()
    return brain


def last_event(brain, name):
    return next(data for kind, data in reversed(brain._recorder.events) if kind == name)


def assert_held(brain):
    brain._handle_workflow.assert_not_awaited()
    assert not brain._identity.confirmed
    assert last_event(brain, "route_decision")["reason"] == "entry_resume"
    assert last_event(brain, "turn_understanding")["stages"][-1] == {
        "stage": "entry_fallback", "source": "router", "outcome": "decided", "reason": "entry_resume",
    }


@pytest.mark.parametrize("answer", ["yes", "हाँ", "haan ji boliye"])
async def test_yes_over_intro_asks_question_once(gated, answer):
    await greet(gated)
    await cut(gated, played=0.8)
    await hello_turn(gated, answer)
    assert_held(gated)
    assert spoken(gated) == [GREETING, QUESTION]
    await gated._handle_turn("yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None
    assert spoken(gated) == [GREETING, QUESTION]


async def test_answer_after_question_enters_workflow(gated):
    await greet_with_completed_audio(gated)
    await cut(gated, played=LATE_CUT_S)
    await hello_turn(gated, "yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None
    assert spoken(gated) == [GREETING]


async def test_held_word_uses_its_speech_start_even_at_a_late_cut(gated):
    await greet_with_completed_audio(gated)
    await cut(gated, played=LATE_CUT_S)
    token = gated._turn_audio_start.set(time.time() - 3)
    try:
        await gated._handle_turn("yes")
    finally:
        gated._turn_audio_start.reset(token)
    assert_held(gated)
    assert spoken(gated) == [GREETING, QUESTION]
    await gated._handle_turn("yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None


async def test_transfer_keeps_its_route(gated):
    gated._handle_handoff = AsyncMock()
    await greet(gated)
    await cut(gated)
    await hello_turn(gated, "transfer me to an agent")
    gated._handle_handoff.assert_awaited_once()
    assert last_event(gated, "route_decision")["route"] == "handoff"
    assert spoken(gated) == [GREETING]


@pytest.mark.parametrize("asks_opening", [True, False])
async def test_later_yes_depends_on_what_the_intervening_reply_asked(gated, asks_opening):
    reply = "This is the survey desk. " + (QUESTION if asks_opening else "Which survey do you mean?")

    async def answer(*args, **kwargs):
        await gated._say(reply)

    gated._generate_reply.side_effect = answer
    await greet(gated)
    await cut(gated)
    await hello_turn(gated, "Who is calling today?")
    assert spoken(gated) == [GREETING, reply]
    await gated._handle_turn("yes")
    if not asks_opening:
        assert_held(gated)
        assert spoken(gated) == [GREETING, reply, QUESTION]
        await gated._handle_turn("yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None


async def test_classifier_affirm_without_intent_cannot_start_workflow(gated):
    text = "I understand the introduction"
    assert gated._router.decide(text).kind == RouteKind.CHAT
    gated._classify_turn = AsyncMock(return_value=IntentClassification(
        intent=None, signal="affirm", confidence=0.95, source="llm",
    ))
    await greet(gated)
    await cut(gated)
    await hello_turn(gated, text)
    gated._classify_turn.assert_awaited_once_with(text)
    assert_held(gated)
    assert spoken(gated) == [GREETING, QUESTION]


async def test_reask_spoken_in_different_words_ends_hold(gated, monkeypatch):
    wording = "Please confirm the name on this call?"
    monkeypatch.setattr(gated, "_pending_opening_question", lambda: wording)
    await greet(gated)
    await cut(gated)
    await hello_turn(gated, "yes")
    assert_held(gated)
    assert spoken(gated) == [GREETING, wording]
    await gated._handle_turn("yes")
    gated._handle_workflow.assert_awaited_once()
    assert spoken(gated) == [GREETING, wording]


@pytest.mark.parametrize("question", [
    "Shall we begin the survey?", "Namaste, kya meri baat Vaibhav ji se ho rahi hai?",
], ids=["survey-question", "identity-question-with-salutation"])
async def test_question_only_greeting_accepts_yes_after_played_reask(gated, question):
    gated._config.greeting = question
    await greet(gated)
    await cut(gated, played=0.2)
    await hello_turn(gated, "yes")
    # A greeting cut within its first half second was not heard at all: the
    # "yes" answers nothing and the whole greeting is said again (since
    # 2026-12-23; before, the entry step re-asked its question, which for a
    # question-only greeting is the same sentence).
    gated._handle_workflow.assert_not_awaited()
    assert not gated._identity.confirmed
    assert last_event(gated, "opening_greeting_recovered")
    assert spoken(gated) == [question, question]
    await gated.process_frame(BotStartedSpeakingFrame(), DOWN)
    await gated.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await gated.process_frame(GreetingPlayedFrame(marker=gated._opening_greeting["marker"]), DOWN)
    await gated.process_frame(UserStartedSpeakingFrame(), DOWN)
    await hello_turn(gated, "yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None
    assert spoken(gated) == [question, question]


@pytest.mark.parametrize("replay_played", [True, False], ids=["played", "cut"])
async def test_yes_after_pickup_hello_depends_on_greeting_replay(gated, replay_played):
    first = await greet(gated)
    await cut(gated, played=0.8)
    await hello_turn(gated, "hello")
    assert spoken(gated) == [GREETING, GREETING]
    replay = gated._opening_greeting
    assert replay["recovered"] and replay["marker"] != first
    if replay_played:
        await gated.process_frame(BotStartedSpeakingFrame(), DOWN)
        await gated.process_frame(BotStoppedSpeakingFrame(), DOWN)
        await gated.process_frame(GreetingPlayedFrame(marker=replay["marker"]), DOWN)
        assert replay["heard"]
        await gated.process_frame(UserStartedSpeakingFrame(), DOWN)
    else:
        await cut(gated, played=0.5)
        assert replay["interrupted"] and not replay["heard"]
    await hello_turn(gated, "yes")
    if replay_played:
        gated._handle_workflow.assert_awaited_once()
        assert gated._identity.opening_unheard is None
        assert spoken(gated) == [GREETING, GREETING]
    else:
        assert_held(gated)
        reask, = spoken(gated)[2:]
        assert gated._identity.is_identity_ask(reask)


@pytest.mark.parametrize("intervening_reply", [False, True], ids=["first-turn", "after-another-reply"])
async def test_unplayed_reask_stays_pending_through_real_rewind(gated, monkeypatch, intervening_reply):
    await greet(gated)
    await cut(gated, played=0.8)
    previous_reply = GREETING
    if intervening_reply:
        previous_reply = "This is the survey desk. Which survey do you mean?"

        async def answer(*args, **kwargs):
            await gated._say(previous_reply)

        gated._generate_reply.side_effect = answer
        await hello_turn(gated, "Who is calling today?")
        assert spoken(gated)[-1] == previous_reply
        await gated.process_frame(BotStartedSpeakingFrame(), DOWN)
        await gated.process_frame(BotStoppedSpeakingFrame(), DOWN)
        await gated.process_frame(UserStartedSpeakingFrame(), DOWN)

    queued = asyncio.Event()
    original_say = gated._say

    async def pause_after_queueing(*args, **kwargs):
        await original_say(*args, **kwargs)
        queued.set()
        await asyncio.Event().wait()  # The caller's speech cancels this generation before playback.

    with monkeypatch.context() as patch:
        patch.setattr(gated, "_say", pause_after_queueing)
        await gated.process_frame(transcript("haan"), DOWN)
        await gated.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await asyncio.wait_for(queued.wait(), timeout=3)
        assert_held(gated)
        assert spoken(gated)[-1] == QUESTION
        await gated.process_frame(UserStartedSpeakingFrame(), DOWN)

    assert last_event(gated, "turn_merged_late_final")["text"] == "haan"
    assert gated._last_bot_reply == previous_reply
    queued_before_merge = len(spoken(gated))
    await hello_turn(gated, "ji")
    assert_held(gated)
    assert [t.text for t in gated._recorder.turns if t.role == "user"][-1] == "haan ji"
    reask, = spoken(gated)[queued_before_merge:]
    assert gated._identity.is_identity_ask(reask)
    await gated.process_frame(BotStartedSpeakingFrame(), DOWN)
    await gated.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await gated.process_frame(UserStartedSpeakingFrame(), DOWN)
    await hello_turn(gated, "yes")
    gated._handle_workflow.assert_awaited_once()
    assert gated._identity.opening_unheard is None


@pytest.mark.parametrize(("start", "unheard"), [(None, False), (101, False), (99.8, False), (97, True)])
async def test_opening_retirement_uses_heard_seconds_at_speech_start(gated, start, unheard):
    await greet_with_completed_audio(gated)
    await cut(gated, played=LATE_CUT_S)
    gated._opening_cut_at = 100
    turn_recovery.retire_opening_greeting(gated, start)
    assert gated._opening_greeting is None
    assert gated._identity.opening_unheard == (GREETING if unheard else None)
    assert not gated._identity.opening_reasked


@pytest.mark.parametrize(("changes", "expected"), [
    ({"interrupted": True, "played": 0.8}, GREETING),
    ({"failed": True}, GREETING),
    ({"heard": True, "interrupted": True}, None),
    ({}, None),
    ({"interrupted": True, "text": "Welcome to the survey."}, None),
])
async def test_opening_retirement_uses_rendered_question_and_delivery(gated, changes, expected):
    await greet(gated)
    gated._opening_greeting.update(changes)
    turn_recovery.retire_opening_greeting(gated, None)
    assert gated._opening_greeting is None
    assert gated._identity.opening_unheard == expected


@pytest.mark.parametrize("outside_gate", ["collections", "no_affirm_entry"])
async def test_opening_hold_scope(gated, outside_gate):
    await greet(gated)
    await cut(gated)
    if outside_gate == "collections":
        gated._policy = object()
    else:
        gated._router = TurnRouter()
    turn_recovery.retire_opening_greeting(gated, None)
    assert gated._identity.opening_unheard is None


@pytest.mark.parametrize(("reason", "signal", "intent"), [
    ("affirm_entry_workflow", "affirm", None),
    ("llm_affirm_entry_workflow", "affirm", None),
    ("intent_workflow", None, "confirm"),
    ("llm_intent_workflow", None, "confirm"),
])
def test_entry_fallback_holds_only_the_opening_confirmation(reason, signal, intent):
    router = TurnRouter(intents=INTENTS)
    decision = RouteDecision(kind=RouteKind.WORKFLOW, action="survey", reason=reason,
                             signal=signal, intent=intent, confidence=0.91)
    assert router.apply_entry_fallback(decision, question_unheard=True) == RouteDecision(
        kind=RouteKind.CHAT, reason="entry_resume", signal="affirm", confidence=0.91,
    )


@pytest.mark.parametrize(("changes", "options", "has_gate"), [
    ({}, {"question_unheard": False}, True),
    ({}, {"allow_affirm_entry": False}, True),
    ({}, {"active_workflow": "survey"}, True),
    ({"action": "another"}, {}, True),
    ({"intent": "enquiry", "signal": "question"}, {}, True),
    ({"kind": RouteKind.CHAT}, {}, True),
    ({}, {}, False),
])
def test_entry_fallback_preserves_other_decisions(changes, options, has_gate):
    router = TurnRouter(intents=INTENTS if has_gate else [])
    decision = RouteDecision(**({"kind": RouteKind.WORKFLOW, "action": "survey", "signal": "affirm"} | changes))
    assert router.apply_entry_fallback(decision, **({"question_unheard": True} | options)) is decision
