"""An else-is-answer hub that opted into ``elseAnswerGuard`` does not record
"I don't know", a sentence about something else, or a word its author listed
as the value it asked for, and does not take its else edge (a handover) on it.

Synthetic flow: a place is asked for, any unlisted place goes to a person."""
from __future__ import annotations

import asyncio

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration.workflow_engine import build_definition_graph

ASK = "Which town are you calling from?"
AGAIN = "Please tell me only the name of your town."
GUARD = {
    "maxWords": 4,
    "notValues": ["book it", "बुक करना है", "appointment"],
    "rejectReplyByLanguage": {"en": AGAIN},
    "maxRejects": 2,
    "fallbackTo": "end_no_town",
}


def definition(guard=GUARD):
    hub = {"prompt": ASK, "textByLanguage": {"en": ASK}, "elseIsAnswer": True,
           "captureVariable": "town", "responseMode": "fixed"}
    if guard is not None:
        hub["elseAnswerGuard"] = guard
    nodes = [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "config": hub},
        {"id": "person", "kind": "handover", "config": {"text": "Connecting you now.", "queue": "desk"}},
        {"id": "end_no_town", "kind": "end", "config": {"text": "We will call you later."}},
        {"id": "end_no", "kind": "end", "config": {"text": "No problem."}},
    ]
    edges = [
        {"id": "e0", "from": "start", "to": "hub"},
        {"id": "e_known", "from": "hub", "to": "person", "label": "Ravenholm/Eastmere"},
        {"id": "e_no", "from": "hub", "to": "end_no", "label": "not interested/nahi chahiye"},
        {"id": "e_fallback", "from": "hub", "to": "end_no_town", "label": "no town"},
        {"id": "e_else", "from": "hub", "to": "person", "label": "else"},
    ]
    return {"id": "wf_guard", "name": "guard", "nodes": nodes, "edges": edges}


_SERIAL = iter(range(10_000))


def turn(graph, text, *, retries=None, language="en-IN"):
    return asyncio.run(graph.ainvoke({
        "current_node": "hub", "awaiting": "hub", "user_text": text, "language": language,
        "signal_override": None, "signal_authoritative": True,
        "slots": {}, "context_values": {}, "status": "collecting",
        "node_retries": dict(retries or {}), "audit": [],
    }, {"configurable": {"thread_id": f"guard-{next(_SERIAL)}"}}))


def actions(result):
    return [entry.get("action") for entry in result["audit"]]


@pytest.fixture(scope="module")
def graph():
    return build_definition_graph(definition(), MemorySaver())


@pytest.mark.parametrize("text", ["Westbrook", "Old Westbrook", "main Westbrook se"])
def test_a_short_unlisted_value_is_still_the_answer(graph, text):
    result = turn(graph, text)
    assert result["slots"]["town"] == text
    assert result["status"] == "handoff" and "else_answer" in actions(result)


def test_a_listed_value_takes_its_own_edge(graph):
    result = turn(graph, "Eastmere")
    assert result["status"] == "handoff" and "else_answer_rejected" not in actions(result)


@pytest.mark.parametrize("text,reason", [
    ("Hmm, I really don't know.", "unsure"),
    ("पता नहीं", "unsure"),
    ("mujhe pata nahi hai", "unsure"),
    ("I was only asking what this call is about today", "too_long"),
    ("book it", "not_a_value"),
    ("बुक करना है।", "not_a_value"),
    ("an appointment please", "not_a_value"),
])
def test_what_is_not_a_value_is_asked_again_and_nothing_is_recorded(graph, text, reason):
    result = turn(graph, text)
    rejected = [e for e in result["audit"] if e.get("action") == "else_answer_rejected"]
    assert rejected and rejected[0]["reason"] == reason and rejected[0]["attempt"] == 1
    assert not result["slots"].get("town")
    assert result["status"] != "handoff" and result["awaiting"] == "hub"
    assert result["reply"] == AGAIN
    assert result["node_retries"] == {"hub": 1}


def test_after_the_allowed_re_asks_the_authored_fallback_is_taken_not_the_handover(graph):
    result = turn(graph, "I really don't know", retries={"hub": 2})
    assert "else_answer_fallback" in actions(result)
    assert result["status"] != "handoff"
    assert "We will call you later." in result["reply"]
    assert not result["slots"].get("town")


def test_without_an_authored_reply_or_fallback_the_turn_goes_to_the_conversation():
    bare = build_definition_graph(definition(guard=True), MemorySaver())
    result = turn(bare, "I really don't know")
    assert "else_answer_rejected" in actions(result) and "off_script" in actions(result)
    assert result["status"] != "handoff" and result["awaiting"] == "hub"
    assert not result["slots"].get("town")
    # ... for as long as it takes: no handover on a non-answer.
    again = turn(bare, "no idea", retries={"hub": 7})
    assert again["status"] != "handoff" and again["awaiting"] == "hub"


def test_a_hub_without_the_option_behaves_as_before():
    plain = build_definition_graph(definition(guard=None), MemorySaver())
    result = turn(plain, "I really don't know")
    assert result["status"] == "handoff"
    assert result["slots"]["town"] == "I really don't know"
    assert "else_answer_rejected" not in actions(result)


def test_an_explicit_branch_still_wins_over_the_guard(graph):
    result = turn(graph, "not interested")
    assert "No problem." in result["reply"] and "else_answer_rejected" not in actions(result)
