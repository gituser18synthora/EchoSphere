"""Jeeves (bot_44a50e8c4146): the workflow takes the same branch in all seven
languages (jeeves/setup/05_multilingual_answers.py + intents_multilingual.json).

Everything here runs WITHOUT a decision model: it is the floor the flow stands
on when the model is late or fails. What the model adds on top (free wording)
is measured by replaying whole calls, not here.
"""
from __future__ import annotations

import asyncio
import copy
import json
import runpy

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration import answer_intents
from shared.orchestration import workflow_engine as engine
from shared.orchestration.deterministic_answers import bare_yes_no_token, yes_no_polarity

SETUP = runpy.run_path("jeeves/setup/05_multilingual_answers.py", run_name="jeeves_setup_05")
HUBS = SETUP["HUBS"]
LANGUAGES = ("en-IN", "hi-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN", "gu-IN")
REGIONAL = LANGUAGES[2:]


@pytest.fixture(scope="module")
def saved():
    with open("tests/fixtures/jeeves_workflow_v22_bot_44a50e8c4146.json", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def package():
    with open(SETUP["INTENTS_FILE"], encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def phrases(package):
    return {entry["code"]: entry["samplesByLanguage"] for entry in package["intents"]}


@pytest.fixture(scope="module")
def patched(saved, phrases):
    nodes, edges, _changes = SETUP["patch_definition"](saved["nodes"], saved["edges"])
    flat = {code: [p for group in by_language.values() for p in group] for code, by_language in phrases.items()}
    return answer_intents.apply({**saved, "nodes": nodes, "edges": edges}, flat)


@pytest.fixture(scope="module")
def graph(patched):
    return engine.build_definition_graph(patched, MemorySaver())


# ---- the intents file --------------------------------------------------------

def test_every_intent_has_phrases_in_all_seven_languages(package):
    assert package["format"] == "echosphere.intents" and package["version"] == 1
    for entry in package["intents"]:
        by_language = entry["samplesByLanguage"]
        assert set(by_language) == set(LANGUAGES), entry["code"]
        for language, group in by_language.items():
            assert len(group) >= 4, (entry["code"], language)
            assert len(set(group)) == len(group), (entry["code"], language)
        assert sorted(entry["languages"]) == sorted(LANGUAGES)


def test_the_branches_name_only_intents_the_file_carries(package):
    by_code = {entry["code"]: entry for entry in package["intents"]}
    named = SETUP["referenced_intents"]()
    assert len(named) == 16 and set(named) <= set(by_code)
    for code in named:
        assert by_code[code]["route"] == "answer", code            # never routes a turn
    for code in ("identity_confirmed", "identity_denied", "opening_reply"):
        assert by_code[code]["route"] == "workflow:wf_9685ed07e312"  # the opening intents route as before


def test_the_opening_intents_keep_the_phrases_a_prompt_shows_first(package):
    first = {entry["code"]: [p for group in entry["samplesByLanguage"].values() for p in group][:3]
             for entry in package["intents"]}
    assert first["identity_confirmed"] == ["yes", "yes speaking", "yes this is me"]
    assert first["identity_denied"] == ["no", "no no", "no that's not me"]
    assert first["opening_reply"] == ["hello", "hello ji", "hi"]


# ---- the workflow patch -------------------------------------------------------

def test_the_patch_changes_only_what_it_declares_and_is_idempotent(saved):
    nodes, edges, changes = SETUP["patch_definition"](saved["nodes"], saved["edges"])
    assert changes
    assert SETUP["patch_definition"](nodes, edges)[2] == []
    before = {edge["id"]: edge for edge in saved["edges"]}
    for edge in edges:
        old = before.get(edge["id"])
        if old is None:      # "the address you have is right": a branch only where none was authored
            assert edge["from"] in ("n_ask_address", "n_ask_address_2") and edge["to"] == "n_mark_address_ok"
            assert edge["label"] == "" and edge["intents"] == ["same_address"]
            continue
        assert {k: v for k, v in edge.items() if k != "intents"} == old   # labels and targets untouched
    allowed = {"answerOptions", "answerAgreementWords", "answerGoAheadWords", "answerOptionsOptional",
               "confirmationRole", "confirmationValues"}
    old_nodes = {node["id"]: node for node in saved["nodes"]}
    for node in nodes:
        old = old_nodes[node["id"]]
        assert {k: v for k, v in node.items() if k != "config"} == {k: v for k, v in old.items() if k != "config"}
        config, old_config = copy.deepcopy(node.get("config") or {}), old.get("config") or {}
        if node["id"] == "n_identity_gate":                         # its own patterns stay; the intent is added
            assert config["entity"].pop("synonymIntents") == {"no": ["identity_denied"]}
        kept = {k: v for k, v in config.items() if k not in allowed}
        assert kept == {k: v for k, v in old_config.items() if k not in allowed}, node["id"]


def test_every_hub_declares_valid_options(patched):
    nodes = {node["id"]: node for node in patched["nodes"]}
    for hub_id, spec in HUBS.items():
        options = engine._answer_options(nodes[hub_id], set(nodes))
        assert list(options) == [option[0] for option in spec["options"]], hub_id
    gate = nodes["n_identity_gate"]
    assert engine._identity_confirmation_values(gate) == {"confirmed": "yes", "denied": "no"}


def test_the_patch_refuses_a_flow_it_does_not_know(saved):
    nodes = [node for node in copy.deepcopy(saved["nodes"]) if node["id"] != "n_final_confirm_2"]
    with pytest.raises(ValueError, match="n_final_confirm_2"):
        SETUP["patch_definition"](nodes, saved["edges"])


# ---- the greeting answer, no decision model -----------------------------------

NOT_ME = {
    "en-IN": ["No, wrong number, I'm not Rahul.", "No.", "this is his wife"],
    "hi-IN": ["नहीं, गलत नंबर है, मैं राहुल नहीं हूँ।", "जी नहीं", "wo ghar pe nahi hain"],
    "ta-IN": ["இல்லை.", "ராங் நம்பர்", "நான் அவர் இல்ல, அவர் இப்போ இல்ல."],
    "te-IN": ["కాదు.", "రాంగ్ నంబర్ అండి", "ఇది నా number కాదు"],
    "kn-IN": ["ಅಲ್ಲ.", "ರಾಂಗ್ ನಂಬರ್", "ನಾನು ಅವರಲ್ಲ, ಅವರು ಈಗ ಇಲ್ಲ"],
    "ml-IN": ["അല്ല.", "റോങ് നമ്പർ ആണ്", "ഞാനല്ല, ആൾ ഇപ്പോൾ ഇല്ല"],
    "gu-IN": ["ના, રોંગ નંબર છે, હું રાહુલ નથી.", "ના જી", "હું એ નથી"],
}
IT_IS_ME = {
    "en-IN": ["Yes, this is Rahul speaking.", "No problem, go ahead.", "speaking"],
    "hi-IN": ["हाँ जी, मैं राहुल बोल रहा हूँ।", "हाँ बोलिए"],
    "ta-IN": ["ஆமா, நான் ராகுல் தான் பேசுறேன்.", "சொல்லுங்க"],
    "te-IN": ["అవును, నేను రాహుల్ మాట్లాడుతున్నాను.", "చెప్పండి"],
    "kn-IN": ["ಹೌದು, ನಾನು ರಾಹುಲ್ ಮಾತಾಡ್ತಿದ್ದೀನಿ.", "ಹೇಳಿ"],
    "ml-IN": ["അതെ, ഞാൻ രാഹുൽ ആണ് സംസാരിക്കുന്നത്.", "പറയൂ"],
    "gu-IN": ["હા, હું રાહુલ બોલું છું.", "બોલો"],
}


def greeting_answer(patched, text):
    gate = next(node for node in patched["nodes"] if node["id"] == "n_identity_gate")
    return engine._extract_ask_value(gate, "identity_answer", text)


@pytest.mark.parametrize(("language", "text"), [(l, t) for l, texts in NOT_ME.items() for t in texts])
def test_not_me_is_read_at_the_greeting_in_every_language(patched, language, text):
    assert greeting_answer(patched, text) == "no", (language, text)


@pytest.mark.parametrize(("language", "text"), [(l, t) for l, texts in IT_IS_ME.items() for t in texts])
def test_a_confirmation_is_never_read_as_not_me(patched, language, text):
    assert greeting_answer(patched, text) != "no", (language, text)


def test_the_greeting_check_keeps_its_own_patterns_first(saved, patched):
    old = next(n for n in saved["nodes"] if n["id"] == "n_identity_gate")["config"]["entity"]["synonymPatterns"]
    new = next(n for n in patched["nodes"] if n["id"] == "n_identity_gate")["config"]["entity"]["synonymPatterns"]
    assert list(new) == list(old)                                   # "no" is still tried before "yes"
    assert new["no"][:len(old["no"])] == old["no"] and len(new["no"]) == len(old["no"]) + 2
    assert new["yes"] == old["yes"]


# ---- every phrase lands on its own branch by its words alone ------------------

def test_no_phrase_of_any_language_is_read_as_another_branch(patched, phrases):
    wrong, unread, total = [], [], 0
    for hub_id, spec in HUBS.items():
        meta = engine._edge_meta([edge for edge in patched["edges"] if edge["from"] == hub_id])
        for option_id, _meaning, target, signal, intents in spec["options"]:
            wanted = {"affirm": "yes", "refusal": "no"}.get(signal)
            for code in intents:
                for language, group in phrases[code].items():
                    for phrase in group:
                        total += 1
                        polarity = yes_no_polarity(phrase, agreement=True, with_thanks=True)
                        if polarity is not None:                    # a plain yes / no: the language packs read it
                            if polarity != wanted:
                                wrong.append((hub_id, code, language, phrase, polarity))
                            continue
                        edge, _why, token = engine._choose_intent_edge_detailed(meta, phrase, None)
                        if edge is None or bare_yes_no_token(token, allow_short=True):
                            unread.append((hub_id, code, language, phrase))
                        elif edge["to"] != target:
                            wrong.append((hub_id, code, language, phrase, edge["to"]))
    assert total > 2000
    assert wrong == []
    # Left to the decision model, as before this stage: Hindi "nahi chalega"
    # is a no word next to a yes word.
    assert {language for _hub, _code, language, _phrase in unread} <= {"hi-IN"}
    assert len(unread) <= 4


# ---- whole turns, no decision model -------------------------------------------

_SERIAL = iter(range(100_000))


def turn(graph, hub, text, language):
    return asyncio.run(graph.ainvoke({
        "current_node": hub, "awaiting": hub, "user_text": text, "language": language,
        "signal_override": None, "signal_authoritative": False,
        "option_override": None, "option_judged": False,
        "slots": {}, "context_values": {"customer_name": "Rahul", "locality": "Sector 16, Noida",
                                        "address": "room number 103, Sector 16, Noida"},
        "status": "collecting", "node_retries": {}, "audit": [],
    }, {"configurable": {"thread_id": f"jeeves-ml-{next(_SERIAL)}"}}))


def went(result, node):
    return node in (result.get("trace") or []) or result.get("awaiting") == node


CASES = {
    # hub, expected node: one natural reply per language (en, hi, ta, te, kn, ml, gu)
    ("n_confirm_address", "n_mark_address_changed"): (
        "No, that address is wrong.", "नहीं, ये address गलत है।", "இல்லை, இந்த address தப்பு.",
        "కాదు, ఈ address తప్పు.", "ಇಲ್ಲ, ಈ address ತಪ್ಪು.", "അല്ല, ഈ address തെറ്റാണ്.", "ના, આ address ખોટું છે."),
    ("n_confirm_address", "n_mark_address_ok"): (
        "Yes, that's correct.", "हाँ, सही है।", "ஆமா, சரிதான்.", "అవును, సరైనదే.", "ಹೌದು, ಸರಿ ಇದೆ.",
        "അതെ, ശരിയാണ്.", "હા, સાચું છે."),
    ("n_good_time", "n_read_locality"): (
        "Yes, go ahead.", "हाँ, बोलिए।", "ஆமா, சொல்லுங்க.", "అవును, చెప్పండి.", "ಹೌದು, ಹೇಳಿ.",
        "അതെ, പറഞ്ഞോളൂ.", "હા, બોલો."),
    ("n_good_time", "n_ask_callback"): (
        "I'm busy right now, please call me later.", "अभी मैं busy हूँ, बाद में call कीजिए।",
        "இப்போ நான் busy-ஆ இருக்கேன், அப்புறம் call பண்ணுங்க.", "ఇప్పుడు నేను busy గా ఉన్నాను, తర్వాత call చేయండి.",
        "ಈಗ ನಾನು busy ಇದ್ದೀನಿ, ಆಮೇಲೆ call ಮಾಡಿ.", "ഇപ്പോൾ ഞാൻ busy ആണ്, പിന്നെ വിളിക്കൂ.",
        "અત્યારે હું busy છું, પછી ફોન કરજો."),
    ("n_good_time", "n_mark_already_picked"): (
        "Your people have already collected the router.", "router तो आप लोग पहले ही ले गए।",
        "router-ஐ உங்க ஆளுங்க ஏற்கனவே எடுத்துட்டு போயிட்டாங்க.", "router ని మీ వాళ్ళు ఇప్పటికే తీసుకెళ్లారు.",
        "router ನ ನಿಮ್ಮವರು ಆಗಲೇ ತಗೊಂಡು ಹೋಗಿದ್ದಾರೆ.", "router നിങ്ങളുടെ ആളുകൾ നേരത്തെ തന്നെ കൊണ്ടുപോയി.",
        "router તો તમારા માણસો પહેલેથી લઈ ગયા છે."),
    ("n_good_time", "n_mark_refund_first"): (
        "First give me my refund, only then you can take the router.", "पहले मेरा refund करो, उसके बाद router ले जाना।",
        "முதல்ல என் refund குடுங்க, அதுக்கப்புறம் router எடுத்துக்கோங்க.", "ముందు నా refund ఇవ్వండి, ఆ తర్వాతే router తీసుకెళ్లండి.",
        "ಮೊದಲು ನನ್ನ refund ಕೊಡಿ, ಆಮೇಲೆ router ತಗೊಂಡು ಹೋಗಿ.", "ആദ്യം എന്റെ refund തരൂ, അതിനു ശേഷം router കൊണ്ടുപോകാം.",
        "પહેલા મારું refund આપો, પછી router લઈ જજો."),
    ("n_final_confirm", "n_reset_visit"): (
        "No, change the date.", "नहीं, date बदल दीजिए।", "இல்ல, date மாத்துங்க.", "వద్దు, date మార్చండి.",
        "ಬೇಡ, date ಬದಲಾಯಿಸಿ.", "വേണ്ട, date മാറ്റൂ.", "ના, date બદલી દો."),
    ("n_final_confirm", "n_mark_booked"): (
        "Yes.", "हाँ, ठीक है।", "சரி, ஓகே.", "సరే.", "ಸರಿ.", "ശരി.", "ઠીક છે."),
    ("n_ask_address", "n_mark_address_mismatch"): (
        "I don't remember right now, I'll tell you later.", "अभी मुझे याद नहीं, बाद में बताऊँगा।",
        "இப்போ எனக்கு ஞாபகம் இல்ல, அப்புறம் சொல்றேன்.", "ఇప్పుడు నాకు గుర్తు లేదు, తర్వాత చెప్తాను.",
        "ಈಗ ನನಗೆ ನೆನಪಿಲ್ಲ, ಆಮೇಲೆ ಹೇಳ್ತೀನಿ.", "ഇപ്പോൾ എനിക്ക് ഓർമ്മയില്ല, പിന്നെ പറയാം.", "અત્યારે મને યાદ નથી, પછી કહીશ."),
}


@pytest.mark.parametrize(("hub", "expected", "language", "text"), [
    (hub, expected, language, text)
    for (hub, expected), texts in CASES.items()
    for language, text in zip(LANGUAGES, texts)
])
def test_the_same_answer_takes_the_same_branch_in_every_language(graph, hub, expected, language, text):
    result = turn(graph, hub, text, language)
    assert went(result, expected), (language, text, result.get("trace"), result.get("awaiting"))


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hello_at_the_good_time_question_is_still_asked_again(graph, language):
    result = turn(graph, "n_good_time", "hello", language)
    assert result.get("awaiting") == "n_good_time" and not went(result, "n_read_locality")
