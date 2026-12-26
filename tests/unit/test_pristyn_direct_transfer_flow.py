"""The direct-transfer flow of the cloned LOCAL Pristyn bot
(``pristyn/direct_transfer_clone/flow_config.py``), walked on the workflow
engine with no model: the structure, and what the word lists alone decide
when the decision model gives no answer.

Opening line (asks nothing) -> reason for the call -> transfer or close. No
city step. A first reply only says the patient is on the line, whatever its
words; a question about the clinic, the doctor or a place is answered and
followed by an offer to connect, never by a transfer.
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
REASON = "जी, [contextLine]"            # the dialer's sentence, spoken word for word
REASON_AFTER_A_REACTION = "[contextLine]"
REASON_AFTER_WHO = "जी, मैं Pristyn Care से बोल रहा हूँ। [contextLine]"
SHORT_QUESTION = "तो क्या आप डॉक्टर से फ्री कंसल्टेशन के लिए बात करना चाहेंगे?"
OFFER = "मैं आपको क्लिनिक टीम से कनेक्ट कर देता हूँ, ठीक है?"
TRANSFER = "आपको आपके nearest क्लिनिक से अभी जोड़ रहा हूँ, कृपया लाइन पर बने रहिए।"
POLITE_END = "जी, कोई बात नहीं। आपके समय के लिए धन्यवाद!"
CALL_LATER = "बाद में कॉल कर लेंगे"
THINK_IT_OVER = "आराम से सोच लीजिए"
CONFIRM = "जी, तो क्या मैं आपकी डॉक्टर से बात करवा दूँ?"
# What the voice runtime knows about a turn's audio (voice_runtime/consent_evidence.py).
HEARD = {"heard": True, "voice": True, "reopened": False, "decided": False, "confidence": None}
READ_BY_THE_MODEL = {**HEARD, "decided": True, "confidence": 0.95}
EMERGENCY = "नज़दीकी अस्पताल"
FEMININE = re.compile(r"रही हूँ|रही हूं|सकती हूँ|करूँगी|rahi hoon|rahi hun|sakti h|karungi", re.I)
HUBS = ("n_hub_context", "n_hub_context_ack", "n_hub_context_who", "n_hub_interest", "n_hub_connect")
END_LINES = (POLITE_END, "जी, ठीक है। हम आपको बाद में कॉल कर लेंगे, धन्यवाद!", "जी बिल्कुल, आप आराम से सोच लीजिए। धन्यवाद!")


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


def call(graph, *said, language="hi-IN", signal=None, evidence=HEARD, option=None):
    """A whole call, turn by turn, read by the word lists alone, or with the
    label (``signal``) and answer option (``option``) the decision model gave
    every turn. ``evidence``: what the voice runtime reports about the audio
    of every turn; by default each question was heard before its answer."""
    state = {"current_node": None, "awaiting": None, "slots": {}, "node_retries": {}, "status": "collecting"}
    turns = []
    for text in said:
        state = asyncio.run(graph.ainvoke({
            "current_node": state["current_node"], "awaiting": state["awaiting"], "user_text": text,
            "language": language, "signal_override": signal, "signal_authoritative": True,
            "consent_evidence": dict(evidence) if evidence else None, "option_override": option,
            "slots": dict(state["slots"]), "context_values": {}, "status": state["status"],
            "node_retries": dict(state["node_retries"]), "audit": [],
        }, {"configurable": {"thread_id": f"direct-{next(_SERIAL)}"}}))
        turns.append(state)
    return turns


def _node(definition, node_id):
    return next(node for node in definition["nodes"] if node["id"] == node_id)


# ── the opening and the prompt ──────────────────────────────────────────────

def test_the_greeting_is_the_owners_opening_line_and_asks_nothing():
    assert flow.GREETING["hi-IN"] == "Hello, main Pristyn Care se bol raha hoon."
    for text in flow.GREETING.values():
        assert "contextLine" not in text and "{" not in text and "[" not in text
    assert "?" not in flow.GREETING["hi-IN"]


def test_the_authored_lines_keep_one_gender_and_the_prompt_follows_the_voice(definition):
    """Every line a step speaks and the greeting are authored in the masculine;
    the runtime puts them in the gender of the bot's voice. The prompt must
    not fix a gender of its own: the owner changed the clone to a woman's
    voice on 2026-12-24 and a prompt that said "male, always masculine" made
    the assistant's own replies masculine in that voice in 3 of 30 runs. (The
    words a patient may say, on the connections, are of either gender.)"""
    authored = json.dumps([node["config"] for node in definition["nodes"]], ensure_ascii=False)
    authored += " ".join(flow.GREETING.values())
    assert not FEMININE.search(authored)
    prompt = flow.SYSTEM_PROMPT
    assert "follow the gender of the voice" in prompt
    assert "male voice executive" not in prompt and "Always masculine" not in prompt


def test_the_prompt_leaves_the_flows_lines_to_the_flow():
    prompt = flow.SYSTEM_PROMPT
    assert "{{" not in prompt                        # the placeholder was filled
    assert "Never say you are connecting or transferring" in prompt
    assert "A place they mention is not a yes" in prompt
    assert len(prompt) < 16000


def test_the_prompt_never_teaches_the_line_the_owner_objected_to():
    """Each of these is named in the prompt once, as a line never to say."""
    prompt = flow.SYSTEM_PROMPT
    for line in ("thoda aur bataiye ki aapko kya chahiye", "aap kis baat ke baare mein pooch rahe hain"):
        assert prompt.count(line) == 1 and f'never "{line}"' in prompt.replace("Never say", "never")
    for variant in ("Sorry, ek baar phir se bataiyega?", "Ji, aapki baat theek se sunai nahi di.",
                    "Ji, kya keh rahe the aap?", "Sorry, thoda detail mein bataiyega?"):
        assert variant in prompt


def test_the_reply_before_the_flow_has_started_is_the_one_that_was_tested():
    assert flow.BEFORE_FLOW_MODE == "bridge"
    assert "aapki enquiry ke baare mein baat karni thi" in flow.SYSTEM_PROMPT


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


def test_option_meanings_fit_the_limit(definition):
    for node in definition["nodes"]:
        for option in node["config"].get("answerOptions", []):
            assert len(option["meaning"]) <= 200, (node["id"], option["id"])


def test_the_words_of_someone_undecided_carry_no_yes_and_no_no():
    from shared.orchestration.workflow_engine import classify_user_signal

    for token in (flow.UNDECIDED_WORDS + "/" + flow.DETAILS_FIRST_WORDS).split("/"):
        assert classify_user_signal(token) is None, token


def test_the_reason_for_the_call_is_the_dialers_sentence(definition):
    for hub, line in (("n_hub_context", REASON), ("n_hub_context_ack", REASON_AFTER_A_REACTION),
                      ("n_hub_context_who", REASON_AFTER_WHO)):
        config = _node(definition, hub)["config"]
        assert config["prompt"] == line and config["responseMode"] == "fixed"
        assert config["prompt"].count("[contextLine]") == 1


def test_asked_again_the_reason_is_only_the_short_question(definition):
    """A hub that speaks its own line first asks only the short question when
    it has to ask again. The hub after the assistant's reaction cannot have
    one: the runtime would then speak the short question in place of the
    reason, and the patient would never hear why they were called."""
    for hub in ("n_hub_context", "n_hub_context_who"):
        config = _node(definition, hub)["config"]
        assert config["resumePrompt"] == SHORT_QUESTION == flow.INTEREST_HI
        assert config["resumePromptByLanguage"]["hi"] == SHORT_QUESTION
    for hub in ("n_hub_context_ack", "n_hub_interest", "n_hub_connect"):
        assert "resumePrompt" not in _node(definition, hub)["config"]
    reached_after_the_assistant = {edge["to"] for edge in definition["edges"]
                                   if _node(definition, edge["from"])["config"].get("respondFromContext")}
    assert reached_after_the_assistant == {"n_hub_context_ack", "n_hub_interest", "n_hub_connect"}


def test_the_opening_step_reads_every_first_reply_as_an_answer(definition):
    config = _node(definition, "n_hub_greeting")["config"]
    assert config["answersOpening"] is True and config["elseIsAnswer"] is True
    # "who is this?" as the first reply enters the flow too (the runtime reads
    # this only from a flow that says so), and this hub's edges read it.
    assert config["answersOpeningQuestions"] is True
    assert "answerOptions" not in config
    other = next(edge for edge in definition["edges"] if edge["id"] == "e_n_hub_greeting__else")
    assert other["to"] == "n_hub_context"


def test_the_transfer_line_is_the_owners_and_one_step_speaks_it(definition):
    """Wording of 2026-12-24: "nearest" in place of "शहर के". The transfer
    itself is the one the bot already had."""
    config = _node(definition, "n_handover_bd")["config"]
    assert config["text"] == TRANSFER == config["textByLanguage"]["hi"]
    assert "nearest clinic" in config["textByLanguage"]["en"]
    assert config["queue"] == "pristyn_bd" and config["contextArgs"] == {"transfer_no": "bdList"}
    assert [node["id"] for node in definition["nodes"] if node["kind"] == "handover"] == ["n_handover_bd"]
    assert "शहर के क्लिनिक" not in json.dumps(definition, ensure_ascii=False) + flow.SYSTEM_PROMPT


def test_only_a_stated_wish_is_a_literal_yes(definition):
    """The yes edges hold whole phrases. A bare yes word in them would make
    "achha" a yes whenever the decision model is not there to read it."""
    for hub in HUBS:
        label = next(edge["label"] for edge in definition["edges"] if edge["id"] == f"e_{hub}__yes")
        tokens = {token.casefold() for token in label.split("/")}
        assert not tokens & {"haan", "ji", "yes", "ok", "theek hai", "achha", "हाँ", "जी", "ठीक है", "अच्छा"}


def test_every_connection_answers_only_the_labels_it_is_meant_for(definition):
    """An edge answers a label of the decision model when one of its words is
    read as that label by the runtime. "ilaaj" is read as a hardship, so a yes
    edge that held "ilaaj karwana" also answered a money worry: with no other
    word to go by, that caller would have been transferred. The runtime also
    reads "hospital" as a hardship, which is why the clinic edge may answer it."""
    from shared.orchestration.workflow_engine import classify_user_signal

    allowed = {
        "n_handover_bd": {"affirm", "agent_request"},
        "n_end_polite": {"refusal", "wrong_person"},
        "n_end_callback": {"callback"},
        "n_end_emergency": {"hardship"},
        "n_end_later": {"hardship"},
        "n_msg_answer": {"hardship"},
        "n_msg_clinic": {"question", "hardship"},
        "n_msg_ack": {"question", "complaint", "hardship"},
        # ... and a request for a person in reply to the opening line: it
        # hears the reason for the call first, like every other first reply.
        "n_hub_context": {"affirm", "clarify", "agent_request"},
        "n_hub_context_who": {"question"},
        "n_hub_interest": {"affirm", "clarify"},
    }
    for edge in definition["edges"]:
        label = edge.get("label") or ""
        if not label or label == "else":
            continue
        answers = {classify_user_signal(token) for token in label.split("/")} - {None}
        assert answers <= allowed[edge["to"]], (edge["id"], answers)


def test_at_every_question_the_gentler_connection_comes_before_the_emergency_one(definition):
    for hub, first in (("n_hub_greeting", "talk"), ("n_hub_context", "unsure"), ("n_hub_context_ack", "unsure"),
                       ("n_hub_context_who", "unsure"), ("n_hub_interest", "undecided"),
                       ("n_hub_connect", "undecided")):
        order = [edge["id"] for edge in definition["edges"] if edge["from"] == hub]
        assert order.index(f"e_{hub}__{first}") < order.index(f"e_{hub}__emergency")


def test_a_question_about_the_clinic_never_leads_straight_to_the_transfer(definition):
    for hub in HUBS:
        edge = next(edge for edge in definition["edges"] if edge["id"] == f"e_{hub}__clinic")
        assert edge["to"] == "n_msg_clinic"
        option = next(o for o in _node(definition, hub)["config"]["answerOptions"] if o["id"] == "asks_clinic")
        assert option["to"] == "n_msg_clinic" and "signal" not in option
    assert [edge["to"] for edge in definition["edges"] if edge["from"] == "n_msg_clinic"] == ["n_hub_connect"]
    assert _node(definition, "n_hub_connect")["config"]["prompt"] == OFFER


# ── the first reply, read by the word lists alone ───────────────────────────

@pytest.mark.parametrize("first", ["haan", "haan ji", "ji", "hello", "haan boliye", "haan bolo", "theek hoon",
                                   "main theek hoon", "हाँ जी", "हाँ जी, बताइए।", "बोलिए", "ठीक हूँ", "yes",
                                   "i am fine", "kya bola"])
def test_a_first_reply_hears_the_reason_at_once_and_is_never_a_yes(graph, first):
    (turn,) = call(graph, first)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context"
    assert turn["reply"] == REASON and turn["off_script"] is False        # no model call before the reason
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("first", ["करवा।", "करवा", "अं", "hmm", "चाय", "वो मतलब", "xyz"])
def test_a_first_reply_nobody_can_read_hears_the_reason_too(graph, first):
    """cv_0b3b82a1da5a: "हाँ जी, बताइए" reached the bot as "करवा।" and was met
    with a request to explain what the patient wanted."""
    (turn,) = call(graph, first)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["reply"] == REASON
    assert "else_answer" in [row["action"] for row in turn["audit"]] and not turn.get("handoff_queue")


@pytest.mark.parametrize("first", ["kaun bol raha hai", "कौन बोल रहा है?", "कहाँ से बोल रहे हो?",
                                   "kahan se call aaya hai", "kisliye phone kiya", "aap kaun", "kaun?",
                                   "who is this"])
@pytest.mark.parametrize("signal", [None, "question"])
def test_who_is_calling_is_answered_with_the_reason_in_one_fixed_line(graph, first, signal):
    """cv_19ce137c9930, when the reply reaches the flow."""
    (turn,) = call(graph, first, signal=signal)
    assert turn["awaiting"] == "n_hub_context_who" and turn["reply"] == REASON_AFTER_WHO
    assert turn["off_script"] is False and not turn.get("handoff_queue")


@pytest.mark.parametrize("first, signal", [("to main kya karun?", "question"), ("तो मैं क्या करूँ?", "question"),
                                           ("kyun?", "question"), ("मुझे क्या करना है?", "question"),
                                           ("consultation free hai kya", "question"), ("kis cheez ka call hai", None)])
def test_a_question_that_the_reason_answers_gets_the_fixed_line_and_nothing_generated(graph, first, signal):
    """cv_3f7b07a1af43: "तो मैं क्या करूँ?" went to the assistant, which said
    the reason, and the flow then read the reason again. Such a question now
    takes the fixed who-and-why line: the reason is heard once."""
    (turn,) = call(graph, first, signal=signal)
    assert turn["awaiting"] == "n_hub_context_who" and turn["reply"] == REASON_AFTER_WHO
    assert turn["off_script"] is False


@pytest.mark.parametrize("first", ["to main kya karun", "तो मैं क्या करूँ", "kya chahiye aapko", "haan to"])
def test_the_same_words_without_a_label_get_the_plain_reason_line(graph, first):
    (turn,) = call(graph, first, signal=None)
    assert turn["awaiting"] in ("n_hub_context", "n_hub_context_who") and turn["off_script"] is False


@pytest.mark.parametrize("first, signal", [("clinic kahan hai", "question"), ("aap robot ho kya?", "question"),
                                           ("aapka naam kya hai?", "question"),
                                           ("aap kaise hain", "question"), ("मैं ठीक हूँ, आप कैसे हैं?", "question"),
                                           ("baar baar call kyun karte ho", "complaint"),
                                           ("tabiyat theek nahi hai aaj", "hardship"), ("bimar hoon thoda", "hardship"),
                                           ("paise nahi hain aajkal", "hardship")])
def test_a_first_reply_that_needs_an_answer_gets_one_before_the_reason(graph, first, signal):
    (turn,) = call(graph, first, signal=signal)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context_ack"
    assert turn["reply"] == REASON_AFTER_A_REACTION and turn["off_script"] is True   # the assistant words it
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("first", ["mujhe doctor se baat karni hai", "haan ji mujhe doctor se baat karni hai",
                                   "हाँ जी ठीक हूँ, मुझे डॉक्टर से बात करनी है", "theek hoon, doctor se kara do baat",
                                   "yes, i would like to talk to the doctor"])
def test_a_wish_stated_at_the_greeting_hears_the_reason_and_its_question_first(graph, first):
    """Nothing has been offered yet. On the production calls of 2026-12-25,
    34 of the 49 transfers straight from the first reply were wrong, 1 right."""
    (turn,) = call(graph, first, evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["reply"] == REASON
    assert not turn.get("handoff_queue")
    assert not [edge for edge in flow.workflow()["edges"]
                if edge["from"] == "n_hub_greeting" and edge["to"] == "n_handover_bd"]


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


# ── at the reason for the call ──────────────────────────────────────────────

@pytest.mark.parametrize("answer", ["haan", "haan ji", "ji", "ji haan", "bilkul", "हाँ", "जी हाँ", "yes"])
def test_a_plain_yes_to_the_reason_is_transferred_with_no_further_question(graph, answer):
    """Also when the decision model gave no answer: the word lists alone read it."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER and turn["handoff_queue"] == "pristyn_bd"


