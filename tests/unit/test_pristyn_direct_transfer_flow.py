"""The direct-transfer flow of the cloned LOCAL Pristyn bot
(``pristyn/direct_transfer_clone/flow_config.py``), walked on the workflow
engine with no model: the structure, and what the word lists alone decide
when the decision model gives no answer.

Greeting -> acknowledgement -> reason for the call -> transfer or close. No
city step. A bare yes to "Kaise hain aap?" is never consent to a transfer.
Nothing here touches a database or a model."""
from __future__ import annotations

import asyncio
import importlib.util
import itertools
import json
import re
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration.workflow_engine import build_definition_graph

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "pristyn/direct_transfer_clone"
REASON = "[contextLine]"                 # the dialer's sentence, spoken word for word
TRANSFER = "आपको आपके शहर के क्लिनिक से अभी जोड़ रहा हूँ, कृपया लाइन पर बने रहिए।"
POLITE_END = "अपना समय देने के लिए धन्यवाद। जब भी ज़रूरत हो"
CALL_LATER = "बाद में कॉल कर लेंगे"
THINK_IT_OVER = "आराम से सोच लीजिए"
EMERGENCY = "नज़दीकी अस्पताल"
FEMININE = re.compile(r"रही हूँ|रही हूं|सकती हूँ|करूँगी|rahi hoon|rahi hun|sakti h|karungi", re.I)


