"""Synthetic turns for the caller's invitation and the post-goodbye decision."""
from contextlib import asynccontextmanager
from hashlib import sha256
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TextFrame, TranscriptionFrame, UserStoppedSpeakingFrame,
)

from shared.orchestration.caller_request import floor_requested
from shared.orchestration.decision_schema import ConversationDecision, parse_decision
from shared.orchestration.goal_engine import GoalEngine
from shared.orchestration.naturalness import SpeechNaturalnessPlanner
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind
from tests.closing_playback import finish_playback
from tests.unit.test_agentic_orchestration import _AgenticLLMStub, make_agentic_brain
from tests.unit.test_brain_hybrid_intents import _ToolStub
from tests.unit.test_brain_workflow_routing import _LLMStub, consumed_result, make_brain
from tests.unit.test_caller_request_runtime import call as agent_call, request
from tests.unit.test_closing_lifecycle import (
    QUESTION, REASONS, begin_with_audio, call, events, interrupt, spoken,
)
from tests.unit.test_workflow_closing import DOWN, UP, cleanup, endings, fence, played, short_close_grace  # noqa: F401
from voice_runtime.brain import _BrainUnderstandingPorts
from voice_runtime.transcript_gate import resolve_allowed_languages
from voice_runtime.turn_understanding import TurnUnderstanding, UnderstandingInput


ANNOUNCE = "రంగుల దీపాల గురించి ఒక విషయం అడగాలనుకుంటున్నాను"
WITH_WAIT = "ఒక్క క్షణం, దీపాల గురించి మీకు ఒక సంగతి చెప్పాలి"
QUESTION_TURN = "ఒక విషయం అడగాలి, నీలి దీపం ఎప్పుడు వస్తుంది?"
NEXT = "నీలి దీపాన్ని రెండో గదిలో పెట్టండి"
WAIT = "दिव्याची पावती शोधेपर्यंत जरा थांबा"
END = "దీపాల వివరాలు రాసుకున్నాను, ఈ ఫోన్ సంభాషణ ముగించండి"
STOP = "రంగుల దీపాల కోసం ఇకపై నాకు ఎన్నడూ ఫోన్ చేయవద్దు"
UNCLEAR = "నీలి దీపం పక్కన ఆ చిన్నది"
CLOSING_DECISION_KINDS = ("hangup", "do_not_call", "decision")


@pytest.mark.parametrize("value,expected", [
    (True, True), ("true", True), (False, False), ("false", False), ("TRUE", False),
    (" true ", False), ("yes", False), (1, False), (None, False), ([], False), ({}, False),
])
def test_only_true_or_the_exact_string_names_the_floor(value, expected):
    parsed = parse_decision({"next_action": "answer", "floor_request": value, "confidence": .8})
    assert parsed.floor_request is expected
    standalone = parse_decision({"floor_request": value, "confidence": .8})
    assert (standalone is not None) is expected
    assert floor_requested(standalone) is expected


def test_omitted_field_does_not_change_ordinary_turns_or_emit_an_event():
    decision = parse_decision({"next_action": "answer", "confidence": .94})
    record = Mock()
    assert not decision.floor_request and "floor_request" not in decision.model_dump()
    assert not floor_requested(decision, add_event=record)
    assert not floor_requested(None, add_event=record)
    record.assert_not_called()


def test_model_cannot_supply_an_already_accepted_post_goodbye_request():
    decision = parse_decision({
        "next_action": "answer", "confidence": .99, "_closing_requests": {"action": "hangup"},
    })
    assert decision._closing_requests is None
    assert "_closing_requests" not in decision.model_dump()


@pytest.mark.parametrize("fields,reason", [
    ({}, "accepted"),
    ({"scope": "out_of_scope", "signal": "hold"}, "accepted"),
    ({"floor_request": False}, "not_requested"),
    ({"signal": "question"}, "question_signal"),
    ({"next_action": "answer_from_knowledge"}, "answer_from_knowledge"),
    ({"scope": "injection_attempt"}, "injection_attempt"),
    ({"needs_clarification": True}, "needs_clarification"),
    ({"confidence": .599}, "low_confidence"),
    ({"signal": "question", "next_action": "answer_from_knowledge", "confidence": .14}, "question_signal"),
    ({"scope": "injection_attempt", "needs_clarification": True, "confidence": .2}, "injection_attempt"),
    ({"needs_clarification": True, "confidence": .2}, "needs_clarification"),
])
def test_floor_conditions_and_first_failure(fields, reason):
    decision = ConversationDecision(**{"floor_request": True, "confidence": .6, **fields})
    record = Mock()
    accepted = reason == "accepted"
    assert floor_requested(decision, add_event=record) is accepted
    record.assert_called_once_with("floor_request", accepted=accepted, reason=reason)