# The wish alone, in the patient's own words ...
WISHES = ["haan chahiye", "mujhe doctor se baat karni hai", "करवा दो कॉल।", "ऑपरेशन करवाना है",
          "haan theek hai baat karwa do, doctor kaun hoga?",
          # ... and in the forms of the 25 and 26 Dec production calls that no label covered
          "बात करो।", "बात कराएँ।", "जोड़िए।", "हाँ मैम लेना चाह रहे हैं।", "बात करें जोड़िए।"]
# ... and a yes word beside the wish, with nothing else said.
YES_AND_WISH = ["theek hai karwa dijiye", "जी। कराइए।", "हाँ, बात करना चाहेंगे।", "हाँ करवाइए मैडम।",
                "हाँ, बात करेंगे।", "जी बात करना चाहूँगा", "हाँ, ठीक है, चाहेंगे।", "Okay, karva do",
                "ठीक है। करवाइए।", "जी जी, कराएँगी।", "हाँ करवाएँगे"]


@pytest.mark.parametrize("answer", WISHES + YES_AND_WISH)
def test_a_wish_in_the_patients_own_words_is_transferred_when_the_model_reads_it_so(graph, answer):
    _, turn = call(graph, "haan bolo", answer, evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER and turn["handoff_queue"] == "pristyn_bd"


@pytest.mark.parametrize("answer", WISHES)
def test_the_same_words_with_no_model_reading_get_the_one_short_question(graph, answer):
    """Words from a list are not consent by themselves."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM


@pytest.mark.parametrize("answer", YES_AND_WISH)
def test_a_yes_beside_the_wish_is_consent_also_when_the_model_gave_no_answer(graph, answer):
    """Two readings of the words agree (a yes word, and the wish as the flow's
    author listed it) and nothing else was said: a model that failed or ran
    out of time takes nothing away from that (2026-12-26)."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["yes_and_request"]


@pytest.mark.parametrize("answer", ["हाँ करवाइए, लेकिन अभी नहीं", "नहीं, करवा दीजिए बाद में", "हाँ करवाइए?",
                                    "जी कराइए, कितना खर्चा होगा"])
def test_a_yes_beside_the_wish_with_anything_else_said_is_not_that(graph, answer):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] != "handoff" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["नहीं कराएँगे", "बाद में कराएँगे", "हाँ, बाद में कराएँगे", "कहीं और कराएँगे",
                                    "सोच के कराएँगे"])
