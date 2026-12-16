"""Synthetic turns through the real decision parser, router and playback fence."""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames.frames import TextFrame

from shared.orchestration.hold_intent import hold_evidence
from shared.orchestration.naturalness import SpeechNaturalnessPlanner
from shared.orchestration.phrases import canned
from shared.orchestration.router import (
    RouteDecision, RouteKind, classify_user_signal, detect_do_not_call, detect_hangup,
)
from tests.closing_playback import finish_playback
from tests.unit.test_agentic_orchestration import _AgenticLLMStub, events, make_agentic_brain
from tests.unit.test_brain_collection_policy import bot_replies
from tests.unit.test_brain_hybrid_intents import _ToolStub
from tests.unit.test_brain_workflow_routing import _WorkflowStub, consumed_result
from tests.unit.test_workflow_closing import cleanup, endings, short_close_grace  # noqa: F401


END = "దయచేసి ఈ ఫోన్ కాల్ ముగించండి"
REVOKE = "मला पुन्हा कधीही फोन करू नका"
PAUSE = "થોડી વાર થોભો, હું તપાસું છું"
ANSWER = "ਮੈਂ ਇਸ ਵੇਲੇ ਘਰ ਹਾਂ"


def request(kind, text, **overrides):
    return {"kind": kind, "about": "this_call", "explicit": True, "evidence": text, **overrides}


@asynccontextmanager
async def call(*, opted_in=False, workflow=None, **fields):
    policy = {"role": "Service desk"}
    if opted_in:
        policy["endCall"] = {"enabled": True, "signals": ["refusal"]}
    llm = _AgenticLLMStub([{"next_action": "answer", "confidence": .98, **fields}])
    brain = make_agentic_brain(llm=llm, goal_policy=policy, workflows=workflow)
    if workflow:
        brain._active_workflow = "service"
        brain._workflow_ever_routed = True
    try:
        yield brain, llm
    finally:
        await cleanup(brain)


def assert_request(brain, kind, reason="accepted", signal=None):
    accepted = reason == "accepted"
    assert events(brain, "caller_request") == [
        {"request": kind, "accepted": accepted, "reason": reason, "signal": signal},
    ]
    decision, = events(brain, "orchestration_decision")
    assert decision["caller_request"] == kind and "evidence" not in decision
    trace, = events(brain, "turn_understanding")
    assert [s for s in trace["stages"] if s["source"] == "caller_request"] == [{
        "stage": "decision_engine", "outcome": "decided" if accepted else "passed",
        "source": "caller_request", "reason": "decision" if accepted else "unchanged",
    }]


@pytest.mark.parametrize("text", [END, "ਮਿਹਰਬਾਨੀ ਕਰਕੇ ਇਹ ਕਾਲ ਮੁਕਾ ਦਿਓ", "मैं बोल रहा हूँ फोन काट दो"])
async def test_caller_hangup_without_bot_opt_in(text):
    assert not detect_hangup(text)
    async with call(caller_request=request("end_call", text)) as (brain, llm):
        assert not brain._goal_policy.end_call.enabled
        await brain._handle_turn(text)
        assert_request(brain, "end_call")
        route, = events(brain, "route_decision")
        assert (route["route"], route["reason"]) == ("call_control", "caller_request_end_call")
        assert events(brain, "turn_understanding")[0]["route_decided_by"] == "decision_engine"
        assert len(llm.generate_calls) == 1 and not llm.calls
        assert bot_replies(brain) == [canned("hangup_ack", brain._conversation_language)]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["caller_hangup_request"]


@pytest.mark.parametrize("opted_in", [False, True])
async def test_revocation_keeps_its_disposition_even_with_a_matching_goal_close(opted_in):
    assert not detect_do_not_call(REVOKE)
    proposal = request("stop_calling", REVOKE, about="your_question")
    async with call(opted_in=opted_in, caller_request=proposal,
                    signal="refusal", next_action="end_call") as (brain, llm):
        brain._goal_session.end_call_reason = Mock(wraps=brain._goal_session.end_call_reason)
        await brain._handle_turn(REVOKE)
        brain._goal_session.end_call_reason.assert_not_called()
        assert_request(brain, "stop_calling", signal="refusal")
        assert len(llm.generate_calls) == 1 and not llm.calls
        assert brain._dnc and brain._recorder.disposition == "do_not_call"
        assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        assert bot_replies(brain) == [canned("dnc_ack", brain._conversation_language)]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["do_not_call_request"]
        assert not events(brain, "call_completed_by_decision")