@pytest.mark.parametrize("fast", [True, False])
@pytest.mark.parametrize("response", [True, False])
def test_measured_floor_rule(fast, response):
    lines = GoalEngine(fast_output=fast, include_response_text=response)._build_system().splitlines()
    rule, = [line for line in lines if line.startswith("- floor_request:")]
    assert sha256(rule.encode()).hexdigest() == "52df971eaa445644d5a7844a9fac66d0ae58f982bcb47681a5ac4c79caf3aaf8"


@pytest.mark.parametrize("language,invite,check", [
    ("en", "Yes, please go ahead.", "Sorry, did you want to say something?"),
    ("hi", "जी, बताइए।", "जी, आप कुछ कहना चाहते हैं?"),
    ("ml", "ശരി, പറയൂ.", "ക്ഷമിക്കണം, നിങ്ങൾക്ക് എന്തെങ്കിലും പറയാനുണ്ടോ?"),
    ("ta", "சரி, சொல்லுங்கள்.", "மன்னிக்கவும், நீங்கள் ஏதாவது சொல்ல வேண்டுமா?"),
    ("te", "సరే, చెప్పండి.", "క్షమించండి, మీరు ఏమైనా చెప్పాలనుకుంటున్నారా?"),
    ("mr", "हो, सांगा.", "माफ करा, तुम्हाला काही सांगायचं आहे का?"),
    ("gu", "જી, બોલો.", "માફ કરશો, તમારે કંઈ કહેવું છે?"),
    ("pa", "ਜੀ, ਦੱਸੋ।", "ਮਾਫ਼ ਕਰਨਾ, ਤੁਸੀਂ ਕੁਝ ਕਹਿਣਾ ਚਾਹੁੰਦੇ ਹੋ?"),
    ("kn", "ಸರಿ, ಹೇಳಿ.", "ಕ್ಷಮಿಸಿ, ನೀವು ಏನಾದರೂ ಹೇಳಬೇಕಿತ್ತಾ?"),
    ("bn", "হ্যাঁ, বলুন।", "দুঃখিত, আপনি কি কিছু বলতে চান?"),
    ("ur", "جی، بتائیے۔", "معاف کیجیے، کیا آپ کچھ کہنا چاہتے ہیں؟"),
    ("or", "ହଁ, କୁହନ୍ତୁ।", "କ୍ଷମା କରନ୍ତୁ, ଆପଣ କିଛି କହିବାକୁ ଚାହାଁନ୍ତି କି?"),
], ids=["en", "hi", "ml", "ta", "te", "mr", "gu", "pa", "kn", "bn", "ur", "or"])
def test_invitation_and_closing_check_in_each_language(language, invite, check):
    assert canned("invite_speak", f"{language}-IN") == invite
    assert canned("closing_check", f"{language}-IN") == check


def assert_floor_event(brain, reason="accepted"):
    assert events(brain, "floor_request") == [{"accepted": reason == "accepted", "reason": reason}]


@pytest.mark.parametrize("signal,also_wait", [(None, False), ("hold", False), ("hold", True)])
async def test_invitation_alone_preserves_the_pending_ask_for_the_next_turn(signal, also_wait):
    brain, flow, llm = call()
    brain._conversation_language = "te-IN"
    text = WITH_WAIT if signal else ANNOUNCE
    brain._take_decision.return_value = ConversationDecision(
        floor_request=True, confidence=.97, signal=signal,
        caller_request=request("wait", text) if also_wait else None,
    )
    try:
        await brain._handle_turn(text)
        assert_floor_event(brain)
        if also_wait:
            assert events(brain, "caller_request")[0]["accepted"]
        route, = events(brain, "route_decision")
        assert (route["route"], route["reason"], route["signal"]) == ("call_control", "floor_request", None)
        assert spoken(brain) == [canned("invite_speak", "te-IN")]
        assert not brain._hold_active() and not events(brain, "hold_acknowledged")
        assert not flow.calls and not llm.systems
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        assert brain._silence_task is not None and not brain._silence_task.done()

        async def decide_next(text):
            assert brain._pending_ask().question == QUESTION
            return ConversationDecision(next_action="continue_workflow", confidence=.96)

        brain._take_decision = AsyncMock(side_effect=decide_next)
        await brain._handle_turn(NEXT)
        brain._take_decision.assert_awaited_once_with(NEXT)
        assert [turn["user_text"] for turn in flow.calls] == [NEXT]
        assert_floor_event(brain)
    finally:
        await cleanup(brain)


