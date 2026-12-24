"""A question about the call as the caller's FIRST reply ("who is this?",
"where are you calling from?"), for a flow whose first hub asked to read it.

Before any workflow has run on a call such a question is answered outside the
flow. That stays the rule. A flow whose first hub answers the opening line
(``answersOpening``) may add ``answersOpeningQuestions: true``: the question
then enters the flow as its first reply, and the hub's own edges read it. The
flow can so say who is calling and why in one line, and it knows afterwards
that it has said so.

Seen on the Pristyn LOCAL clone, 2026-12-24 (cv_92324e32ec5d, cv_2b3456dbc220):
"कहाँ से बोल रहे हो?" after the greeting was answered outside the flow, and the
flow's own line with the reason for the call could not be spoken in that turn.
"""
from unittest.mock import AsyncMock

import pytest

import shared.orchestration.workflow_engine as wfe
from shared.orchestration.intent_classifier import IntentClassification
from shared.orchestration.router import RouteDecision, RouteKind, TurnRouter
from tests.unit.test_brain_workflow_routing import (
    _LLMStub, _WorkflowStub, consumed_result, make_brain, off_script_result,
)
from voice_runtime import opening_question

OPENING_QUESTION_WORKFLOW = opening_question.REASON

INTENTS = [
    {"name": "greeting_reply", "route": "workflow:wf_main", "confidence_threshold": 0.4,
     "samples": ["haan", "yes", "haan boliye"]},
    {"name": "human_handoff", "route": "handoff", "confidence_threshold": 0.7,
     "samples": ["talk to a human"]},
]


def definition(hub_config, *, extra_start_edge=False):
    edges = [{"from": "start", "to": "hub"}]
    if extra_start_edge:
        edges.append({"from": "start", "to": "other"})
    return {"id": "wf", "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "config": hub_config},
        {"id": "other", "kind": "message", "config": {"text": "ok"}},
    ], "edges": edges}


def question():
    return IntentClassification(signal="question", confidence=.9, context_question=True, source="llm")


def brain_for(engine=None, *, declared=True, intents=INTENTS):
    brain = make_brain(workflow_engine=engine or _WorkflowStub(consumed_result("ok")), llm=_LLMStub())
    brain._router = TurnRouter(intents=intents, has_knowledge_bases=False)
    if declared:
        opening_question.flows(brain).add("wf_main")
    return brain


# ── what a flow declares ─────────────────────────────────────────────────────

@pytest.mark.parametrize("config,expected", [
    ({"answersOpening": True, "answersOpeningQuestions": True}, True),
    ({"answersOpening": True}, False),
    ({"answersOpening": True, "answersOpeningQuestions": "true"}, False),
    ({"answersOpening": True, "answersOpeningQuestions": 1}, False),
    ({"answersOpeningQuestions": True}, False),          # the hub does not answer the opening
    ({}, False),
])
def test_only_a_first_hub_that_answers_the_opening_and_says_so_declares_it(config, expected):
    assert wfe._opening_questions_enter(definition(config)) is expected


def test_a_start_with_two_ways_out_or_no_definition_declares_nothing():
    asked = {"answersOpening": True, "answersOpeningQuestions": True}
    assert wfe._opening_questions_enter(definition(asked, extra_start_edge=True)) is False
    assert wfe._opening_questions_enter(None) is False
    assert wfe._opening_questions_enter({"nodes": [], "edges": []}) is False


async def test_the_engine_reports_it_only_for_a_flow_that_asked(monkeypatch):
    engine = wfe.WorkflowEngine()
    asked = definition({"answersOpening": True, "answersOpeningQuestions": True})
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *args: asked)
    assert (await engine.flow_declarations(tenant_id="t", bot_id="b", workflow_name="wf"))["openingQuestions"] is True
    plain = definition({"answersOpening": True})
    monkeypatch.setattr(wfe, "load_workflow_definition", lambda *args: plain)
    declared = await engine.flow_declarations(tenant_id="t", bot_id="b", workflow_name="wf")
    assert "openingQuestions" not in declared      # exactly what it declared before
    assert declared == {"doNotCallNode": None, "answerContract": False}


async def test_the_call_learns_it_with_the_flow_s_other_declarations():
    engine = _WorkflowStub(consumed_result("ok"))
    engine.flow_declarations = AsyncMock(return_value={
        "doNotCallNode": None, "answerContract": False, "openingQuestions": True})
    brain = brain_for(engine, declared=False)
    await brain._learn_do_not_call_target("wf_main")
    assert opening_question.flows(brain) == {"wf_main"}

    engine.flow_declarations = AsyncMock(return_value={"doNotCallNode": None, "answerContract": False})
    other = brain_for(engine, declared=False)
    await other._learn_do_not_call_target("wf_main")
    assert opening_question.flows(other) == set()