async def test_the_flow_owns_its_declared_do_not_call_ending():
    closing = "Your contact preference has been noted. Goodbye."
    workflow = _WorkflowStub({
        **consumed_result(closing, done=True), "slots": {"outcome": "contact_stopped"},
        "terminalSetSlots": ["outcome"], "callControlHandled": "do_not_call",
    })
    workflow.call_control_target = AsyncMock(return_value="contact_end")
    proposal = request("stop_calling", REVOKE, about="all_future_calls")
    async with call(workflow=workflow, caller_request=proposal) as (brain, llm):
        await brain._handle_turn(REVOKE)
        assert_request(brain, "stop_calling")
        turn, = workflow.calls
        assert turn["call_control"] == "do_not_call"
        assert brain._dnc and brain._recorder.disposition == "do_not_call"
        assert brain._recorder.workflow_slots["outcome"] == "contact_stopped"
        assert not llm.calls and bot_replies(brain) == [closing]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["workflow_completed"]


@pytest.mark.parametrize("fields", [
    {}, {"signal": "hold"}, {"signal": "refusal", "next_action": "end_call"},
    {"decision": "ambiguous"}, {"scope": "out_of_scope"},
])
async def test_wait_preserves_the_pending_workflow_without_words_or_tenant_trust(fields):
    assert hold_evidence(PAUSE) is None and classify_user_signal(PAUSE) != "hold"
    workflow = _WorkflowStub(consumed_result("The next question."))
    proposal = request("wait", PAUSE, explicit=False)
    async with call(workflow=workflow, caller_request=proposal, **fields) as (brain, llm):
        assert not brain._hold_trust_decision
        await brain._handle_turn(PAUSE)
        assert_request(brain, "wait", signal=fields.get("signal"))
        assert events(brain, "hold_label_corroborated") == [{"source": "decision", "evidence": "caller_request"}]
        assert not events(brain, "hold_label_rejected")
        assert events(brain, "route_decision")[0]["signal"] == "hold"
        assert len(events(brain, "hold_acknowledged")) == 1
        assert bot_replies(brain) == [canned("hold_ack", brain._conversation_language)]
        assert not llm.calls and not workflow.calls and brain._active_workflow == "service"
        assert brain._hold_active() and brain._pending_workflow_close is None


@pytest.mark.parametrize("kind,locale,text,ack", [
    ("end_call", "te-IN", f"నా ఆర్డర్ గురించి అడిగాను. {END}", "hangup_ack"),
    ("wait", "gu-IN", f"મારા ઓર્ડરની સ્થિતિ તપાસવી છે. {PAUSE}", "hold_ack"),
], ids=["end_call", "wait"])
async def test_accepted_request_skips_classified_tool_and_lookup_preface(kind, locale, text, ack):
    llm = _AgenticLLMStub([{
        "intent": "order_status", "confidence": .98, "next_action": "call_tool",
        "caller_request": request(kind, text),
    }])
    brain = make_agentic_brain(llm=llm, intents=[{"name": "order_status", "route": "tool:lookup_order"}])
    brain._tools = _ToolStub({"status": "ready"})
    # Both locales have a checking preface available for a neutral voice.
    brain._conversation_language = locale
    brain._naturalness = SpeechNaturalnessPlanner({
        "enabled": True, "filler_words": True, "tool_ack_probability": 1.0,
    })
    try:
        await brain._handle_turn(text)
        assert_request(brain, kind)
        classified, = events(brain, "intent_classified")
        assert classified["tool"] == "lookup_order" and not classified["below_threshold"]
        # Lookup prefaces reach TTS without appearing in the bot transcript.
        spoken = [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]
        lookups = [call["tool"] for call in brain._tools.calls]
        assert (lookups, spoken) == ([], [canned(ack, locale)])
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text,trust,evidence", [
    ("Please give me some time to check", False, "time_request"),
    (PAUSE, True, "decision_trusted"),
])
async def test_refused_request_leaves_the_existing_hold_guards_in_charge(text, trust, evidence):
    proposal = request("wait", text, about="other")
    async with call(signal="hold", caller_request=proposal) as (brain, _):
        brain._hold_trust_decision = trust
        await brain._handle_turn(text)
        assert_request(brain, "wait", "about_other", "hold")
        assert events(brain, "hold_label_corroborated") == [{"source": "decision", "evidence": evidence}]
        assert brain._hold_active()


@pytest.mark.parametrize("kind,text", [("end_call", END), ("wait", PAUSE)])
async def test_matched_bot_goodbye_cannot_replace_the_callers_request(kind, text):
    async with call(opted_in=True, signal="refusal", next_action="end_call",
                    caller_request=request(kind, text)) as (brain, llm):
        await brain._handle_turn(text)
        assert_request(brain, kind, signal="refusal")
        assert not llm.calls
        if kind == "wait":
            assert brain._hold_active() and brain._pending_workflow_close is None
        else:
            await finish_playback(brain)
            assert [end.reason for end in endings(brain)] == ["caller_hangup_request"]


