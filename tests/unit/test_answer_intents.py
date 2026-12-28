"""A workflow branch may name the bot's intents; their phrases are its words.

Jeeves (bot_44a50e8c4146), 2026-12-28: the flow's branches were Hindi and
English word lists, so a Tamil, Telugu, Kannada, Malayalam or Gujarati caller
was read by another rule and took another branch. A branch now names intents
that carry phrases in every language of the bot; the questions that ask
"shall I go on?" take "haan boliye" as the yes, and a hub that expects a free
answer may still offer options for what is said instead of one.
"""
from __future__ import annotations

import asyncio

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration import answer_intents
from shared.orchestration import workflow_engine as engine
from shared.orchestration.deterministic_answers import (
    attention_only, go_ahead_only, yes_no_polarity,
)
from shared.orchestration.visit_datetime import extract_day
from shared.orchestration.workflow_engine import build_definition_graph

PHRASES = {
    "address_wrong": [
        "address galat hai", "पता गलत है", "wrong address",
        "address தப்பு", "address తప్పు", "address ತಪ್ಪು", "address തെറ്റാണ്", "address ખોટું છે",
        "shift ஆயிட்டேன்", "shift అయ్యాను.", "ok, shifted / moved",
    ],
    "address_correct": ["சரிதான்", "సరైనదే", "ಸರಿ ಇದೆ", "ശരിയാണ്", "સાચું છે"],
}


def definition(*, intents=True, go_ahead=False, free_answer=False, optional=False):
    hub = {"prompt": "Is the address correct?", "answerOptions": [
        {"id": "yes", "meaning": "the address is correct", "to": "m_ok", "signal": "affirm"},
        {"id": "wrong", "meaning": "the address is wrong or changed", "to": "m_wrong", "signal": "refusal"},
    ], "answerAgreementWords": True}
    if go_ahead:
        hub["answerGoAheadWords"] = True
    if free_answer:
        hub.update({"elseIsAnswer": True, "captureVariable": "answer"})
    if optional:
        hub["answerOptionsOptional"] = True
    nodes = [
        {"id": "start", "kind": "start"},
        {"id": "hub", "kind": "intent", "config": hub},
        *[{"id": node_id, "kind": "message", "config": {
            "silent": True, "terminalOutcome": True, "setSlots": {"outcome": outcome}}}
          for node_id, outcome in (("m_ok", "ok"), ("m_wrong", "wrong"), ("m_else", "else"))],
        {"id": "end", "kind": "end", "config": {"text": "Thanks."}},
    ]
    edges = [
        {"id": "e0", "from": "start", "to": "hub"},
        {"id": "e_ok", "from": "hub", "to": "m_ok", "label": "yes/haan/correct",
         **({"intents": ["address_correct"]} if intents else {})},
        {"id": "e_wrong", "from": "hub", "to": "m_wrong", "label": "no/nahi/galat",
         **({"intents": ["Address_Wrong", "unknown_code"]} if intents else {})},
        {"id": "e_else", "from": "hub", "to": "m_else", "label": "else"},
        *[{"id": f"x_{n}", "from": n, "to": "end"} for n in ("m_ok", "m_wrong", "m_else")],
    ]
    return {"id": "wf_intents", "version": 3, "name": "intents", "nodes": nodes, "edges": edges}


_SERIAL = iter(range(10_000))


def turn(graph, text, *, language="hi-IN", signal=None, option=None, judged=False):
    return asyncio.run(graph.ainvoke({
        "current_node": "hub", "awaiting": "hub", "user_text": text, "language": language,
        "signal_override": signal, "signal_authoritative": True,
        "option_override": option, "option_judged": judged,
        "slots": {}, "context_values": {}, "status": "collecting",
        "node_retries": {}, "audit": [],
    }, {"configurable": {"thread_id": f"intents-{next(_SERIAL)}"}}))


def outcome(result):
    return result["slots"].get("outcome")


def actions(result):
    return [entry.get("action") for entry in result["audit"]]


# ---- the resolver -----------------------------------------------------------

def test_a_definition_without_named_intents_is_returned_untouched():
    plain = definition(intents=False)
    assert answer_intents.referenced_codes(plain) == set()
    assert answer_intents.apply(plain, PHRASES) is plain
    assert engine._graph_key(plain) == "def:wf_intents:v3"
    assert answer_intents.apply(None, PHRASES) is None


def test_named_intents_add_their_phrases_to_the_branch_that_names_them():
    source = definition()
    assert answer_intents.referenced_codes(source) == {"address_correct", "address_wrong", "unknown_code"}
    merged = answer_intents.apply(source, PHRASES)
    edges = {edge["id"]: edge for edge in merged["edges"]}
    wrong = engine._edge_tokens(edges["e_wrong"]["label"])
    assert wrong[:3] == ["no", "nahi", "galat"]                   # authored words first, unchanged
    assert {"address தப்பு", "address తప్పు", "address ખોટું છે", "पता गलत है"} <= set(wrong)
    assert "shift అయ్యాను" in wrong                               # sentence punctuation dropped
    assert "ok shifted moved" in wrong                            # label separators never split a phrase
    assert "சரிதான்" in engine._edge_tokens(edges["e_ok"]["label"])
    assert edges["e_else"] == next(e for e in source["edges"] if e["id"] == "e_else")
    assert source["edges"][2]["label"] == "no/nahi/galat"         # the saved definition is not mutated


