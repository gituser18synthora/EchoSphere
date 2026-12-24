"""The configuration proposed by the 2026-12-23 call review, run end to end
on the workflow engine: short opening, the treatment line only after the
person confirmed the enquiry, city confirmation, key terms, ring limit.

The flow is a sanitized copy of the live structure
(``tests/fixtures/workflows/city_confirmation_flow.json``: node ids, hub
options and edge labels; no brand, queue or call data). The proposed
configuration is produced by ``pristyn/call_review_config.py``, the same code
an operator runs on an exported workflow. Nothing here touches a database."""
from __future__ import annotations

import asyncio
import copy
import importlib.util
import itertools
import json
import re
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration.workflow_engine import build_definition_graph
from shared.providers.stt.sarvam_keyterms import derive_keyterms

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/workflows/city_confirmation_flow.json"
CONTEXT_LINE = "[contextLine]"          # the dialer's sentence that names the treatment
HANDOVER = "लाइन पर बने रहिए"
ASK_CITY = "किस शहर से"
ONLY_CITY = "सिर्फ़ अपने शहर का नाम"
CALL_LATER = "बाद में कॉल कर लेंगे"
TEAM_WILL_CALL = "टीम जल्द ही आपसे संपर्क करेगी"
POLITE_END = "अपना समय देने के लिए धन्यवाद"