def _config():
    spec = importlib.util.spec_from_file_location("pristyn_direct_transfer_flow", FOLDER / "flow_config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


flow = _config()


@pytest.fixture(scope="module")
def definition():
    return flow.workflow()


@pytest.fixture(scope="module")
def graph(definition):
    return build_definition_graph(definition, MemorySaver())


_SERIAL = itertools.count()


def call(graph, *said, language="hi-IN"):
    """A whole call, turn by turn, read by the word lists alone."""
    state = {"current_node": None, "awaiting": None, "slots": {}, "node_retries": {}, "status": "collecting"}
    turns = []
    for text in said:
        state = asyncio.run(graph.ainvoke({
            "current_node": state["current_node"], "awaiting": state["awaiting"], "user_text": text,
            "language": language, "signal_override": None, "signal_authoritative": True,
            "slots": dict(state["slots"]), "context_values": {}, "status": state["status"],
            "node_retries": dict(state["node_retries"]), "audit": [],
        }, {"configurable": {"thread_id": f"direct-{next(_SERIAL)}"}}))
        turns.append(state)
    return turns


def _node(definition, node_id):
    return next(node for node in definition["nodes"] if node["id"] == node_id)


# ── the opening and the prompt ──────────────────────────────────────────────

def test_the_greeting_is_the_opening_line_alone():
    assert flow.GREETING["hi-IN"] == "Hello, main Pristyn Care se bol raha hoon. Kaise hain aap?"
    for text in flow.GREETING.values():
        assert "contextLine" not in text and "{" not in text and "[" not in text


def test_the_bot_speaks_as_a_man_everywhere(definition):
    """The configured voices are male: the greeting, every authored line and
    the prompt's own examples keep one gender."""
    authored = json.dumps(definition, ensure_ascii=False) + " ".join(flow.GREETING.values())
    assert not FEMININE.search(authored)
    assert "masculine" in flow.SYSTEM_PROMPT and "female" not in flow.SYSTEM_PROMPT.lower()


def test_the_prompt_leaves_the_flows_lines_to_the_flow():
    prompt = flow.SYSTEM_PROMPT
    assert "Never ask which city" in prompt
    assert "Never say you are connecting or transferring" in prompt
    assert len(prompt) < 12000


# ── structure ───────────────────────────────────────────────────────────────

def test_no_city_step_is_left(definition):
    text = json.dumps(definition, ensure_ascii=False).casefold()
    assert not [node["id"] for node in definition["nodes"] if "city" in node["id"]]
    for word in ("किस शहर", "kis sheher", "which city", "expects"):
        assert word not in text


def test_every_edge_joins_two_nodes_and_every_node_is_reached(definition):
    ids = {node["id"] for node in definition["nodes"]}
    assert all(edge["from"] in ids and edge["to"] in ids for edge in definition["edges"])
    options = [option["to"] for node in definition["nodes"] for option in node["config"].get("answerOptions", [])]
    assert set(options) <= ids
    reached = {edge["to"] for edge in definition["edges"]} | set(options) | {"n_start"}
    assert reached == ids


def test_the_reason_for_the_call_is_the_dialers_sentence_and_nothing_else(definition):
    hub = _node(definition, "n_hub_context")["config"]
    assert hub["prompt"] == REASON and set(hub["textByLanguage"].values()) == {REASON}
    assert hub["responseMode"] == "fixed"


def test_the_transfer_is_the_one_the_bot_already_had(definition):
    config = _node(definition, "n_handover_bd")["config"]
    assert config["text"] == TRANSFER
    assert config["queue"] == "pristyn_bd" and config["contextArgs"] == {"transfer_no": "bdList"}


def test_only_a_stated_wish_is_a_literal_yes(definition):
    """The yes edges hold whole phrases. A bare yes word in them would make
    "achha" a yes whenever the decision model is not there to read it."""
    for hub in ("n_hub_context", "n_hub_interest"):
        label = next(edge["label"] for edge in definition["edges"] if edge["id"] == f"e_{hub}__yes")
        tokens = {token.casefold() for token in label.split("/")}
        assert not tokens & {"haan", "ji", "yes", "ok", "theek hai", "achha", "हाँ", "जी", "ठीक है", "अच्छा"}


def test_option_meanings_fit_the_limit(definition):
    for node in definition["nodes"]:
        for option in node["config"].get("answerOptions", []):
            assert len(option["meaning"]) <= 200, option["id"]


# ── the call, read by the word lists alone ──────────────────────────────────

@pytest.mark.parametrize("first", ["haan", "haan ji", "ji", "hello", "haan boliye", "theek hoon", "main theek hoon",
                                   "theek nahi hoon", "हाँ जी", "बोलिए", "ठीक हूँ", "kaun bol raha hai",
                                   "yes", "i am fine"])
def test_any_reply_to_the_greeting_moves_on_to_the_reason_and_transfers_nobody(graph, first):
    (turn,) = call(graph, first)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context"
    assert turn["reply"] == REASON and turn["off_script"] is True      # the assistant words the acknowledgement
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("first", ["mujhe doctor se baat karni hai", "haan ji mujhe doctor se baat karni hai",
                                   "हाँ जी ठीक हूँ, मुझे डॉक्टर से बात करनी है", "theek hoon, doctor se kara do baat",
                                   "yes, i would like to talk to the doctor"])
def test_a_wish_stated_at_the_greeting_is_transferred_at_once(graph, first):
    (turn,) = call(graph, first)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER and turn["handoff_queue"] == "pristyn_bd"


@pytest.mark.parametrize("first, ending", [("mujhe interest nahi hai", POLITE_END), ("nahi chahiye", POLITE_END),
                                           ("galat number hai", POLITE_END), ("nahi", POLITE_END),
                                           ("abhi busy hoon baad mein call karna", CALL_LATER),
                                           ("seene mein dard ho raha hai", EMERGENCY)])
def test_the_greeting_can_end_the_call(graph, first, ending):
    (turn,) = call(graph, first)
    assert turn["status"] == "done" and ending in turn["reply"]


@pytest.mark.parametrize("answer", ["haan", "haan ji", "ji", "ji haan", "bilkul", "हाँ", "जी हाँ", "yes",
                                    "haan chahiye", "theek hai karwa dijiye", "mujhe doctor se baat karni hai",
                                    "ऑपरेशन करवाना है"])
def test_a_yes_to_the_reason_is_transferred_with_no_further_question(graph, answer):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER and turn["handoff_queue"] == "pristyn_bd"


@pytest.mark.parametrize("answer", ["haan boliye", "hello", "hmm", "ji boliye", "बोलिए"])
def test_a_reaction_is_asked_again_and_never_transferred(graph, answer):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["reply"] == REASON
    assert "reaction_not_answer" in [row["action"] for row in turn["audit"]]


@pytest.mark.parametrize("answer", ["achha", "अच्छा", "theek hai", "kitna kharcha hoga?", "doctor kaun hoga?",
                                    "woh to dekhna padega ghar par poochh ke"])
def test_what_is_not_an_answer_goes_to_the_assistant_and_transfers_nobody(graph, answer):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["off_script"] is True
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer, ending", [("nahi", POLITE_END), ("nahi chahiye", POLITE_END),
                                            ("haan dekh raha tha par abhi nahi karwana", POLITE_END),
                                            ("abhi meeting mein hoon, shaam ko call karna", CALL_LATER),
                                            ("saans nahi aa rahi", EMERGENCY)])
def test_the_reason_can_end_the_call(graph, answer, ending):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "done" and ending in turn["reply"]


def test_two_replies_that_decide_nothing_close_without_pressure(graph):
    turns = call(graph, "theek hoon", "woh to dekhna padega", "pata nahi")
    assert turns[-1]["status"] == "done" and THINK_IT_OVER in turns[-1]["reply"]
    assert not any(turn.get("handoff_queue") for turn in turns)


# ── the intents ─────────────────────────────────────────────────────────────

def test_every_intent_enters_the_flow_and_one_alone_carries_the_bare_yes():
    assert all(item["route"] == f"workflow:{flow.WORKFLOW_ID}" for item in flow.INTENTS)
    assert len({item["name"] for item in flow.INTENTS}) == len({item["code"] for item in flow.INTENTS}) == 5
    bare_yes = [item["name"] for item in flow.INTENTS if {"haan", "ji"} & set(item["samples"])]
    assert bare_yes == ["Greeting reply"]
    assert not [item["name"] for item in flow.INTENTS if "city" in json.dumps(item).casefold()]
