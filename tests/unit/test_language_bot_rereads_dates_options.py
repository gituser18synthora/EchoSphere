"""DEMO language test calls of 2026-12-21 (a seven-language bot): three
causes, each fixed for every language (synthetic text only).

1. A short segment the recognizer heard in another of the bot's languages
   was read again pinned to the call's language, and the batch recognizer
   TRANSLATED it: the caller's words and language were replaced. Now a short
   segment that names a language is never read again, and a re-read stands
   only when it says the same sounds (a mislabel in another script).
2. The spoken-day reader knew only Hindi and English: "tomorrow" or a date
   in Telugu or Kannada was "not understood". The language packs now carry
   the calendar words of each language.
3. An intent hub's labels are word lists in Hindi and English: an answer in
   another script matched none of them. For such a caller each edge is an
   answer option the decision model can name by meaning."""
import json
from datetime import date

import pytest
from langgraph.checkpoint.memory import MemorySaver

import shared.orchestration.workflow_engine as we
from shared.orchestration.visit_datetime import extract_day, parse_day
from tests.unit.test_ml_ta_deterministic import _multilingual_brain
from tests.unit.test_opening_affirm_and_language_rescue import (
    _GateStub, _frame_in, stub_turn_handler, transcript,
)
from voice_runtime.reread_check import names_a_language, same_sounds, skeleton
from voice_runtime.transcript_gate import resolve_allowed_languages

TODAY = date(2026, 12, 21)   # a Monday


# ── 1. reading a short segment again ────────────────────────────────────────

@pytest.mark.parametrize("heard, reread", [
    ("आमाम नान कौरव दान", "ஆமாம் நான் கௌரவ் தான்"),     # Tamil sounds in Devanagari, read in Tamil
    ("ಭೈಯಾ", "भैया"),                                 # one word, two scripts
    ("सेविंग्स", "Savings"),
    ("Private Limited", "प्राइवेट लिमिटेड"),
])
def test_the_same_sounds_in_another_script_are_one_reading(heard, reread):
    assert same_sounds(heard, reread)


@pytest.mark.parametrize("heard, reread", [
    ("నాకు తెలియదు", "मुझे नहीं पता"),                   # a translation
    ("ಇವತ್ತು ಬೇಡ", "आज नहीं चाहिए"),
    ("ഉം", "नहीं"),                                     # a different word
    ("Hello", "हाँ जी बोल रहे हैं हेलो"),                # words added
    ("हाँ", "ആ"),                                       # nothing left to compare
])
def test_a_translation_or_other_words_are_not(heard, reread):
    assert not same_sounds(heard, reread)


def test_the_skeleton_ignores_vowels_aspirates_voicing_and_script():
    assert skeleton("भैया") == skeleton("ಭೈಯಾ") == skeleton("bhaiya")
    assert skeleton("तान") == skeleton("दान")


@pytest.mark.parametrize("text", [
    "తెలుగులో చెప్పండి", "ನನಗೆ ಹಿಂದಿ ಗೊತ್ತಿಲ್ಲ", "മലയാളത്തിൽ പറയൂ", "தமிழில் சொல்லுங்க",
    "ગુજરાતીમાં બોલો", "हिंदी में बोलिए", "please speak telugu", "Kannada",
])
def test_a_turn_that_names_a_language_is_recognized_in_any_script(text):
    assert names_a_language(text)


@pytest.mark.parametrize("text", ["హలో", "ಹೌದು", "ശരി", "आमाम", "okay", "तेल", ""])
def test_other_turns_name_no_language(text):
    assert not names_a_language(text)


def _telugu_brain(batch):
    gate = _GateStub()
    brain = _multilingual_brain(gate, batch)
    brain._config.languages.append("te-IN")
    brain._allowed_stt_languages = resolve_allowed_languages({}, brain._config.languages)
    return brain, gate


async def _settled_in_hindi(brain):
    await _frame_in(brain, transcript("हाँ जी, मैं बोल रहा हूँ, बताइए क्या बात है", language="hi-IN",
                                      language_code="hi-IN", language_probability=0.95))
    assert brain._conversation_language == "hi-IN" and brain._caller_language_confirmed