def test_will_get_it_done_with_a_no_a_later_or_an_elsewhere_transfers_nobody(graph, answer):
    """"कराएँगे" is the wish only beside a yes, or when the decision reads it so."""
    for said in (("haan bolo", answer), ("haan bolo", "theek hai", answer)):
        turn = call(graph, *said)[-1]
        assert turn["status"] != "handoff" and not turn.get("handoff_queue")


# ── "okay" ──────────────────────────────────────────────────────────────────

OKAY = ["Okay.", "ओके।", "ठीक है।", "ठीक।", "theek hai", "ok"]


@pytest.mark.parametrize("answer", OKAY)
@pytest.mark.parametrize("option", ["interested", None])
def test_okay_to_the_question_is_a_yes_when_the_decision_reads_it_as_agreement(graph, answer, option):
    """Verified 2026-12-26. On 25 Dec three calls lost an "Okay": the decision
    had named no option for it and the question was repeated. The label
    "agrees" is now enough (26 Dec: 12 such turns, none repeated)."""
    _, turn = call(graph, "haan bolo", answer, signal="affirm", evidence=READ_BY_THE_MODEL, option=option)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["plain_yes"]


@pytest.mark.parametrize("answer", OKAY)
def test_okay_the_decision_reads_as_undecided_is_answered_and_asked_and_transfers_nobody(graph, answer):
    """"ठीक है" can also say how the patient feels: the decision's reading stands."""
    _, turn = call(graph, "haan bolo", answer, evidence={**READ_BY_THE_MODEL, "confidence": 0.72},
                   option="asks_or_unsure")
    assert turn["awaiting"] == "n_hub_interest" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", OKAY)