async def test_question_in_same_turn_still_gets_its_answer():
    reply = "నీలి దీపం శుక్రవారం వస్తుంది."
    brain = make_brain(llm=_LLMStub(reply=reply))
    brain._conversation_language = "te-IN"
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        floor_request=True, signal="question", confidence=.98,
    ))
    try:
        await brain._handle_turn(QUESTION_TURN)
        assert_floor_event(brain, "question_signal")
        assert spoken(brain) == [reply]
    finally:
        await cleanup(brain)


async def test_invitation_suppresses_the_classified_tool_and_its_spoken_preface():
    llm = _AgenticLLMStub([{
        "floor_request": True, "confidence": .99, "next_action": "call_tool", "intent": "lamp_status",
    }])
    brain = make_agentic_brain(llm=llm, intents=[{"name": "lamp_status", "route": "tool:find_lamp"}])
    brain._tools = _ToolStub({"colour": "indigo"})
    brain._conversation_language = "te-IN"
    brain._naturalness = SpeechNaturalnessPlanner({
        "enabled": True, "filler_words": True, "tool_ack_probability": 1.0,
    })
    try:
        await brain._handle_turn(ANNOUNCE)
        assert_floor_event(brain)
        assert events(brain, "intent_classified")[0]["tool"] == "find_lamp"
        assert not brain._tools.calls
        assert [f.text for f in brain._pushed if isinstance(f, TextFrame)] == [canned("invite_speak", "te-IN")]
    finally:
        await cleanup(brain)


async def test_bot_end_policy_cannot_replace_an_invitation():
    async with agent_call(opted_in=True, floor_request=True, signal="refusal", next_action="end_call") as (brain, _):
        brain._goal_session.end_call_reason = Mock(wraps=brain._goal_session.end_call_reason)
        await brain._handle_turn(ANNOUNCE)
        brain._goal_session.end_call_reason.assert_not_called()
        assert spoken(brain) == [canned("invite_speak", brain._conversation_language)]
        assert brain._close_intent is None


@pytest.mark.parametrize("kind", [RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY])
async def test_invitation_cannot_replace_a_protected_route(kind):
    async with agent_call(floor_request=True) as (brain, _):
        brain._apply_classification = Mock(return_value=RouteDecision(kind=kind, reason="protected"))
        await brain._handle_turn(ANNOUNCE)
        assert_floor_event(brain)
        route, = events(brain, "route_decision")
        assert (route["route"], route["reason"]) == (kind.value, "protected")
        if kind == RouteKind.CALL_CONTROL:
            assert spoken(brain) == [canned("ack", brain._conversation_language)]


@pytest.mark.parametrize("kind", [RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY])
async def test_protected_route_still_reports_an_accepted_caller_request(kind):
    async with agent_call(caller_request=request("end_call", END)) as (brain, _):
        brain._apply_classification = Mock(return_value=RouteDecision(kind=kind, reason="protected"))
        turn = UnderstandingInput(
            text=END, turn_timestamp=1.0, audio_started_at=None, completed_followup=False,
            hold_trust_decision=False, time_context_enabled=False,
        )
        result = await TurnUnderstanding().run(turn, _BrainUnderstandingPorts(brain, close_turn=None))
        assert (result.decision.kind, result.decision.reason) == (kind, "protected")
        assert events(brain, "caller_request")[0]["accepted"]
        assert result.caller_request_accepted is True