@pytest.mark.asyncio
async def test_a_short_turn_naming_its_language_is_never_read_again():
    calls = []

    async def _batch(pcm, rate, language):
        calls.append(language)
        return "तेलुगु में बोलिए"

    brain, gate = _telugu_brain(_batch)
    handled = stub_turn_handler(brain)
    await _settled_in_hindi(brain)
    gate.retained = (b"\x00\x01" * 16000, 16000)
    await _frame_in(brain, transcript("తెలుగులో చెప్పండి", language="te-IN", language_code="te-IN",
                                      language_probability=0.9))
    assert calls == []
    assert handled[-1] == "తెలుగులో చెప్పండి"


@pytest.mark.asyncio
async def test_a_translated_re_read_leaves_what_was_heard():
    async def _batch(pcm, rate, language):
        return "मुझे नहीं पता"

    brain, gate = _telugu_brain(_batch)
    handled = stub_turn_handler(brain)
    await _settled_in_hindi(brain)
    gate.retained = (b"\x00\x01" * 16000, 16000)
    await _frame_in(brain, transcript("నాకు తెలియదు", language="te-IN", language_code="te-IN",
                                      language_probability=0.9))
    assert handled[-1] == "నాకు తెలియదు"
    failed = brain._recorder.events_of("short_segment_retranscribe_failed")
    assert failed and failed[-1]["reason"] == "different_words"
    assert "short_segment_retranscribed" not in brain._recorder.event_kinds()


# ── 2. a spoken day in every language of the packs ──────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("రేపు రండి", date(2026, 12, 22)), ("రేపటికి", date(2026, 12, 22)), ("ఎల్లుండి", date(2026, 12, 23)),
    ("గురువారం", date(2026, 12, 24)), ("22 డిసెంబర్లో", date(2026, 12, 22)), ("24వ తేదీ", date(2026, 12, 24)),
    ("ನಾಳೆ ಬನ್ನಿ", date(2026, 12, 22)), ("ನಾಳೆಗೆ", date(2026, 12, 22)), ("ನಾಡಿದ್ದು", date(2026, 12, 23)),
    ("ಶುಕ್ರವಾರ", date(2026, 12, 25)), ("24 ಡಿಸೆಂಬರ್ಗೆ", date(2026, 12, 24)), ("24ನೇ ತಾರೀಖು", date(2026, 12, 24)),
    ("നാളെ", date(2026, 12, 22)), ("മറ്റന്നാൾ", date(2026, 12, 23)), ("ഡിസംബറിൽ 24", date(2026, 12, 24)),
    ("24-ാം തീയതി", date(2026, 12, 24)), ("വെള്ളിയാഴ്ച", date(2026, 12, 25)),
    ("நாளைக்கு", date(2026, 12, 22)), ("நாளை மறுநாள்", date(2026, 12, 23)), ("டிசம்பர் 24", date(2026, 12, 24)),
    ("24ஆம் தேதி", date(2026, 12, 24)), ("வியாழக்கிழமை", date(2026, 12, 24)),
    ("આવતીકાલે", date(2026, 12, 22)), ("પરમદિવસે", date(2026, 12, 23)), ("24 ડિસેમ્બરે", date(2026, 12, 24)),
    ("શુક્રવારે", date(2026, 12, 25)), ("૨૪ ડિસેમ્બર", date(2026, 12, 24)),
    ("kal", date(2026, 12, 22)), ("परसों", date(2026, 12, 23)), ("24 December", date(2026, 12, 24)),
])
def test_a_spoken_day_reads_in_every_language_of_the_bot(text, expected):
    assert parse_day(text, TODAY).value == expected
    assert extract_day(text, TODAY)


@pytest.mark.parametrize("text", ["ಮೇಲೆ ಇದೆ", "మేము వస్తాము", "ஆமாம்", "hello"])
def test_a_short_month_name_inside_another_word_is_no_day(text):
    assert extract_day(text, TODAY) is None


# ── 3. an intent hub for a caller of another script ─────────────────────────

FLOW = {"id": "wf_t", "name": "flow", "version": 1, "nodes": [
    {"id": "n_start", "kind": "start", "config": {}},
    {"id": "n_check", "kind": "intent", "config": {"prompt": "Is the address right?"}},
    {"id": "n_ok", "kind": "end", "config": {"text": "Thank you."}},
    {"id": "n_changed", "kind": "end", "config": {"text": "Please give the new address."}},
    {"id": "n_returned", "kind": "end", "config": {"text": "It was already returned."}},
    {"id": "n_other", "kind": "end", "config": {"text": "Let us talk later."}},
], "edges": [
    {"id": "e0", "from": "n_start", "to": "n_check"},
    {"id": "e_yes", "from": "n_check", "to": "n_ok", "label": "yes/haan/correct/sahi hai/हाँ"},
    {"id": "e_no", "from": "n_check", "to": "n_changed", "label": "no/nahi/wrong address/नहीं/गलत है"},
    {"id": "e_back", "from": "n_check", "to": "n_returned",
     "label": "already returned/router le gaye/i already gave the router back"},
    {"id": "e_else", "from": "n_check", "to": "n_other", "label": "else"},
]}