def test_okay_to_the_confirming_question_is_a_yes_with_or_without_the_model(graph, answer):
    for kwargs in ({}, {"signal": "affirm", "evidence": READ_BY_THE_MODEL, "option": "interested"}):
        *_, turn = call(graph, "haan bolo", "mujhe doctor se baat karni hai", answer, **kwargs) if not kwargs else call(
            graph, "haan bolo", "करवा। हाँ।", answer, **kwargs)
        assert turn["status"] == "handoff" and turn["reply"] == TRANSFER


# ── when no decision read the turn (the model failed or ran out of time) ────

@pytest.mark.parametrize("answer", ["theek hai", "ठीक है।", "जी, डॉक्टर।", "करवा। हाँ। जी।", "हो हो, ठीक है।",
                                    "हाँ जी, बात कर रहे हैं।", "हाँ, हिंदी में।"])
def test_a_reply_that_agrees_to_something_gets_the_short_question_when_nothing_read_it(graph, answer):
    """PRODUCTION 2026-12-25: with the decision model failing, "ठीक है।" and
    "जी, डॉक्टर।" ended in a goodbye and "करवा। हाँ। जी।" in the error line.
    Something in such a reply agrees. It is not consent ("ठीक है" may say how
    the patient feels), and it is not nothing: the one short question."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["leaning_yes"]


@pytest.mark.parametrize("answer", ["हाँ बोलिए", "haan bolo", "अच्छा जी", "achha", "हाँ, किस बारे में?", "नहीं जी",
                                    "हाँ, बाद में"])
def test_a_reply_that_agrees_to_nothing_is_not_confirmed(graph, answer):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["awaiting"] != "n_hub_confirm" and not turn.get("handoff_queue")


HELLO_AND_YES = ["हेलो। हाँ।", "हलो। हाँ।", "Hello haan ji", "हाँ। हेलो।", "हाँ, हेलो", "जी मैम। Hello"]


@pytest.mark.parametrize("answer", HELLO_AND_YES)
@pytest.mark.parametrize("evidence, option", [(HEARD, None), (READ_BY_THE_MODEL, "interested")])
def test_a_hello_with_a_yes_to_a_question_that_was_heard_gets_the_short_question(graph, answer, evidence, option):
    """PRODUCTION 2026-12-25 (10 calls): read as a contact check, the whole
    question was asked again. The yes is worth the one short question, in
    either order: "हाँ।", no reply within a second, "हेलो।" is one turn too."""
    _, turn = call(graph, "haan bolo", answer, evidence=evidence, option=option)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", HELLO_AND_YES)
def test_a_hello_with_a_yes_before_the_question_was_heard_hears_the_question(graph, answer):
    """Picking up the phone sounds the same. What the caller is missing is
    the question, not a request to confirm an offer they never heard."""
    _, turn = call(graph, "haan bolo", answer, evidence={**HEARD, "heard": False})
    assert turn["awaiting"] == "n_hub_context" and turn["reply"] == SHORT_QUESTION
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["हेलो, हाँ बोलिए", "हेलो? हाँ", "hello", "हाँ हेलो?", "हेलो हेलो"])
def test_a_contact_check_that_asks_to_be_spoken_to_hears_the_question_again(graph, answer):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["awaiting"] == "n_hub_context" and turn["reply"] == SHORT_QUESTION
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", HELLO_AND_YES)
def test_a_hello_with_a_yes_to_the_confirming_question_is_the_yes(graph, answer):
    """The caller has been asked twice by now (cv ...66d4080e440d: "जी मैम।
    Hello" to the confirming question was answered with that question again)."""
    *_, turn = call(graph, "haan bolo", "mujhe doctor se baat karni hai", answer)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["plain_yes"]


@pytest.mark.parametrize("answer", HELLO_AND_YES)
def test_a_hello_with_a_yes_over_the_confirming_question_transfers_nobody(graph, answer):
    first = call(graph, "haan bolo", "mujhe doctor se baat karni hai")[-1]
    assert first["awaiting"] == "n_hub_confirm"
    turn = asyncio.run(graph.ainvoke({
        "current_node": first["current_node"], "awaiting": first["awaiting"], "user_text": answer,
        "language": "hi-IN", "signal_override": None, "signal_authoritative": True,
        "consent_evidence": {**HEARD, "heard": False}, "option_override": None,
        "slots": dict(first["slots"]), "context_values": {}, "status": first["status"],
        "node_retries": dict(first["node_retries"]), "audit": [],
    }, {"configurable": {"thread_id": f"direct-{next(_SERIAL)}"}}))
    assert turn["status"] != "handoff" and not turn.get("handoff_queue")
    assert turn["awaiting"] == "n_hub_confirm"


@pytest.mark.parametrize("answer", ["हलो। जी, डॉक्टर।", "जी, डॉक्टर।"])
def test_a_leaning_reply_behind_a_hello_gets_the_short_question_when_no_decision_read_it(graph, answer):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM


@pytest.mark.parametrize("answer", ["बात कराएँ।", "कर दो।", "जोड़िए।", "karwa dijiye"])
def test_the_request_alone_to_the_confirming_question_needs_no_model(graph, answer):
    """A model that failed takes nothing from a caller who asked twice
    (reason ``request_to_confirm``)."""
    *_, turn = call(graph, "haan bolo", "theek hai", answer)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["request_to_confirm"]


@pytest.mark.parametrize("answer", ["मत करो", "व्हाट्सएप करो", "बाद में कर दो", "कर दो क्या?"])
def test_the_request_with_anything_else_to_the_confirming_question_transfers_nobody_without_the_model(graph, answer):
    *_, turn = call(graph, "haan bolo", "theek hai", answer)
    assert turn["status"] != "handoff" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["haan boliye", "hello", "hmm", "ji boliye", "बोलिए"])