# ── the route of the question ────────────────────────────────────────────────

def test_without_the_declaration_the_question_is_answered_outside_the_flow_as_before():
    brain = brain_for(declared=False)
    for kind in (RouteKind.CHAT, RouteKind.CLARIFY, RouteKind.WORKFLOW):
        decision = brain._apply_classification(RouteDecision(kind=kind, action="wf_main"), question())
        assert (decision.kind, decision.reason) == (RouteKind.CHAT, "context_question")


def test_with_the_declaration_the_first_question_enters_the_opening_flow():
    brain = brain_for()
    decision = brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question())
    assert decision.kind == RouteKind.WORKFLOW
    assert (decision.action, decision.intent) == ("wf_main", "greeting_reply")
    assert (decision.reason, decision.signal) == (OPENING_QUESTION_WORKFLOW, "question")


def test_only_the_first_reply_of_the_call_enters_the_flow_this_way():
    brain = brain_for()
    brain._workflow_ever_routed = True               # a flow has already run
    assert brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question()).reason == "context_question"

    brain = brain_for()
    brain._completed_workflow = "wf_main"            # the flow has finished
    assert brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question()).reason == "context_question"

    brain = brain_for()
    brain._active_workflow = "wf_main"               # inside the flow: paused there, as before
    decision = brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question())
    assert decision.reason == "context_question_in_workflow"


def test_a_bot_with_no_opening_flow_or_another_flow_is_not_touched():
    brain = brain_for(intents=INTENTS[1:])           # no opening confirmation intent
    assert brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question()).reason == "context_question"

    brain = brain_for(declared=False)
    opening_question.flows(brain).add("wf_other")    # another flow declared it, not this call's
    assert brain._apply_classification(RouteDecision(kind=RouteKind.CHAT), question()).reason == "context_question"


def test_an_explicit_knowledge_route_still_wins():
    brain = brain_for()
    decision = RouteDecision(kind=RouteKind.KNOWLEDGE, intent="office", reason="intent_knowledge")
    assert brain._apply_classification(decision, question()) is decision


def test_a_turn_that_is_no_question_about_the_call_is_routed_as_before():
    brain = brain_for()
    chat = RouteDecision(kind=RouteKind.CHAT, confidence=0.6, reason="default_chat")
    affirm = IntentClassification(intent=None, signal="affirm", confidence=0.9, source="llm")
    assert brain._apply_classification(chat, affirm).reason == "llm_affirm_entry_workflow"


# ── the turn itself ──────────────────────────────────────────────────────────

async def test_the_hub_reads_the_question_it_is_not_paused():
    engine = _WorkflowStub(consumed_result("जी, मैं Test से बोल रहा हूँ। आपने enquiry की थी, क्या बात करें?"))
    brain = brain_for(engine)
    brain._take_decision = AsyncMock(return_value=None)
    brain._classify_turn = AsyncMock(return_value=question())
    await brain._handle_turn("कहाँ से बोल रहे हो?")
    call = engine.calls[0]
    assert call["workflow_name"] == "wf_main"
    assert call["signal"] == "question"
    assert "pause_for_context" not in call
    assert brain._last_bot_reply.startswith("जी, मैं Test से बोल रहा हूँ।")


async def test_without_the_declaration_the_same_turn_never_reaches_the_flow():
    engine = _WorkflowStub(consumed_result("flow line"))
    brain = brain_for(engine, declared=False)
    brain._take_decision = AsyncMock(return_value=None)
    brain._classify_turn = AsyncMock(return_value=question())
    await brain._handle_turn("कहाँ से बोल रहे हो?")
    assert engine.calls == []
    assert brain._active_workflow is None


async def test_a_question_inside_the_flow_is_still_paused_there():
    engine = _WorkflowStub(off_script_result("Please describe the issue.", signal="question"))
    brain = brain_for(engine)
    brain._active_workflow = "wf_main"
    brain._workflow_ever_routed = True
    brain._take_decision = AsyncMock(return_value=None)
    brain._classify_turn = AsyncMock(return_value=question())
    await brain._handle_turn("Which organisation are you calling from?")
    assert engine.calls[0]["pause_for_context"] is True
