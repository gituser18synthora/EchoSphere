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


# ── ``expects: place``: a location must actually be supplied ────────────────
#
# Independent review of the first version (2026-12-24): with only a word
# limit and a list of non-values, "I am busy", "Call me tomorrow" and "I
# cannot hear you" were still recorded as the town and transferred, and "I am
# from New Delhi" (five words) was turned away.

PLACE_GUARD = {
    "expects": "place",
    "notValues": ["appointment"],
    "rejectReplyByLanguage": {"en": AGAIN},
    "maxRejects": 2,
    "fallbackTo": "end_no_town",
}


@pytest.fixture(scope="module")
def place_graph():
    return build_definition_graph(definition(PLACE_GUARD), MemorySaver())


@pytest.mark.parametrize("text,town", [
    ("I am from New Delhi.", "New Delhi"),
    ("Main Greater Noida se bol raha hoon.", "Greater Noida"),
    ("Nahi, Delhi se nahi Jaipur se.", "Jaipur"),
    ("Mera ghar Navi Mumbai mein hai.", "Navi Mumbai"),
    ("Main abhi Bangalore mein hoon.", "Bangalore"),
    ("No, I'm from Jaipur", "Jaipur"),
    ("Westbrook", "Westbrook"), ("Old Westbrook", "Old Westbrook"), ("main Westbrook se", "Westbrook"),
])
def test_the_place_that_was_named_is_recorded_not_the_sentence(place_graph, text, town):
    result = turn(place_graph, text)
    assert result["slots"]["town"] == town
    assert result["status"] == "handoff" and "else_answer" in actions(result)


@pytest.mark.parametrize("text,reason", [
    ("Karwana hai.", "no_place"), ("Mujhe nahi pata.", "unsure"), ("I am at home", "no_place"),
    ("what is this about", "no_place"), ("Delhi or Gurgaon", "ambiguous"),
    ("I'm not from Delhi", "no_place"),
])
def test_a_reply_without_a_place_is_asked_again_and_never_transferred(place_graph, text, reason):
    result = turn(place_graph, text)
    rejected = [e for e in result["audit"] if e.get("action") == "else_answer_rejected"]
    assert rejected and rejected[0]["reason"] == reason
    assert result["status"] != "handoff" and result["awaiting"] == "hub"
    assert not result["slots"].get("town") and result["reply"] == AGAIN


@pytest.mark.parametrize("text,reason", [
    ("I am busy", "busy"), ("Main abhi busy hoon.", "busy"),
    ("Call me tomorrow", "callback"), ("Call me tomorrow.", "callback"),
    ("why should I tell you", "refusal"),
])
def test_what_is_said_instead_of_an_answer_goes_to_the_conversation(place_graph, text, reason):
    result = turn(place_graph, text)
    rejected = [e for e in result["audit"] if e.get("action") == "else_answer_rejected"]
    assert rejected and rejected[0]["reason"] == reason
    assert "off_script" in actions(result)                 # answered in context, not with "name your town"
    assert result["status"] != "handoff" and result["awaiting"] == "hub"
    assert not result["slots"].get("town")
    # ... however often it is said: no transfer because no edge matched.
    again = turn(place_graph, text, retries={"hub": 9})
    assert again["status"] != "handoff" and not again["slots"].get("town")


@pytest.mark.parametrize("text", ["I cannot hear you", "Aapki awaaz nahi aa rahi."])
def test_a_caller_who_cannot_hear_gets_the_question_again(place_graph, text):
    result = turn(place_graph, text)
    assert result["reply"] == ASK and result["awaiting"] == "hub" and result["status"] != "handoff"
    assert not result["slots"].get("town")
    worn_out = turn(place_graph, text, retries={"hub": 2})
    assert worn_out["status"] != "handoff" and "off_script" in actions(worn_out)


def test_the_author_can_send_a_callback_request_to_its_own_ending():
    guard = {**PLACE_GUARD, "routes": {"callback": "end_later", "busy": "end_later", "refusal": "nowhere"}}
    flow = definition(guard)
    flow["nodes"].append({"id": "end_later", "kind": "end", "config": {"text": "We will call another time."}})
    flow["edges"].insert(-1, {"id": "e_later", "from": "hub", "to": "end_later", "label": "call another time"})
    routed = build_definition_graph(flow, MemorySaver())
    for text in ("Call me tomorrow", "I am busy right now"):
        result = turn(routed, text)
        assert result["reply"] == "We will call another time." and result["status"] == "done"
        assert "else_answer_routed" in actions(result) and not result["slots"].get("town")
    # A route to a node the hub has no edge to is not followed.
    refused = turn(routed, "why should I tell you")
    assert refused["status"] != "handoff" and refused["awaiting"] == "hub"