@pytest.mark.parametrize("kind,text,close", [
    ("end_call", END, "hangup"), ("stop_calling", STOP, "do_not_call"),
], ids=["hangup", "do_not_call"])
async def test_accepted_end_wins_over_floor_in_ordinary_conversation(kind, text, close):
    async with agent_call(floor_request=True, caller_request=request(kind, text)) as (brain, _):
        brain._conversation_language = "te-IN"
        await brain._handle_turn(text)
        assert_floor_event(brain)
        assert events(brain, "route_decision")[0]["reason"] == f"caller_request_{kind}"
        assert brain._close_intent.kind == close
        assert canned("invite_speak", "te-IN") not in spoken(brain)
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[close]]


@asynccontextmanager
async def after_goodbye(kind, **fields):
    brain, flow, llm = call()
    brain._config.languages.extend(["te-IN", "mr-IN"])
    brain._allowed_stt_languages = resolve_allowed_languages({}, brain._config.languages)
    brain._conversation_language = "te-IN"
    decision = ConversationDecision(**{"next_action": "end_call", "confidence": .97, **fields})
    brain._take_decision.return_value = decision
    try:
        await begin_with_audio(brain, kind)
        await interrupt(brain, "grace")
        yield brain, flow, llm, len(spoken(brain))
    finally:
        await cleanup(brain)


async def finish_turn(brain, text):
    language = "mr-IN" if text == WAIT else "te-IN"
    await brain.process_frame(TranscriptionFrame(text=text, user_id="caller", timestamp="t", language=language), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    assert not events(brain, "stt_segment_rejected")
    if brain._pending_segments:
        await brain._consume_pending_turn()
    if brain._generation is not None:
        await brain._generation


@pytest.mark.parametrize("kind", ["no_response", "policy"])
@pytest.mark.parametrize("text,fields,reply", [
    pytest.param("రాగి నమూనాను భద్రపరచాలి", {"next_action": "continue_workflow"}, None, id="answer"),
    pytest.param(WAIT, {"caller_request": request("wait", WAIT, explicit=False)}, "hold_ack", id="wait"),
    pytest.param(ANNOUNCE, {"floor_request": True}, "invite_speak", id="floor"),
    pytest.param(END, {"next_action": "answer", "caller_request": request("end_call", END)},
                 "hangup_ack", id="end"),
    pytest.param(ANNOUNCE, {"floor_request": True, "caller_request": request("end_call", ANNOUNCE)},
                 "hangup_ack", id="end_over_floor"),
    pytest.param(STOP, {"caller_request": request("stop_calling", STOP, about="all_future_calls")},
                 "dnc_ack", id="stop_calling"),
    pytest.param(STOP, {"floor_request": True, "caller_request": request("stop_calling", STOP, about="all_future_calls")},
                 "dnc_ack", id="stop_over_floor"),
])
async def test_silence_and_policy_reopen_before_the_normal_turn_guards_and_decides(kind, text, fields, reply):
    async with after_goodbye(kind, **fields) as (brain, flow, llm, before):
        observed = []
        guard = brain._guardrails.check_user_input

        def check_input(words):
            observed.append(("guard", brain._close_intent))
            return guard(words)

        async def decide(words):
            observed.append(("decision", brain._close_intent))
            state = brain._orchestration_state()
            assert state["pending_question"] == QUESTION and not state.get("closing_interrupted")
            return brain._take_decision.return_value

        brain._guardrails.check_user_input = check_input
        brain._take_decision.side_effect = decide
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert observed == [("guard", None), ("decision", None)]
        assert events(brain, "closing_reopened") == [{"close": kind}]
        assert not events(brain, "closing_retained") and not endings(brain)
        if reply is None:
            assert [turn["user_text"] for turn in flow.calls] == [text]
            return
        assert not flow.calls and not llm.systems
        assert spoken(brain)[before:] == [canned(reply, brain._conversation_language)]
        if "floor_request" in fields:
            assert_floor_event(brain)
        if "caller_request" in fields:
            reading, = events(brain, "caller_request")
            assert reading["accepted"]
        if reply in ("hold_ack", "invite_speak"):
            assert brain._hold_active() is (reply == "hold_ack")
            assert brain._close_intent is None and brain._pending_workflow_close is None
            return
        close = "hangup" if reply == "hangup_ack" else "do_not_call"
        assert brain._close_intent.kind == close
        if close == "do_not_call":
            assert brain._dnc and brain._recorder.disposition == "do_not_call"
            assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[close]]


