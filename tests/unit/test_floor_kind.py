"""A floor announcement changes only the invitation, using the current turn's decision."""
from collections import UserDict
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from shared.orchestration.caller_request import call_control_phrase, floor_requested
from shared.orchestration.decision_schema import ConversationDecision, parse_decision
from shared.orchestration.phrases import canned
from tests.unit.test_brain_workflow_routing import _LLMStub, make_brain
from tests.unit.test_caller_request_runtime import request as proposal
from tests.unit.test_closing_lifecycle import begin_with_audio, call, events, interrupt, spoken
from tests.unit.test_goodbye_attention import completed
from tests.unit.test_recorded_do_not_call import assert_invited, assert_recorded, finish_dnc, recorded  # noqa: F401
from tests.unit.test_workflow_closing import cleanup, endings, short_close_grace  # noqa: F401


ANNOUNCEMENT = "One more thing about the violet marionette."
QUESTION = "I have a question, which ribbon fits the violet marionette?"
CONTACT = "Hello, హలో?"
ANNOUNCED_QUESTION = "I have a question about the marionette studio's opt-out."
OPT_OUT_QUESTION = "Did you register the marionette studio's opt-out?"


@pytest.mark.parametrize("value,kind", [(True, ""), ("true", ""), ("ask", "ask"), ("say", "")])
def test_floor_kind_preserves_the_boolean_and_standalone_decision(value, kind):
    raw = {"floor_request": value, "confidence": .9}
    plain_event = ConversationDecision(floor_request=True, confidence=.9).as_event()
    for decision in (
        ConversationDecision(**raw), ConversationDecision.model_validate(UserDict(raw)), parse_decision(raw),
    ):
        assert decision.floor_request is True and floor_requested(decision)
        assert decision.floor_kind == kind
        assert decision.model_copy().floor_kind == kind
        assert decision.as_event() == plain_event
    assert raw["floor_request"] == value


@pytest.mark.parametrize("value", [False, 1, "yes", "Ask", " ask ", "SAY", "question", ["ask"], {"ask": True}])
def test_invalid_floor_values_cannot_get_an_invitation(value):
    assert parse_decision({"floor_request": value}) is None
    raw = {"floor_request": value, "next_action": "answer", "confidence": 1}
    for decision in (parse_decision(raw), ConversationDecision.model_validate(UserDict(raw))):
        assert decision.floor_request is False and decision.floor_kind == ""


def test_only_the_raw_floor_request_can_select_ask():
    for fields in ({}, {"floor_request": True}, {"floor_request": "say"}):
        decision = parse_decision({"next_action": "answer", "floor_kind": "ask", **fields})
        assert decision.floor_kind == "" and "floor_kind" not in decision.model_dump()
        assert ("floor_request" in decision.model_fields_set) == bool(fields)
    assert ConversationDecision(floor_request="ask", floor_kind="say").floor_kind == "ask"
    assert call_control_phrase(None, "ask") == "ack"


@pytest.mark.parametrize("code,line", [
    ("hi", "जी, पूछिए।"),
    ("en", "Yes, please ask."),
    ("ml", "ശരി, ചോദിക്കൂ."),
    ("ta", "சரி, கேளுங்கள்."),
    ("te", "సరే, అడగండి."),
    ("mr", "हो, विचारा."),
    ("gu", "જી, પૂછો."),
    ("pa", "ਜੀ, ਪੁੱਛੋ।"),
    ("kn", "ಸರಿ, ಕೇಳಿ."),
    ("bn", "হ্যাঁ, জিজ্ঞাসা করুন।"),
    ("ur", "جی، پوچھیے۔"),
    ("or", "ହଁ, ପଚାରନ୍ତୁ।"),
])
def test_invite_ask_in_each_call_language(code, line):
    locale = f"{code}-IN"
    assert canned("invite_ask", locale) == line
    assert line != canned("invite_speak", locale)