def _tool():
    spec = importlib.util.spec_from_file_location("call_review_config", ROOT / "pristyn/call_review_config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _tool()


@pytest.fixture(scope="module")
def live():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def proposed(live):
    return tool.apply(live)


@pytest.fixture(scope="module")
def graph(proposed):
    return build_definition_graph(proposed, MemorySaver())


@pytest.fixture(scope="module")
def live_graph(live):
    return build_definition_graph(live, MemorySaver())


_SERIAL = itertools.count()


def call(graph, *said, language="hi-IN"):
    """A whole call: what the caller says turn by turn. Returns one result
    per turn (reply, status, slots, audit)."""
    state = {"current_node": None, "awaiting": None, "slots": {}, "node_retries": {}, "status": "collecting"}
    turns = []
    for text in said:
        state = asyncio.run(graph.ainvoke({
            "current_node": state["current_node"], "awaiting": state["awaiting"], "user_text": text,
            "language": language, "signal_override": None, "signal_authoritative": True,
            "slots": dict(state["slots"]), "context_values": {}, "status": state["status"],
            "node_retries": dict(state["node_retries"]), "audit": [],
        }, {"configurable": {"thread_id": f"review-{next(_SERIAL)}"}}))
        turns.append(state)
    return turns


def spoken(turns) -> str:
    return " | ".join(str(turn.get("reply") or "") for turn in turns)


# ── the fixture and the tool ────────────────────────────────────────────────


def test_the_fixture_holds_structure_only(live):
    text = FIXTURE.read_text(encoding="utf-8")
    assert not re.search(r"\d{7,}", text)                      # no phone numbers or ids
    assert {node["kind"] for node in live["nodes"]} == {"start", "intent", "handover", "end", "condition"}
    hubs = [n for n in live["nodes"] if n["kind"] == "intent"]
    assert len(hubs) == 3 and all(n["config"].get("elseIsAnswer") is True for n in hubs)


def test_the_tool_changes_a_copy_and_only_what_it_says(live, proposed):
    before = copy.deepcopy(live)
    again = tool.apply(live)
    assert live == before and again == proposed                # pure and repeatable
    assert {n["id"] for n in proposed["nodes"]} - {n["id"] for n in live["nodes"]} == {
        tool.IDENTITY_HUB, tool.CONTEXT_HUB}
    old = {n["id"]: n for n in live["nodes"]}
    for node in proposed["nodes"]:
        if node["id"] in old:
            added = set(node["config"]) - set(old[node["id"]]["config"])
            kept = {key: node["config"][key] for key in old[node["id"]]["config"]}
            assert kept == old[node["id"]]["config"]
            assert added <= {"elseAnswerGuard", "ringTimeoutSeconds"}
    # Every label the bot's owner tuned is still on an edge of its hub.
    for edge in live["edges"]:
        if edge["from"] != "n_start":
            assert any(e["from"] == edge["from"] and e["to"] == edge["to"] and e["label"] == edge["label"]
                       for e in proposed["edges"])
    with pytest.raises(ValueError):
        tool.apply(proposed)                                   # not applied twice


def test_the_tool_writes_a_file_and_touches_nothing_else(tmp_path, capsys):
    source = tmp_path / "exported.json"
    source.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    assert tool.main([str(source)]) == 0
    written = json.loads((tmp_path / "exported.proposed.json").read_text(encoding="utf-8"))
    assert any(node["id"] == tool.IDENTITY_HUB for node in written["nodes"])
    assert "nothing was applied anywhere" in capsys.readouterr().out


# ── 1. opening: short, and no treatment before the person is confirmed ──────


def test_the_greeting_is_short_and_names_no_treatment():
    for texts in (tool.GREETING, tool.GREETING_WITH_NAME):
        for language, text in texts.items():
            assert "contextLine" not in text and "category" not in text
            assert len(text.split()) <= 18, (language, text)   # a proxy; seconds are measured on calls
            assert text.rstrip().endswith("?")                 # it ends on the identity question


@pytest.mark.parametrize("first", ["haan", "ji haan", "haan ki thi", "ji haan maine hi ki thi", "yes", "हाँ", "जी हाँ की थी"])
def test_a_yes_to_the_enquiry_question_is_followed_by_the_reason_for_the_call(graph, first):
    turns = call(graph, first)
    assert turns[0]["reply"] == CONTEXT_LINE and turns[0]["awaiting"] == tool.CONTEXT_HUB


@pytest.mark.parametrize("first", [
    "haan boliye", "ji boliye", "boliye", "haan bolo", "bataiye", "हाँ बोलिए",           # permission to talk
    "kaun bol raha hai", "ji boliye kaun", "who is this", "hello", "kya", "kahan se bol rahe ho",
])
def test_permission_to_talk_is_not_confirmation(graph, first):
    turns = call(graph, first)
    assert CONTEXT_LINE not in spoken(turns)
    assert turns[0]["awaiting"] == tool.IDENTITY_HUB and turns[0]["status"] == "collecting"
    # Once the person does confirm, the call goes on.
    assert call(graph, first, "haan ki thi")[-1]["reply"] == CONTEXT_LINE


@pytest.mark.parametrize("first", [
    "main unka bhai bol raha hoon", "haan, main unka bhai bol raha hoon", "main unki wife bol rahi hoon",
    "wo ghar par nahi hain", "galat number", "wrong number", "nahi", "maine enquiry nahi ki",
    "this is his brother", "मैं उनका भाई बोल रहा हूँ", "गलत नंबर",
])
def test_someone_else_or_a_no_hears_nothing_about_the_treatment(graph, first):
    turns = call(graph, first)
    assert CONTEXT_LINE not in spoken(turns) and turns[-1]["status"] == "done"
    assert POLITE_END in turns[-1]["reply"]


def test_no_path_reaches_the_reason_for_the_call_without_the_yes_edge(proposed):
    into = [edge for edge in proposed["edges"] if edge["to"] == tool.CONTEXT_HUB]
    assert [edge["from"] for edge in into] == [tool.IDENTITY_HUB]
    tokens = {token.strip().casefold() for token in into[0]["label"].split("/")}
    assert "else" not in tokens and not {"boliye", "haan boliye", "bol raha hoon"} & tokens
    start = [edge for edge in proposed["edges"] if edge["from"] == "n_start"]
    assert [edge["to"] for edge in start] == [tool.IDENTITY_HUB]
    identity = next(node for node in proposed["nodes"] if node["id"] == tool.IDENTITY_HUB)
    assert identity["config"]["answersOpening"] is True
    assert "contextLine" not in json.dumps(identity["config"], ensure_ascii=False)


@pytest.mark.parametrize("first,ending", [("abhi busy hoon", CALL_LATER), ("baad mein call karo", CALL_LATER)])
def test_a_busy_caller_is_let_go_at_the_opening(graph, first, ending):
    turns = call(graph, first)
    assert ending in turns[-1]["reply"] and CONTEXT_LINE not in spoken(turns)


def test_not_interested_after_the_reason_ends_politely(graph):
    assert POLITE_END in call(graph, "haan", "nahi chahiye")[-1]["reply"]


# ── 2. city confirmation ────────────────────────────────────────────────────

AT_CITY_QUESTION = ("haan", "haan", "nahi")        # confirmed, agreed to talk, "not from that city"


@pytest.mark.parametrize("answer,city", [
    ("I am from New Delhi.", "New Delhi"),
    ("Main Greater Noida se bol raha hoon.", "Greater Noida"),
    ("Mera ghar Navi Mumbai mein hai.", "Navi Mumbai"),
    ("Main abhi Bangalore mein hoon.", "Bangalore"),
    ("Main Meerut se bol raha hoon.", "Meerut"),             # a town the flow does not list
    ("Aligarh", "Aligarh"),
    ("Nahi, Delhi se nahi Aligarh se.", "Aligarh"),
])
def test_a_city_that_was_named_is_recorded_and_transferred(graph, answer, city):
    last = call(graph, *AT_CITY_QUESTION, answer)[-1]
    assert last["status"] == "handoff" and HANDOVER in last["reply"]
    assert last["slots"]["patient_city"] == city


def test_a_correction_at_the_confirmation_question_records_the_right_city(graph):
    last = call(graph, "haan", "haan", "Nahi, Delhi se nahi Jaipur se.")[-1]
    assert last["status"] == "handoff" and last["slots"]["patient_city"] == "Jaipur"


@pytest.mark.parametrize("answer", ["Call me tomorrow.", "Main abhi busy hoon.", "kal call karna", "I'll call you back"])
def test_a_callback_request_is_not_a_city(graph, answer):
    last = call(graph, *AT_CITY_QUESTION, answer)[-1]
    assert last["status"] == "done" and CALL_LATER in last["reply"]
    assert not last["slots"].get("patient_city")


@pytest.mark.parametrize("answer", ["Aapki awaaz nahi aa rahi.", "I cannot hear you", "Mujhe nahi pata.", "Karwana hai."])
def test_an_audio_complaint_or_a_non_answer_is_asked_again_never_transferred(graph, answer):
    last = call(graph, *AT_CITY_QUESTION, answer)[-1]
    assert last["status"] == "collecting" and last["awaiting"] in ("n_hub_city_ask", "n_hub_city_reason")
    assert not last["slots"].get("patient_city") and HANDOVER not in last["reply"]
    assert "शहर" in last["reply"]                             # the city is asked for again


def test_wanting_the_treatment_is_not_a_city(graph):
    turns = call(graph, *AT_CITY_QUESTION, "Karwana hai.", "करवाना है।", "karwana hai")
    assert [ONLY_CITY in turn["reply"] for turn in turns[3:5]] == [True, True]
    assert turns[-1]["status"] == "done" and TEAM_WILL_CALL in turns[-1]["reply"]
    assert not turns[-1]["slots"].get("patient_city") and HANDOVER not in spoken(turns)


def test_the_live_flow_did_transfer_those_replies(live_graph):
    """What the proposal changes: on the structure that is live today, the
    same replies are recorded as the city and sent to a person."""
    for answer in ("Karwana hai.", "Call me tomorrow."):
        state = asyncio.run(live_graph.ainvoke({
            "current_node": "n_hub_city_ask", "awaiting": "n_hub_city_ask", "user_text": answer,
            "language": "hi-IN", "signal_override": None, "signal_authoritative": True, "slots": {},
            "context_values": {}, "status": "collecting", "node_retries": {}, "audit": [],
        }, {"configurable": {"thread_id": f"live-{next(_SERIAL)}"}}))
        assert state["status"] == "handoff" and state["slots"]["patient_city"] == answer


def test_a_yes_at_the_confirmation_question_still_transfers(graph):
    last = call(graph, "haan", "haan", "haan ji")[-1]
    assert last["status"] == "handoff"


def test_a_request_for_a_person_is_still_honoured_and_records_no_city(graph):
    last = call(graph, "haan", "haan", "agent se baat karao")[-1]
    assert last["status"] == "handoff" and not last["slots"].get("patient_city")


# ── 3. key terms and the transfer ───────────────────────────────────────────


def test_the_names_scope_gives_the_recognizer_the_city_names(proposed):
    names = derive_keyterms(workflows=[proposed], intents=[], languages=["hi-IN", "en-IN"],
                            scope=tool.STT_SETTINGS["keyterms_auto_scope"])
    default = derive_keyterms(workflows=[proposed], intents=[], languages=["hi-IN", "en-IN"])
    assert {"Delhi", "New Delhi", "Navi Mumbai", "Jaipur", "Bhubaneswar"} <= set(names)
    everyday = {"chahiye", "call", "nahi", "haan", "abhi", "dekh", "boliye", "enquiry"}
    assert not everyday & {word.casefold() for term in names for word in term.split()}
    assert everyday & {term.casefold() for term in default}     # what the bot gets today


def test_the_transfer_carries_the_ring_limit(graph):
    last = call(graph, "haan", "haan", "haan")[-1]
    assert last["status"] == "handoff"
    assert last["handoff_data"] == {"ring_timeout_seconds": str(tool.RING_TIMEOUT_SECONDS)}
    # The dialer's agent list rides with it under the name the switch reads.
    state = asyncio.run(graph.ainvoke({
        "current_node": "n_hub_city_ask", "awaiting": "n_hub_city_ask", "user_text": "Aligarh",
        "language": "hi-IN", "signal_override": None, "signal_authoritative": True, "slots": {},
        "context_values": {"deskList": "desk-a,desk-b"}, "status": "collecting", "node_retries": {}, "audit": [],
    }, {"configurable": {"thread_id": f"ring-{next(_SERIAL)}"}}))
    assert state["handoff_data"] == {"transfer_no": "desk-a,desk-b", "ring_timeout_seconds": "25"}