async def test_floor_after_hangup_clears_the_hearing_check_before_the_pending_ask_can_repeat():
    text = "హల్లో, లైన్లో ఉన్నాను, మీ మాట వినిపిస్తోంది"
    async with after_goodbye("hangup", floor_request=True) as (brain, flow, llm, before):
        assert brain._hearing_probe_pending["question"] == QUESTION
        assert brain._presence_check_only(text)
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert events(brain, "closing_reopened") == [{"close": "hangup"}]
        assert_floor_event(brain)
        assert not events(brain, "presence_check_answered") and brain._hearing_probe_pending is None
        assert spoken(brain)[before:] == [canned("invite_speak", brain._conversation_language)]
        assert brain._pending_ask().question == QUESTION
        assert not flow.calls and not llm.systems


@pytest.mark.parametrize("kind", CLOSING_DECISION_KINDS)
@pytest.mark.parametrize("proposal,line", [
    ("wait", "hold_ack"), ("floor", "invite_speak"), ("floor_and_end", "invite_speak"),
])
async def test_wait_or_floor_reopens_even_when_action_is_end_call(kind, proposal, line):
    text = WAIT if proposal == "wait" else ANNOUNCE
    fields = {}
    if proposal == "wait":
        fields["caller_request"] = request("wait", text, explicit=False)
    else:
        fields["floor_request"] = True
        if proposal == "floor_and_end":
            fields["caller_request"] = request("end_call", text)
    async with after_goodbye(kind, **fields) as (brain, flow, llm, before):
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert events(brain, "closing_reopened") == [{"close": kind}]
        assert not events(brain, "closing_retained")
        assert not endings(brain) and brain._pending_workflow_close is None and brain._close_intent is None
        assert not llm.systems and not flow.calls
        assert spoken(brain)[before:] == [canned(line, brain._conversation_language)]
        assert brain._hold_active() is (proposal == "wait")
        if proposal != "wait":
            assert_floor_event(brain)
        else:
            assert not events(brain, "floor_request")
        if "caller_request" in fields:
            reading, = events(brain, "caller_request")
            assert reading["accepted"]
        if kind == "do_not_call":
            assert brain._dnc and brain._recorder.disposition == "do_not_call"


@pytest.mark.parametrize("kind", CLOSING_DECISION_KINDS)
async def test_new_explicit_end_keeps_the_same_close_before_the_model_action(kind):
    async with after_goodbye(kind, next_action="answer", caller_request=request("end_call", END)) as case:
        brain, flow, llm, before = case
        await finish_turn(brain, END)
        brain._take_decision.assert_awaited_once_with(END)
        assert events(brain, "closing_retained") == [{"close": kind, "by": "caller_request"}]
        assert not events(brain, "closing_reopened")
        assert not flow.calls and not llm.systems and len(spoken(brain)) == before
        assert not endings(brain)
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[kind]]


@pytest.mark.parametrize("kind", CLOSING_DECISION_KINDS)
async def test_stop_calling_outranks_floor_and_sets_the_disposition(kind):
    fields = {"floor_request": True, "caller_request": request("stop_calling", STOP, about="all_future_calls")}
    async with after_goodbye(kind, **fields) as (brain, flow, llm, before):
        await finish_turn(brain, STOP)
        brain._take_decision.assert_awaited_once_with(STOP)
        assert_floor_event(brain)
        assert not events(brain, "closing_reopened") and not flow.calls and not llm.systems
        assert brain._dnc and brain._recorder.disposition == "do_not_call"
        assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        assert spoken(brain)[before:] == [canned("dnc_ack", brain._conversation_language)]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS["do_not_call"]]


async def test_stop_calling_after_hangup_uses_the_authored_ending_when_declared():
    farewell = "దీపాల సంఘం జాబితా నుంచి మీ నంబరు తీసేశాం. నమస్కారం."
    async with after_goodbye("hangup", caller_request=request("stop_calling", STOP)) as case:
        brain, flow, llm, before = case
        flow.call_control_target = AsyncMock(return_value="no_contact")
        flow.result = {
            **consumed_result(farewell, done=True), "callControlHandled": "do_not_call",
            "slots": {"outcome": "opt_out"}, "terminalSetSlots": ["outcome"],
        }
        await finish_turn(brain, STOP)
        turn, = flow.calls
        assert turn["call_control"] == "do_not_call"
        assert brain._dnc and brain._recorder.disposition == "do_not_call"
        assert brain._recorder.workflow_slots["outcome"] == "opt_out"
        assert not llm.systems and spoken(brain)[before:] == [farewell]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["workflow_completed"]


