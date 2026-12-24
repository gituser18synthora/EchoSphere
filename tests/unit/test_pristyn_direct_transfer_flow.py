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


def call(graph, *said, language="hi-IN", signal=None):
    """A whole call, turn by turn, read by the word lists alone, or with the
    label the decision model gave every turn (``signal``)."""
    state = {"current_node": None, "awaiting": None, "slots": {}, "node_retries": {}, "status": "collecting"}
    turns = []
    for text in said:
        state = asyncio.run(graph.ainvoke({
            "current_node": state["current_node"], "awaiting": state["awaiting"], "user_text": text,
            "language": language, "signal_override": signal, "signal_authoritative": True,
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


def test_the_builder_finds_nothing_wrong_with_the_flow(definition):
    """What Studio shows on the canvas: no error and no warning. Every step is
    joined to the start by a drawn connection; an answer option alone joins
    nothing in the builder's eyes ("Not connected to the start node")."""
    from backend.routers.workflows import validate_definition

    errors, issues = validate_definition(definition["nodes"], definition["edges"])
    assert errors == [] and issues == []


def test_every_answer_option_leads_where_a_drawn_connection_also_leads(definition):
    ids = {node["id"] for node in definition["nodes"]}
    for node in definition["nodes"]:
        drawn = {edge["to"] for edge in definition["edges"] if edge["from"] == node["id"]}
        for option in node["config"].get("answerOptions", []):
            assert option["to"] in ids and option["to"] in drawn, (node["id"], option["id"])


def test_the_words_of_someone_undecided_carry_no_yes_and_no_no():
    from shared.orchestration.workflow_engine import classify_user_signal

    for token in (flow.UNDECIDED_WORDS + "/" + flow.DETAILS_FIRST_WORDS).split("/"):
        assert classify_user_signal(token) is None, token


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


def test_every_connection_answers_only_the_labels_it_is_meant_for(definition):
    """An edge answers a label of the decision model when one of its words is
    read as that label by the runtime. "ilaaj" is read as a hardship, so a yes
    edge that held "ilaaj karwana" also answered a money worry: with no other
    word to go by, that caller would have been transferred."""
    from shared.orchestration.workflow_engine import classify_user_signal

    allowed = {
        "n_handover_bd": {"affirm", "agent_request"},
        "n_end_polite": {"refusal", "wrong_person"},
        "n_end_callback": {"callback"},
        "n_end_emergency": {"hardship"},
        "n_end_later": {"hardship"},
        "n_msg_answer": {"hardship"},
        "n_msg_ack": {"affirm", "question", "clarify", "complaint", "hardship"},
    }
    for edge in definition["edges"]:
        label = edge.get("label") or ""
        if not label or label == "else":
            continue
        answers = {classify_user_signal(token) for token in label.split("/")} - {None}
        assert answers <= allowed[edge["to"]], (edge["id"], answers)


def test_at_every_question_the_undecided_connection_comes_before_the_emergency_one(definition):
    for hub, first in (("n_hub_greeting", "unwell"), ("n_hub_context", "unsure"), ("n_hub_interest", "undecided")):
        order = [edge["id"] for edge in definition["edges"] if edge["from"] == hub]
        assert order.index(f"e_{hub}__{first}") < order.index(f"e_{hub}__emergency")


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


@pytest.mark.parametrize("first", ["theek nahi hoon, seene mein bahut tez dard ho raha hai saans nahi aa rahi",
                                   "theek nahi hoon, behosh ho raha hoon", "tabiyat kharab hai, chest pain ho raha hai",
                                   "bimar hoon, saans nahi aa rahi", "it is a medical emergency"])
def test_an_emergency_the_model_calls_a_hardship_never_hears_the_reason_for_the_call(graph, first):
    (turn,) = call(graph, first, signal="hardship")
    assert turn["status"] == "done" and EMERGENCY in turn["reply"]


@pytest.mark.parametrize("first", ["tabiyat theek nahi hai aaj", "bimar hoon thoda", "bukhar hai do din se",
                                   "paise nahi hain aajkal"])
def test_feeling_unwell_is_no_emergency_and_goes_on_to_the_acknowledgement(graph, first):
    (turn,) = call(graph, first, signal="hardship")
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["reply"] == REASON


@pytest.mark.parametrize("answer", ["paise nahi hain abhi", "abhi thodi tangi chal rahi hai", "naukri chali gayi hai"])
def test_a_hardship_at_the_reason_is_reassured_and_never_transferred(graph, answer):
    _, turn = call(graph, "theek hoon", answer, signal="hardship")
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_interest" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["papa ko saans nahi aa rahi, behosh ho rahe hain", "seene mein dard ho raha hai"])
def test_an_emergency_at_the_reason_closes_with_the_emergency_line(graph, answer):
    _, turn = call(graph, "theek hoon", answer, signal="hardship")
    assert turn["status"] == "done" and EMERGENCY in turn["reply"]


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


@pytest.mark.parametrize("answer", ["achha", "अच्छा", "theek hai", "kitna kharcha hoga?", "doctor kaun hoga?"])
def test_what_is_not_an_answer_goes_to_the_assistant_and_transfers_nobody(graph, answer):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["off_script"] is True
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["woh to dekhna padega ghar par poochh ke", "pata nahi, sochna padega",
                                    "पता नहीं", "pehle bataiye kya hai", "not sure"])
def test_someone_undecided_is_reassured_and_asked_the_short_question(graph, answer):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_interest"
    assert turn["reply"] == flow.INTEREST_HI and turn["off_script"] is True   # the assistant words the reassurance
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("then, status, said", [("haan ji", "handoff", TRANSFER), ("nahi chahiye", "done", POLITE_END),
                                                 ("abhi kuch keh nahi sakta", "done", THINK_IT_OVER),
                                                 ("pata nahi", "done", THINK_IT_OVER)])
def test_after_the_reassurance_a_yes_transfers_and_a_second_maybe_closes(graph, then, status, said):
    *_, turn = call(graph, "theek hoon", "sochna padega", then)
    assert turn["status"] == status and said in turn["reply"]


@pytest.mark.parametrize("answer, ending", [("nahi", POLITE_END), ("nahi chahiye", POLITE_END),
                                            ("haan dekh raha tha par abhi nahi karwana", POLITE_END),
                                            ("abhi meeting mein hoon, shaam ko call karna", CALL_LATER),
                                            ("saans nahi aa rahi", EMERGENCY)])
def test_the_reason_can_end_the_call(graph, answer, ending):
    _, turn = call(graph, "theek hoon", answer)
    assert turn["status"] == "done" and ending in turn["reply"]


def test_two_replies_that_decide_nothing_close_without_pressure(graph):
    turns = call(graph, "theek hoon", "achha", "accha ji")
    assert turns[-1]["status"] == "done" and THINK_IT_OVER in turns[-1]["reply"]
    assert not any(turn.get("handoff_queue") for turn in turns)


# ── the intents ─────────────────────────────────────────────────────────────

def test_every_intent_enters_the_flow_and_one_alone_carries_the_bare_yes():
    assert all(item["route"] == f"workflow:{flow.WORKFLOW_ID}" for item in flow.INTENTS)
    assert len({item["name"] for item in flow.INTENTS}) == len({item["code"] for item in flow.INTENTS}) == 5
    bare_yes = [item["name"] for item in flow.INTENTS if {"haan", "ji"} & set(item["samples"])]
    assert bare_yes == ["Greeting reply"]
    assert not [item["name"] for item in flow.INTENTS if "city" in json.dumps(item).casefold()]
    # The intents archived from the old flow keep their names; a new intent of
    # the same name is refused by the bot (HTTP 409).
    assert not {item["name"] for item in flow.INTENTS} & {
        "Lead enquiry confirm", "Not interested", "City reply", "Treatment enquiry", "Interested"}