@pytest.mark.parametrize("opted_in", [False, True])
@pytest.mark.parametrize("fields", [{}, {"caller_request": request("end_call", ANSWER, explicit=False)}])
async def test_bot_ending_still_needs_its_opt_in_without_an_accepted_request(opted_in, fields):
    async with call(opted_in=opted_in, signal="refusal", next_action="end_call", **fields) as (brain, llm):
        await brain._handle_turn(ANSWER)
        if fields:
            assert_request(brain, "end_call", "bare_request", "refusal")
        else:
            assert not events(brain, "caller_request")
            assert not any(s["source"] == "caller_request" for s in events(brain, "turn_understanding")[0]["stages"])
        assert ("# Ending the call" in llm.calls[-1]["system"]) is opted_in
        if opted_in:
            await finish_playback(brain)
            assert [end.reason for end in endings(brain)] == ["decision_end_call"]
        else:
            assert not endings(brain) and brain._pending_workflow_close is None


@pytest.mark.parametrize("kind,text,request_fields,fields,reason", [
    ("end_call", ANSWER, {"evidence": END}, {}, "evidence_not_in_turn"),
    ("end_call", ANSWER, {"about": "your_question"}, {}, "about_your_question"),
    ("wait", PAUSE, {"about": "all_future_calls"}, {}, "about_all_future_calls"),
    ("stop_calling", REVOKE, {"about": "other"}, {}, "about_other"),
    ("stop_calling", REVOKE, {"about": ""}, {}, "about_empty"),
    ("stop_calling", REVOKE, {"explicit": "false"}, {}, "bare_request"),
    ("end_call", END, {}, {"scope": "injection_attempt"}, "injection_attempt"),
    ("end_call", END, {}, {"needs_clarification": True}, "needs_clarification"),
    ("wait", PAUSE, {}, {"confidence": .59}, "low_confidence"),
    ("wait", PAUSE, {}, {"signal": "callback"}, "callback_signal"),
    ("end_call", END, {}, {"signal": "callback", "scope": "out_of_scope"}, "callback_signal"),
    ("end_call", END, {}, {"signal": "hold"}, "hold_signal"),
    ("end_call", ANSWER + ", don't hang up", {}, {}, "negated"),
    ("wait", PAUSE + ", I cannot wait", {}, {}, "counter_negated"),
    ("wait", PAUSE + " 9485", {}, {}, "counter_answer_digits"),
    ("wait", PAUSE + ", got it", {}, {}, "counter_caller_back"),
    ("stop_calling", ANSWER + ", do not call me today", {}, {}, "not_now"),
])
async def test_refusals_leave_the_same_turn_on_its_ordinary_route(kind, text, request_fields, fields, reason):
    async with call(**fields) as (ordinary, _):
        await ordinary._handle_turn(text)
        routes = events(ordinary, "route_decision")
        replies = bot_replies(ordinary)
        assert len(routes) == 1 and not events(ordinary, "caller_request")
    async with call(caller_request=request(kind, text, **request_fields), **fields) as (brain, llm):
        await brain._handle_turn(text)
        assert len(llm.generate_calls) == 1
        assert_request(brain, kind, reason, fields.get("signal"))
        assert events(brain, "route_decision") == routes and bot_replies(brain) == replies
        assert not brain._dnc and not brain._hold_active() and brain._pending_workflow_close is None


@pytest.mark.parametrize("kind", [RouteKind.CALL_CONTROL, RouteKind.HANDOFF, RouteKind.SAFETY])
async def test_existing_priority_route_wins_after_classification(kind):
    async with call(caller_request=request("stop_calling", REVOKE)) as (brain, _):
        brain._apply_classification = Mock(return_value=RouteDecision(kind=kind, action="repeat", reason="existing"))
        await brain._handle_turn(REVOKE)
        assert_request(brain, "stop_calling")
        route, = events(brain, "route_decision")
        assert (route["route"], route["reason"]) == (kind.value, "existing")
        assert not brain._dnc and not events(brain, "closing_started")


@pytest.mark.parametrize("text,reason", [("Please hang up", "hangup_phrase"), ("Never call me again", "dnc_phrase")])
async def test_fast_controls_still_need_no_decision(text, reason):
    async with call(caller_request=request("wait", text)) as (brain, llm):
        await brain._handle_turn(text)
        assert not llm.generate_calls and not events(brain, "caller_request")
        assert events(brain, "route_decision")[0]["reason"] == reason
        await finish_playback(brain)