def _engine(monkeypatch, flow=FLOW):
    monkeypatch.setattr(we, "load_workflow_definition", lambda *a, **k: flow)
    engine = we.WorkflowEngine()

    async def _memory():
        if engine._checkpointer is None:
            engine._checkpointer = MemorySaver()
        return engine._checkpointer

    monkeypatch.setattr(engine, "_get_checkpointer", _memory)
    return engine


async def _answer(engine, language, text, option=None):
    first = await engine.handle_turn_detailed(
        session_id="s", tenant_id="t", bot_id="b", workflow_name="flow", user_text="hello",
        language=language, reset_state=True)
    second = await engine.handle_turn_detailed(
        session_id="s", tenant_id="t", bot_id="b", workflow_name="flow", user_text=text,
        language=language, answer_option=option, answer_option_judged=option is not None)
    return first, second


@pytest.mark.parametrize("language", ["te-IN", "kn-IN", "ml-IN", "ta-IN", "gu-IN"])
async def test_a_caller_of_another_script_gets_the_edges_as_options(monkeypatch, language):
    first, _ = await _answer(_engine(monkeypatch), language, "x")
    options = {option["id"]: option["meaning"] for option in first["awaitingOptions"]}
    assert list(options) == ["e_yes", "e_no", "e_back"]                  # no else
    assert "wrong address" in options["e_no"] and "already returned" in options["e_back"]


@pytest.mark.parametrize("language", ["hi-IN", "en-IN"])
async def test_a_caller_the_labels_are_written_for_is_read_as_before(monkeypatch, language):
    first, second = await _answer(_engine(monkeypatch), language, "nahi, wrong address")
    assert first["awaitingOptions"] is None
    assert second["trace"][-1] == "n_changed"


async def test_the_decision_names_the_option_in_any_language(monkeypatch):
    _, second = await _answer(_engine(monkeypatch), "te-IN", "లేదు, అడ్రస్ మారింది", option="e_no")
    assert second["trace"][-1] == "n_changed"
    _, second = await _answer(_engine(monkeypatch), "te-IN", "రౌటర్ ఇప్పటికే ఇచ్చేశాను", option="e_back")
    assert second["trace"][-1] == "n_returned"


async def test_a_bare_no_in_the_callers_language_takes_the_no_option(monkeypatch):
    _, second = await _answer(_engine(monkeypatch), "te-IN", "లేదు")
    assert second["trace"][-1] == "n_changed"
    _, second = await _answer(_engine(monkeypatch), "kn-IN", "ಹೌದು")
    assert second["trace"][-1] == "n_ok"


async def test_a_signal_two_edges_carry_decides_nothing_alone(monkeypatch):
    flow = json.loads(json.dumps(FLOW))
    flow["edges"][3]["label"] = "no/not mine"                          # a second "no" edge
    first, _ = await _answer(_engine(monkeypatch, flow), "te-IN", "x")
    signals = {option["id"]: option for option in first["awaitingOptions"]}
    assert set(signals) == {"e_yes", "e_no", "e_back"}
    edges, ids = we._hub_edges(flow, flow["nodes"][1])
    built = we._edge_options(flow["nodes"][1], edges, ids, "te-IN")
    assert built["e_yes"]["signal"] == "affirm"
    assert built["e_no"]["signal"] is None and built["e_back"]["signal"] is None


async def test_a_hub_that_declares_options_keeps_them(monkeypatch):
    flow = json.loads(json.dumps(FLOW))
    flow["nodes"][1]["config"]["answerOptions"] = [
        {"id": "fine", "meaning": "the address is right", "to": "n_ok", "signal": "affirm"},
    ]
    first, _ = await _answer(_engine(monkeypatch, flow), "te-IN", "x")
    assert [option["id"] for option in first["awaitingOptions"]] == ["fine"]