@asynccontextmanager
async def _at_stage(stage):
    if stage == "completed":
        async with completed(2) as (brain, flow, llm, _):
            brain._cancel_workflow_close("caller_interruption")
            yield brain, flow, llm
        return
    brain, flow, llm = call()
    try:
        if stage != "active":
            await begin_with_audio(brain, stage)
            await interrupt(brain, "grace")
        yield brain, flow, llm
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("stage", ["active", "hangup", "decision", "completed", "do_not_call"])
async def test_only_the_spoken_invitation_changes(stage):
    observations = []
    for flag, line in (("ask", "invite_ask"), ("say", "invite_speak"), (True, "invite_speak")):
        async with _at_stage(stage) as (brain, flow, llm):
            before = len(spoken(brain))
            start = len(brain._recorder.events)
            brain._take_decision.return_value = ConversationDecision(
                floor_request=flag, confidence=.94, next_action="end_call" if stage != "active" else "answer",
            )
            await brain._handle_turn(ANNOUNCEMENT)
            brain._take_decision.assert_awaited_once_with(ANNOUNCEMENT)
            assert spoken(brain)[before:] == [canned(line, brain._conversation_language)]
            assert events(brain, "floor_request") == [{"accepted": True, "reason": "accepted"}]
            assert not brain._hold_active() and not brain._close_intent and not brain._pending_workflow_close
            assert not llm.systems and len(flow.calls) == (1 if stage == "completed" else 0)
            turn = [t for t in brain._recorder.turns if t.role == "user"][-1]
            assert (turn.text, turn.route) == (ANNOUNCEMENT, "call_control")
            if stage in ("hangup", "decision", "do_not_call"):
                assert events(brain, "closing_reopened") == [{"close": stage}]
            routes = events(brain, "route_decision")
            if stage != "do_not_call":
                assert [(r["route"], r["reason"]) for r in routes] == [("call_control", "floor_request")]
            observations.append(([name for name, _ in brain._recorder.events[start:]], routes))
    assert observations[0] == observations[1] == observations[2]


@pytest.mark.parametrize("stage", ["hangup", "completed", "do_not_call"])
async def test_contact_has_no_decision_and_keeps_the_plain_line(stage):
    async with _at_stage(stage) as (brain, _, _):
        before = len(spoken(brain))
        brain._take_decision.return_value = ConversationDecision(floor_request="ask", confidence=1)
        await brain._handle_turn(CONTACT)
        brain._take_decision.assert_not_called()
        assert not events(brain, "floor_request")
        assert spoken(brain)[before:] == [canned("invite_speak", brain._conversation_language)]


@pytest.mark.parametrize("flag,line", [("ask", "invite_ask"), ("say", "invite_speak")])
async def test_contact_after_either_invitation_returns_to_the_recorded_goodbye(recorded, flag, line):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = ConversationDecision(floor_request=flag, confidence=.93)
    await brain._handle_turn(ANNOUNCEMENT)
    assert spoken(brain) == [goodbye, canned(line, brain._conversation_language)]
    await brain._handle_turn(CONTACT)
    brain._take_decision.assert_awaited_once_with(ANNOUNCEMENT)
    assert spoken(brain)[2:] == [goodbye] and not llm.systems
    assert events(brain, "closing_retained") == [{"close": "do_not_call", "by": "recorded"}]
    assert_recorded(brain)
    await finish_dnc(brain)


@pytest.mark.parametrize("text,confidence,signal,reason", [
    (ANNOUNCEMENT, .59, None, "low_confidence"),
    (QUESTION, .99, "question", "question_signal"),
])
async def test_rejected_ask_takes_the_ordinary_reply_path(text, confidence, signal, reason):
    reply = "The violet marionette uses the narrow satin ribbon."
    brain = make_brain(llm=_LLMStub(reply=reply))
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        floor_request="ask", confidence=confidence, signal=signal,
    ))
    try:
        await brain._handle_turn(text)
        assert events(brain, "floor_request") == [{"accepted": False, "reason": reason}]
        assert spoken(brain) == [reply]
    finally:
        await cleanup(brain)


async def test_uncertain_ask_without_a_question_keeps_the_recorded_goodbye(recorded):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = ConversationDecision(floor_request="ask", confidence=.59)
    await brain._handle_turn(ANNOUNCEMENT)
    brain._take_decision.assert_awaited_once_with(ANNOUNCEMENT)
    assert events(brain, "floor_request") == [{"accepted": False, "reason": "low_confidence"}]
    assert spoken(brain)[1:] == [goodbye] and not llm.systems
    assert_recorded(brain)
    await finish_dnc(brain)


def _question_decision(**overrides):
    return ConversationDecision(**{
        "floor_request": "ask", "signal": "question", "confidence": .91, **overrides,
    })