def test_a_reaction_hears_only_the_short_question_again(graph, answer):
    """The reason for the call is not read out a second time."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context"
    assert turn["reply"] == SHORT_QUESTION and "reaction_not_answer" in [row["action"] for row in turn["audit"]]


@pytest.mark.parametrize("answer", ["करवा।", "करवा", "achha", "अच्छा", "kitna kharcha hoga?"])
def test_what_is_not_an_answer_goes_to_the_assistant_and_transfers_nobody(graph, answer):
    """A single stray word ("करवा", heard twice in the test calls where the
    patient said something else) is never a yes."""
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_context" and turn["off_script"] is True
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["clinic kahan hai?", "क्लिनिक कहाँ है?", "कहाँ पे है क्लिनिक आपका?",
                                    "हॉस्पिटल कहाँ है?", "kaun se doctor hain", "कौन से डॉक्टर हैं?",
                                    "करवा। कौन सा डॉक्टर?", "main Bhagalpur se bol raha hoon",
                                    "मैं भागलपुर से बोल रहा हूँ"])
@pytest.mark.parametrize("signal", [None, "question", "hardship"])
def test_a_clinic_doctor_or_place_reply_is_answered_and_offered_a_connection(graph, answer, signal):
    """cv_7afbb89879f3: "करवा। कौन सा डॉक्टर?" was transferred with no answer.
    A question, or a place alone, is not consent."""
    _, turn = call(graph, "haan bolo", answer, signal=signal)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_connect"
    assert turn["reply"] == OFFER and turn["off_script"] is True and not turn.get("handoff_queue")


@pytest.mark.parametrize("then, status, said", [("haan", "handoff", TRANSFER), ("haan ji", "handoff", TRANSFER),
                                                 ("haan kar dijiye", "handoff", TRANSFER),
                                                 ("nahi rehne do", "done", POLITE_END),
                                                 ("nahi chahiye", "done", POLITE_END),
                                                 ("sochna padega", "done", THINK_IT_OVER)])
def test_after_the_offer_to_connect_the_patient_decides(graph, then, status, said):
    read = {"evidence": READ_BY_THE_MODEL, "option": "interested"} if status == "handoff" else {}
    *_, turn = call(graph, "haan bolo", "clinic kahan hai?", then, **read)
    assert turn["status"] == status and said in turn["reply"]


@pytest.mark.parametrize("then", ["main Patna mein hoon", "pehle bataiye kharcha", "doctor kaun hai"])
def test_after_the_offer_a_place_or_another_question_still_transfers_nobody(graph, then):
    *_, turn = call(graph, "haan bolo", "clinic kahan hai?", then)
    assert turn["status"] == "collecting" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["paise nahi hain abhi", "abhi thodi tangi chal rahi hai", "naukri chali gayi hai"])
def test_a_hardship_at_the_reason_is_reassured_and_never_transferred(graph, answer):
    _, turn = call(graph, "haan bolo", answer, signal="hardship")
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_interest" and not turn.get("handoff_queue")


@pytest.mark.parametrize("answer", ["papa ko saans nahi aa rahi, behosh ho rahe hain", "seene mein dard ho raha hai"])
def test_an_emergency_at_the_reason_closes_with_the_emergency_line(graph, answer):
    _, turn = call(graph, "haan bolo", answer, signal="hardship")
    assert turn["status"] == "done" and EMERGENCY in turn["reply"]


@pytest.mark.parametrize("answer", ["woh to dekhna padega ghar par poochh ke", "pata nahi, sochna padega",
                                    "पता नहीं", "pehle bataiye kya hai", "not sure"])
def test_someone_undecided_is_reassured_and_asked_the_short_question(graph, answer):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "collecting" and turn["awaiting"] == "n_hub_interest"
    assert turn["reply"] == SHORT_QUESTION and turn["off_script"] is True   # the assistant words the reassurance
    assert not turn.get("handoff_queue")


@pytest.mark.parametrize("then, status, said", [("haan ji", "handoff", TRANSFER), ("nahi chahiye", "done", POLITE_END),
                                                 ("abhi kuch keh nahi sakta", "done", THINK_IT_OVER),
                                                 ("pata nahi", "done", THINK_IT_OVER)])
def test_after_the_reassurance_a_yes_transfers_and_a_second_maybe_closes(graph, then, status, said):
    *_, turn = call(graph, "haan bolo", "sochna padega", then)
    assert turn["status"] == status and said in turn["reply"]


@pytest.mark.parametrize("answer, ending", [("nahi", POLITE_END), ("nahi chahiye", POLITE_END),
                                            ("haan dekh raha tha par abhi nahi karwana", POLITE_END),
                                            ("abhi meeting mein hoon, shaam ko call karna", CALL_LATER),
                                            ("saans nahi aa rahi", EMERGENCY)])
def test_the_reason_can_end_the_call(graph, answer, ending):
    _, turn = call(graph, "haan bolo", answer)
    assert turn["status"] == "done" and ending in turn["reply"]


def test_two_replies_that_decide_nothing_close_without_pressure(graph):
    turns = call(graph, "haan bolo", "achha", "accha ji")
    assert turns[-1]["status"] == "done" and THINK_IT_OVER in turns[-1]["reply"]
    assert not any(turn.get("handoff_queue") for turn in turns)


# ── after "who is calling" and after the assistant's reaction ───────────────

@pytest.mark.parametrize("then, status, said", [("haan", "handoff", TRANSFER), ("nahi chahiye", "done", POLITE_END)])
@pytest.mark.parametrize("first", ["kaun bol raha hai", "aap kaise hain"])
def test_the_other_two_ways_into_the_reason_decide_the_same(graph, first, then, status, said):
    *_, turn = call(graph, first, then)
    assert turn["status"] == status and said in turn["reply"]


def test_after_who_is_calling_a_reaction_hears_only_the_short_question(graph):
    _, turn = call(graph, "kaun bol raha hai", "hmm")
    assert turn["awaiting"] == "n_hub_context_who" and turn["reply"] == SHORT_QUESTION


@pytest.mark.parametrize("then", ["achha", "अच्छा", "accha"])
def test_after_the_assistants_reaction_an_achha_goes_on_to_the_short_question(graph, then):
    """This hub can only ask again with the whole reason; an "achha" moves on
    to the short question instead. (The engine itself asks again on "hmm" or
    "boliye", with the whole line: the one known repeat that is left.)"""
    first, turn = call(graph, "aap kaise hain", then)
    assert first["awaiting"] == "n_hub_context_ack"
    assert turn["awaiting"] == "n_hub_interest" and turn["reply"] == SHORT_QUESTION
    assert not turn.get("handoff_queue")


# ── the intents ─────────────────────────────────────────────────────────────

def test_every_intent_enters_the_flow_and_one_alone_carries_the_bare_yes():
    assert all(item["route"] == f"workflow:{flow.WORKFLOW_ID}" for item in flow.INTENTS)
    names = {item["name"] for item in flow.INTENTS}
    assert len(names) == len({item["code"] for item in flow.INTENTS}) == 7
    assert {"Medical emergency now", "Asks to say it again"} <= names
    bare_yes = [item["name"] for item in flow.INTENTS if {"haan", "ji"} & set(item["samples"])]
    assert bare_yes == ["Greeting reply"]
    # The intents archived from the old flow keep their names; a new intent of
    # the same name is refused by the bot (HTTP 409).
    assert not names & {"Lead enquiry confirm", "Not interested", "City reply", "Treatment enquiry", "Interested"}


def test_an_unreadable_first_reply_is_never_met_with_the_runtimes_fixed_line():
    """With "clarify" the runtime answers a first reply it cannot place with
    "... thoda aur bataiye ki aapko kya chahiye?"."""
    opening = next(item for item in flow.INTENTS if item["name"] == "Greeting reply")
    assert opening["fallback_behavior"] == "llm" and opening["confidence_threshold"] <= 0.25
    assert not [item["name"] for item in flow.INTENTS if item["fallback_behavior"] == "clarify"]


# ── consent before the transfer, and closings that end the call (2026-12-26) ─

def test_the_flow_declares_the_consent_rule_and_final_closings(definition):
    from shared.orchestration.workflow_engine import _consent_declarations

    declared = _consent_declarations({"id": "wf", "version": 1, **definition})
    assert declared["consentGate"] is True
    words = declared["closeFinal"]["requestWords"]
    assert "डॉक्टर से बात करनी" in words and "connect kar dijiye" in words
    # Never a bare yes, and never the stray word speech recognition invents.
    assert not {"haan", "हाँ", "ji", "करवा", "करा", "theek hai"} & set(words)
    assert _node(definition, "n_start")["config"] == {"finalClose": True}
    assert _node(definition, "n_handover_bd")["config"]["consent"] == {
        "confirm": "n_hub_confirm", "question": "n_msg_answer", "unconfirmed": "n_end_later"}
    assert _node(definition, "n_hub_confirm")["config"]["prompt"] == CONFIRM


def test_the_closing_lines_are_one_short_acknowledgement(definition):
    lines = [_node(definition, node)["config"]["text"] for node in ("n_end_polite", "n_end_callback", "n_end_later")]
    assert tuple(lines) == END_LINES and all(len(line) <= 60 for line in lines)


NOT_HEARD = {**READ_BY_THE_MODEL, "heard": False}


@pytest.mark.parametrize("answer", ["haan", "जी", "हाँ जी", "mujhe doctor se baat karni hai", "हाँ करवाइए मैडम।"])
def test_a_yes_before_the_offer_was_heard_gets_the_short_question(graph, answer):
    """A yes over the first words of the reason answers nothing yet."""
    _, turn = call(graph, "haan bolo", answer, evidence=NOT_HEARD, option="interested")
    assert turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM and not turn.get("handoff_queue")
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["offer_not_heard"]


@pytest.mark.parametrize("answer, reason", [
    ("करवा। हाँ।", "no_clear_words"), ("करवा, अभी।", "no_clear_words"), ("मैं करा लियो", "other_answer"),
    ("हाँ जी, बात कर रहे हैं।", "no_clear_words"), ("नहीं नहीं सॉरी। करवा।", "mixed_answer"),
    ("जी, अभी नहीं है। अभी थोड़ा टाइम दीजिए, डॉक्टर से बात करेंगे हम।", "mixed_answer"),
    ("हाँ, हिंदी में।", "no_clear_words"), ("5 minutes.", "other_answer"), ("ठीक है, करवा। करवा जा।", "no_clear_words"),
])
def test_what_the_model_called_interested_on_25_dec_is_no_longer_transferred(graph, answer, reason):
    """Replies of the production calls of 2026-12-25 that the decision model
    read as ``interested`` (signal affirm, confidence 0.72 to 0.98) and that
    were transferred. None carries a plain yes or the patient's own request."""
    _, turn = call(graph, "haan bolo", answer, signal="affirm", evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["status"] != "handoff" and not turn.get("handoff_queue")
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == [reason]


@pytest.mark.parametrize("answer, ending", [("मैं करा लियो", POLITE_END), ("करवा चुके हैं", POLITE_END),
                                            ("अभी गाड़ी चला रहा हूँ", CALL_LATER), ("थोड़ी देर में बात करते हैं", CALL_LATER)])
def test_already_treated_and_busy_close_the_call_whatever_the_model_made_of_them(graph, answer, ending):
    _, turn = call(graph, "haan bolo", answer, signal="affirm", evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["status"] == "done" and ending in turn["reply"]


def test_a_question_the_model_called_interested_is_answered_before_anything_is_asked(graph):
    _, turn = call(graph, "haan bolo", "किस चीज़ के लिए?", evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["awaiting"] == "n_hub_interest" and turn["off_script"] is True and not turn.get("handoff_queue")
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == ["question"]


@pytest.mark.parametrize("then, status, said", [
    ("haan", "handoff", TRANSFER), ("जी हाँ", "handoff", TRANSFER), ("ठीक है", "handoff", TRANSFER),
    ("नहीं", "done", POLITE_END), ("नहीं चाहिए", "done", POLITE_END), ("बाद में", "done", CALL_LATER),
    ("करवा।", "done", THINK_IT_OVER),          # still nothing clear: asked once, never twice
])
def test_the_confirmation_is_asked_once_and_only_a_clear_yes_transfers(graph, then, status, said):
    *_, asked, turn = call(graph, "haan bolo", "करवा। हाँ।", then, signal=None, evidence=READ_BY_THE_MODEL,
                           option="interested")
    assert asked["awaiting"] == "n_hub_confirm" and asked["reply"] == CONFIRM
    assert turn["status"] == status and said in turn["reply"]


def test_a_reaction_to_the_confirmation_hears_it_again_and_transfers_nobody(graph):
    *_, turn = call(graph, "haan bolo", "करवा। हाँ।", "hello", evidence=READ_BY_THE_MODEL, option="interested")
    assert turn["awaiting"] == "n_hub_confirm" and turn["reply"] == CONFIRM and not turn.get("handoff_queue")


@pytest.mark.parametrize("then", ["ठीक है", "theek hai", "ok", "जी"])
def test_agreement_words_answer_the_confirmation_without_the_model(graph, then):
    """The confirmation proposes something: "theek hai" agrees to it."""
    first = call(graph, "haan bolo", "करवा। हाँ।", evidence=READ_BY_THE_MODEL, option="interested")
    assert first[-1]["awaiting"] == "n_hub_confirm"
    *_, turn = call(graph, "haan bolo", "mujhe doctor se baat karni hai", then)
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER


@pytest.mark.parametrize("evidence, reason", [({**READ_BY_THE_MODEL, "voice": False}, "not_the_caller"),
                                              ({**READ_BY_THE_MODEL, "reopened": True}, "after_closing")])
def test_a_yes_that_is_not_the_callers_or_follows_a_closing_is_confirmed_first(graph, evidence, reason):
    _, turn = call(graph, "haan bolo", "haan", evidence=evidence, option="interested")
    assert turn["awaiting"] == "n_hub_confirm" and not turn.get("handoff_queue")
    assert [row["reason"] for row in turn["audit"] if row["action"] == "consent_gate"] == [reason]


def test_after_a_closing_the_answer_to_the_confirmation_is_read_like_any_other(graph):
    reopened = {**READ_BY_THE_MODEL, "reopened": True}
    *_, turn = call(graph, "haan bolo", "haan", "haan ji", evidence=reopened, option="interested")
    assert turn["status"] == "handoff" and turn["reply"] == TRANSFER