def test_a_listed_non_value_is_not_a_place_either(place_graph):
    result = turn(place_graph, "Appointment")
    assert result["status"] != "handoff" and not result["slots"].get("town")


def test_a_place_named_on_a_listed_edge_is_recorded_too(place_graph):
    result = turn(place_graph, "No, not Ravenholm, I am in Eastmere")
    assert result["status"] == "handoff" and result["slots"]["town"] == "Eastmere"
    assert "place_captured" in actions(result)
    # ... and a yes-or-no branch records nothing.
    left = turn(place_graph, "not interested")
    assert not left["slots"].get("town")


@pytest.mark.parametrize("text", ["I am busy", "Call me tomorrow", "I cannot hear you"])
def test_the_plain_guard_does_not_take_them_as_a_value_either(graph, text):
    result = turn(graph, text)
    assert result["status"] != "handoff" and not result["slots"].get("town")


def test_the_guard_in_the_proposal_document_is_the_one_that_is_tested():
    """The review reads the guard out of the proposal; the document, the
    configuration tool and these tests must be about the same JSON."""
    import importlib.util
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    document = (root / "pristyn/proposals/2026-12-23_call_review_config.md").read_text(encoding="utf-8")
    written = json.JSONDecoder().raw_decode(document.split('"elseAnswerGuard":', 1)[1].lstrip())[0]
    spec = importlib.util.spec_from_file_location("call_review_config", root / "pristyn/call_review_config.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert written == tool.GUARD
    proposed = build_definition_graph(definition(written), MemorySaver())
    for text, handoff in [("I am busy", False), ("Call me tomorrow", False), ("I cannot hear you", False),
                          ("I am from New Delhi", True), ("No, I'm from Jaipur", True)]:
        assert (turn(proposed, text)["status"] == "handoff") is handoff, text


# ── ``answersOpening``: the opening line asked the first hub's question ─────


def _opening_flow(answers_opening: bool):
    hub = {"prompt": "Did you ask us to call?", "responseMode": "fixed"}
    if answers_opening:
        hub["answersOpening"] = True
    return {"id": "wf_open", "name": "open", "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "config": hub},
        {"id": "told", "kind": "end", "config": {"text": "It is about your order of a blue lamp."}},
        {"id": "bye", "kind": "end", "config": {"text": "Sorry to have troubled you."}},
    ], "edges": [
        {"id": "e0", "from": "start", "to": "hub"},
        {"id": "e_yes", "from": "hub", "to": "told", "label": "yes/haan/I did"},
        {"id": "e_no", "from": "hub", "to": "bye", "label": "no/nahi/wrong number/his brother"},
    ]}


def _first_reply(graph, text):
    return asyncio.run(graph.ainvoke({
        "current_node": None, "awaiting": None, "user_text": text, "language": "en-IN",
        "signal_override": None, "signal_authoritative": True, "slots": {}, "context_values": {},
        "status": "collecting", "node_retries": {}, "audit": [],
    }, {"configurable": {"thread_id": f"open-{next(_SERIAL)}"}}))


def test_the_first_reply_is_read_as_the_answer_to_the_opening_question():
    graph = build_definition_graph(_opening_flow(True), MemorySaver())
    assert "blue lamp" in _first_reply(graph, "yes")["reply"]
    assert _first_reply(graph, "wrong number")["reply"] == "Sorry to have troubled you."
    assert _first_reply(graph, "I am his brother")["reply"] == "Sorry to have troubled you."
    # Neither a yes nor a no: nothing behind the question is said.
    unclear = _first_reply(graph, "who is this")
    assert "blue lamp" not in (unclear.get("reply") or "") and unclear["awaiting"] == "hub"
    assert "opening_answer" in actions(unclear)


def test_without_the_option_the_first_hub_asks_its_own_question_as_before():
    graph = build_definition_graph(_opening_flow(False), MemorySaver())
    result = _first_reply(graph, "yes")
    assert result["reply"] == "Did you ask us to call?" and result["awaiting"] == "hub"
    assert "opening_answer" not in actions(result)