@pytest.mark.parametrize("fields", [{"confidence": .42}, {"confidence": .599, "floor_request": True}])
async def test_uncertain_hangup_reopens_with_just_the_check_then_takes_a_normal_turn(fields):
    async with after_goodbye("hangup", **fields) as (brain, flow, llm, before):
        old_token = fence(brain).token
        await finish_turn(brain, UNCLEAR)
        brain._take_decision.assert_awaited_once_with(UNCLEAR)
        if "floor_request" in fields:
            assert_floor_event(brain, "low_confidence")
        else:
            assert not events(brain, "floor_request")
        assert events(brain, "closing_reopened") == [{"close": "hangup"}]
        assert not events(brain, "closing_retained") and not endings(brain)
        assert brain._close_intent is None and brain._pending_workflow_close is None
        assert brain._hearing_probe_pending is None
        assert not flow.calls and not llm.systems
        assert spoken(brain)[before:] == [canned("closing_check", brain._conversation_language)]
        await played(brain, old_token)
        assert brain._workflow_close_task is None
        brain._take_decision.return_value = ConversationDecision(confidence=.99, next_action="continue_workflow")
        await brain._handle_turn(NEXT)
        assert brain._take_decision.await_count == 2
        assert [turn["user_text"] for turn in flow.calls] == [NEXT]
        assert not endings(brain)


async def test_reopened_question_records_a_single_rejection_and_reuses_the_decision():
    async with after_goodbye("hangup", next_action="continue_workflow", floor_request=True, signal="question") as case:
        brain, flow, _, _ = case
        await finish_turn(brain, QUESTION_TURN)
        brain._take_decision.assert_awaited_once_with(QUESTION_TURN)
        assert brain._take_decision.return_value._closing_requests is None
        assert_floor_event(brain, "question_signal")
        assert events(brain, "closing_reopened") == [{"close": "hangup"}]
        assert [turn["user_text"] for turn in flow.calls] == [QUESTION_TURN]


@pytest.mark.parametrize("kind,confidence", [("hangup", .6), ("hangup", .98), ("do_not_call", .42)])
async def test_end_action_retains_at_the_hangup_boundary_or_after_do_not_call(kind, confidence):
    async with after_goodbye(kind, confidence=confidence) as (brain, flow, llm, before):
        await finish_turn(brain, UNCLEAR)
        assert events(brain, "closing_retained") == [{"close": kind, "by": "decision"}]
        assert not events(brain, "closing_reopened") and not endings(brain)
        assert not flow.calls and not llm.systems and len(spoken(brain)) == before
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[kind]]


@pytest.mark.parametrize("kind", ["wait", "stop_calling"])
async def test_evidence_outside_the_turn_cannot_change_the_goodbye(kind):
    async with after_goodbye("hangup", caller_request=request(kind, STOP)) as (brain, flow, llm, before):
        await finish_turn(brain, UNCLEAR)
        reading, = events(brain, "caller_request")
        assert not reading["accepted"] and reading["reason"] == "evidence_not_in_turn"
        assert events(brain, "closing_retained") == [{"close": "hangup", "by": "decision"}]
        assert not brain._dnc and not brain._hold_active()
        assert not flow.calls and not llm.systems and len(spoken(brain)) == before
        await finish_playback(brain)


@pytest.mark.parametrize("kind,action", [("decision", "end_call"), ("do_not_call", "answer")])
async def test_restricted_reply_still_runs_for_an_unaccepted_floor(kind, action):
    async with after_goodbye(kind, confidence=.42, next_action=action, floor_request=True) as case:
        brain, flow, llm, before = case
        await finish_turn(brain, UNCLEAR)
        assert_floor_event(brain, "low_confidence")
        assert not flow.calls
        if kind == "do_not_call":
            assert not llm.systems
            assert events(brain, "closing_retained") == [{"close": kind, "by": "recorded"}]
            assert spoken(brain)[before:] == [canned("dnc_ack", brain._conversation_language)]
        else:
            assert len(llm.systems) == 1
            assert spoken(brain)[before:] == [llm.reply]
        assert brain._close_intent.kind == kind
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[kind]]