@pytest.mark.parametrize("text,fields", [
    pytest.param(OPT_OUT_QUESTION, {}, id="question"),
    pytest.param(ANNOUNCED_QUESTION, {"floor_request": True, "confidence": .6}, id="threshold"),
    pytest.param(ANNOUNCED_QUESTION, {"floor_request": "say", "next_action": "end_call"}, id="say"),
    pytest.param(ANNOUNCED_QUESTION, {"floor_request": "true", "scope": "out_of_scope"}, id="off_goal"),
])
async def test_announced_question_invites_without_closing_the_recorded_request(recorded, text, fields):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = _question_decision(**fields)
    await brain._handle_turn(text)
    brain._take_decision.assert_awaited_once_with(text)
    assert events(brain, "floor_request") == [{"accepted": False, "reason": "question_signal"}]
    assert events(brain, "closing_reopened") == [{"close": "do_not_call", "by": "announced_question"}]
    assert spoken(brain) == [goodbye, canned("invite_ask", brain._conversation_language)]
    turn = [t for t in brain._recorder.turns if t.role == "user"][-1]
    assert (turn.text, turn.route) == (text, "call_control")
    assert not brain._close_intent and not brain._pending_workflow_close and not brain._closing
    assert not endings(brain) and not brain._hold_active() and not llm.systems
    brain._generate_reply.assert_not_called()
    assert_recorded(brain)


@pytest.mark.parametrize("kind,text", [
    ("wait", "Give me a moment to find the violet marionette's case."),
    ("end_call", "Let us finish this marionette conversation here."),
    ("stop_calling", "Take the marionette studio off your phone roster for good."),
])
async def test_explicit_action_outranks_the_announced_question(recorded, kind, text):
    brain, llm, goodbye = recorded
    about = "all_future_calls" if kind == "stop_calling" else "this_call"
    brain._take_decision.return_value = _question_decision(caller_request=proposal(kind, text, about=about))
    await brain._handle_turn(text)
    brain._take_decision.assert_awaited_once_with(text)
    assert events(brain, "caller_request") == [
        {"request": kind, "accepted": True, "reason": "accepted", "signal": "question"},
    ]
    assert not llm.systems
    if kind == "wait":
        assert_invited(brain, text, wait=True)
    else:
        assert not events(brain, "closing_reopened")
        assert spoken(brain)[1:] == ([goodbye] if kind == "stop_calling" else [])
        await finish_dnc(brain)


@pytest.mark.parametrize("fields", [
    pytest.param({"floor_request": False}, id="no_announcement"),
    pytest.param({"next_action": "answer_from_knowledge"}, id="knowledge"),
    pytest.param({"confidence": .59}, id="low_confidence"),
    pytest.param({"needs_clarification": True}, id="clarification"),
    pytest.param({"scope": "injection_attempt"}, id="injection"),
])
async def test_question_outside_the_exception_gets_one_restricted_answer(recorded, fields):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = _question_decision(**fields)
    await brain._handle_turn(OPT_OUT_QUESTION)
    assert events(brain, "closing_reopened") == [{"close": "do_not_call"}]
    assert spoken(brain) == [goodbye, llm.reply]
    brain._generate_reply.assert_awaited_once()
    await finish_dnc(brain)


@pytest.mark.parametrize("signal,line", [(None, "invite_speak"), ("question", "invite_ask")])
async def test_question_immediately_after_an_invitation_is_answered_once(recorded, signal, line):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = _question_decision(floor_request=True, signal=signal)
    await brain._handle_turn(ANNOUNCED_QUESTION)
    assert spoken(brain) == [goodbye, canned(line, brain._conversation_language)]
    brain._take_decision.return_value = _question_decision()
    await brain._handle_turn(OPT_OUT_QUESTION)
    assert events(brain, "closing_reopened")[-1] == {"close": "do_not_call"}
    assert spoken(brain)[2:] == [llm.reply]
    brain._generate_reply.assert_awaited_once()
    assert_recorded(brain)
    await finish_dnc(brain)


@pytest.mark.parametrize("action", ["answer", "end_call"])
async def test_same_question_after_hangup_still_follows_the_decision(action):
    async with _at_stage("hangup") as (brain, flow, llm):
        brain._take_decision.return_value = _question_decision(next_action=action)
        await brain._handle_turn(OPT_OUT_QUESTION)
        brain._take_decision.assert_awaited_once_with(OPT_OUT_QUESTION)
        assert events(brain, "floor_request") == [{"accepted": False, "reason": "question_signal"}]
        assert not llm.systems
        if action == "end_call":
            assert events(brain, "closing_retained") == [{"close": "hangup", "by": "decision"}]
            assert not flow.calls and brain._pending_workflow_close
        else:
            assert events(brain, "closing_reopened") == [{"close": "hangup"}]
            assert [turn["user_text"] for turn in flow.calls] == [OPT_OUT_QUESTION]
            assert not brain._pending_workflow_close