def test_the_compiled_graph_follows_the_phrases():
    first = answer_intents.apply(definition(), PHRASES)
    again = answer_intents.apply(definition(), PHRASES)
    changed = answer_intents.apply(definition(), {**PHRASES, "address_wrong": ["moved out"]})
    assert first["intentsRev"] == again["intentsRev"] != changed["intentsRev"]
    assert engine._graph_key(first) == f"def:wf_intents:v3:i{first['intentsRev']}"
    assert engine._graph_key(first) != engine._graph_key(changed)


@pytest.mark.parametrize(("sample", "phrase"), [
    ("  Address   தப்பு. ", "address தப்பு"), ("पता गलत है।", "पता गलत है"),
    ("no / not now", "no not now"), ("?", ""), ("a", ""), (None, ""),
])
def test_a_phrase_becomes_one_label_word(sample, phrase):
    assert answer_intents.label_phrase(sample) == phrase


def test_a_failed_lookup_leaves_the_authored_labels(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("database away")

    monkeypatch.setattr(answer_intents, "load", boom)
    source = definition()
    assert engine._with_named_intents(object(), "tn", "bot", source) is source


def test_answer_intents_never_route_a_turn():
    intents = [{"name": "opening", "route": "workflow:wf"}, {"name": "yes", "route": "answer"},
               {"name": "legacy", "route": None}, {"name": "No", "route": " Answer "}]
    assert [i["name"] for i in answer_intents.routing_intents(intents)] == ["opening", "legacy"]


# ---- an ask's value may name intents too --------------------------------------

def ask_definition():
    base = definition(intents=False)
    base["nodes"].append({"id": "gate", "kind": "ask", "config": {"variable": "who", "entity": {
        "dataType": "text",
        "synonymPatterns": {"no": [r"wrong\s*number"], "yes": [r"[\s\S]+"]},
        "synonymIntents": {"no": ["denied"], "maybe": "unsure"},
    }}})
    return base


def test_an_ask_value_takes_the_phrases_of_the_intents_it_names():
    source = ask_definition()
    assert answer_intents.referenced_codes(source) == {"denied", "unsure"}
    merged = answer_intents.apply(source, {"denied": ["no", "nahi ji", "நான் இல்ல", "not me"], "unsure": []})
    gate = next(node for node in merged["nodes"] if node["id"] == "gate")
    patterns = gate["config"]["entity"]["synonymPatterns"]
    assert list(patterns) == ["no", "yes", "maybe"]                # authored order kept: "no" before the catch-all
    assert patterns["no"][0] == r"wrong\s*number" and len(patterns["no"]) == 3
    assert patterns["maybe"] == []
    read = lambda text: engine._extract_ask_value(gate, "who", text)   # noqa: E731
    assert read("நான் இல்ல, அவரோட தம்பி பேசுறேன்") == "no"         # a phrase, wherever it starts a word
    assert read("No.") == "no" and read("nahi ji") == "no"           # yes / no words: only as the whole reply
    assert read("no problem, tell me") == "yes"
    assert read("cannot meet") == "yes"                              # "not me" does not start inside "cannot meet"
    assert merged["intentsRev"] != answer_intents.apply(source, {"denied": ["no"]})["intentsRev"]
    assert source["nodes"][-1]["config"]["entity"]["synonymPatterns"]["no"] == [r"wrong\s*number"]


# ---- the engine reads the branch words in every language ---------------------

@pytest.fixture(scope="module")
def graph():
    return build_definition_graph(answer_intents.apply(definition(), PHRASES), MemorySaver())


@pytest.mark.parametrize(("language", "text"), [
    ("hi-IN", "ये address galat hai"), ("en-IN", "That is the wrong address."),
    ("ta-IN", "இந்த address தப்பு."), ("te-IN", "ఈ address తప్పు."), ("kn-IN", "ಈ address ತಪ್ಪು."),
    ("ml-IN", "ഈ address തെറ്റാണ്."), ("gu-IN", "આ address ખોટું છે."),
])
def test_the_same_branch_is_taken_in_every_language_without_a_decision(graph, language, text):
    result = turn(graph, text, language=language)                 # no signal, no option: the model was late
    assert outcome(result) == "wrong", (language, result["trace"])


@pytest.mark.parametrize(("language", "text"), [
    ("ta-IN", "சரிதான்."), ("te-IN", "అవును, సరైనదే."), ("kn-IN", "ಹೌದು, ಸರಿ ಇದೆ."),
    ("ml-IN", "അതെ, ശരിയാണ്."), ("gu-IN", "હા, સાચું છે."),
])
def test_a_confirmation_with_more_than_a_bare_yes_is_read_too(graph, language, text):
    assert outcome(turn(graph, text, language=language)) == "ok"


def test_without_named_intents_the_regional_reply_matches_no_branch():
    plain = build_definition_graph(definition(intents=False), MemorySaver())
    assert outcome(turn(plain, "இந்த address தப்பு.", language="en-IN")) != "wrong"


# ---- "go ahead" is the yes where the hub says so ------------------------------

GO_AHEAD = ["हाँ, बोलिए।", "haan boliye", "जी बताइए", "ठीक है, बताइए", "சரி, சொல்லுங்க.", "అవును, చెప్పండి.",
            "ಹೌದು, ಹೇಳಿ.", "അതെ, പറഞ്ഞോളൂ.", "હા, બોલો."]
CONTACT_CHECKS = ["हेलो।", "hello", "हम्म।", "hmm", "हाँ?", "सुनिए", "ஹலோ", "హలో", "હેલો"]


@pytest.mark.parametrize("text", GO_AHEAD)
def test_go_ahead_words_are_recognised(text):
    assert attention_only(text) and go_ahead_only(text)


@pytest.mark.parametrize("text", CONTACT_CHECKS + ["thank you", "नहीं", "हाँ, address सही है"])
def test_a_contact_check_is_not_a_go_ahead(text):
    assert not go_ahead_only(text)


@pytest.mark.parametrize("text", GO_AHEAD)
def test_a_hub_that_asks_to_go_on_takes_go_ahead_as_its_yes(text):
    asking = build_definition_graph(definition(go_ahead=True), MemorySaver())
    result = turn(asking, text)
    assert outcome(result) == "ok" and result["answered_option"] == "yes"
    assert "go_ahead_is_yes" in actions(result)


@pytest.mark.parametrize("text", GO_AHEAD[:3])
def test_elsewhere_go_ahead_stays_a_reaction(text):
    result = turn(build_definition_graph(definition(), MemorySaver()), text)
    assert outcome(result) is None and result["awaiting"] == "hub"
    assert "reaction_not_answer" in actions(result)


@pytest.mark.parametrize("text", CONTACT_CHECKS[:5])
def test_a_contact_check_is_still_asked_again_at_a_go_ahead_hub(text):
    result = turn(build_definition_graph(definition(go_ahead=True), MemorySaver()), text)
    assert outcome(result) is None and result["awaiting"] == "hub"


# ---- options beside a free answer --------------------------------------------

ADDRESS = "flat 12 green park society near city mall four one one zero zero one"


def test_a_judged_free_answer_reaches_the_answer_reader_when_options_are_optional():
    optional = build_definition_graph(definition(free_answer=True, optional=True), MemorySaver())
    result = turn(optional, ADDRESS, judged=True)
    assert "no_option" not in [entry.get("reason") for entry in result["audit"]]
    assert outcome(result) == "else" and result["slots"].get("answer") == ADDRESS


def test_without_the_opt_in_a_judged_non_option_stays_unanswered():
    strict = build_definition_graph(definition(free_answer=True), MemorySaver())
    result = turn(strict, ADDRESS, judged=True)
    assert outcome(result) is None and result["awaiting"] == "hub"


def test_a_question_at_an_optional_hub_is_still_not_an_answer():
    optional = build_definition_graph(definition(free_answer=True, optional=True), MemorySaver())
    result = turn(optional, "why do you need my address again and again please tell me", signal="question", judged=True)
    assert outcome(result) is None and result["slots"].get("answer") is None


def test_an_option_named_at_an_optional_hub_still_decides():
    optional = build_definition_graph(definition(free_answer=True, optional=True), MemorySaver())
    result = turn(optional, "the one you already have is the right one for sure", option="yes", judged=True)
    assert outcome(result) == "ok"


# ---- language packs ----------------------------------------------------------

@pytest.mark.parametrize("text", [
    "ఈరోజే పంపించండి.", "ఇవాళే రండి", "రేపే రండి", "ఎల్లుండే",
    "இன்னைக்கே அனுப்புங்க.", "நாளைக்கே வாங்க", "ಇವತ್ತೇ ಕಳಿಸಿ.", "ನಾಳೆನೇ ಬನ್ನಿ",
    "ഇന്നുതന്നെ അയക്കൂ", "നാളെത്തന്നെ", "આજે જ મોકલો", "आज ही भेज दो", "today itself",
])
def test_the_emphatic_day_forms_are_days(text):
    assert extract_day(text)


@pytest.mark.parametrize(("text", "polarity"), [
    ("ઠીક છે", "yes"), ("બરાબર છે", "yes"), ("હા જી", "yes"), ("જી", "yes"),
    ("ના જી", "no"), ("જી ના", "no"), ("ઠીક નથી", None), ("ठीक है", "yes"), ("जी नहीं", "no"),
])
def test_gujarati_everyday_yes_and_polite_no(text, polarity):
    assert yes_no_polarity(text, with_thanks=True) == polarity
