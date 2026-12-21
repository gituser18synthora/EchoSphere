"""Independent multilingual review using invented craft, colour and booking data.

No saved calls, services or provider credentials. Fake only the batch response,
decision payload and persistence. Exercise the brain, validators and graph.
"""
import unicodedata
from datetime import datetime, timedelta
from itertools import permutations

import pytest
from langgraph.checkpoint.memory import MemorySaver

from shared.orchestration import lang, visit_datetime as dates, workflow_engine as workflow
from shared.orchestration.decision_schema import parse_decision
from shared.orchestration.deterministic_answers import yes_no_polarity
from tests.unit.test_agentic_orchestration import _AgenticLLMStub, make_agentic_brain
from tests.unit.test_opening_affirm_and_language_rescue import (
    _GateStub, make_brain, stub_turn_handler, transcript,
)
from voice_runtime import reread_check
from voice_runtime.transcript_gate import resolve_allowed_languages


LANGUAGES = ("hi", "en", "gu", "te", "ta", "kn", "ml")
LOCALES = [f"{code}-IN" for code in LANGUAGES]
PAIRS = list(permutations(LANGUAGES, 2))
CODES = dict(zip(LANGUAGES, "कोड code કોડ కోడ్ கோடு ಕೋಡ್ കോഡ്".split(), strict=True))
SOUNDS = dict(zip(LANGUAGES, "टैक्सी taxi ટેક્સી టాక్సీ டாக்ஸி ಟ್ಯಾಕ್ಸಿ ടാക്സി".split(), strict=True))
NATIVE = dict(zip(LANGUAGES, "१८ 18 ૧૮ ౧౮ ௧௮ ೧೮ ൧൮".split(), strict=True))


async def reread(current, label, initial, candidate):
    calls = []

    async def batch(_samples, _rate, locale):
        calls.append(locale)
        return candidate

    gate = _GateStub()
    brain = make_brain(gate=gate, batch_transcriber=batch)
    brain._config.languages = list(LOCALES)
    brain._allowed_stt_languages = resolve_allowed_languages({}, LOCALES)
    brain._conversation_language = brain._config.language = current + "-IN"
    brain._caller_language_confirmed = True
    handled = stub_turn_handler(brain)
    gate.retained = (b"\x01\x00" * 16000, 16000)
    try:
        tag = label + "-IN"
        await brain._on_transcription(transcript(
            initial, language=tag, language_code=tag, language_probability=0.96,
        ))
        await brain._consume_pending_turn()
        await brain._generation
        return handled, calls, brain._recorder.event_kinds()
    finally:
        await brain.cleanup()


@pytest.mark.parametrize("current,label", PAIRS)
@pytest.mark.parametrize("native", [False, True])
async def test_a_reread_cannot_change_a_numeric_value(current, label, native):
    original = CODES[label] + " " + (NATIVE[label] if native else "18")
    heard, _, events = await reread(current, label, original, CODES[current] + " 92")
    assert heard == [original]
    assert "short_segment_retranscribed" not in events


@pytest.mark.parametrize("current,label", PAIRS)
async def test_same_sounds_control_and_english_call_bypass(current, label):
    heard, calls, _ = await reread(current, label, SOUNDS[label], SOUNDS[current])
    if current == "en":
        assert calls == [] and heard == [SOUNDS[label]]
    else:
        assert calls == [current + "-IN"] and heard == [SOUNDS[current]]


@pytest.mark.parametrize("current,label,initial,candidate", [
    ("gu", "ta", "ஆம்", "ના"),
    ("hi", "gu", "નહીં", "हाँ"),
    ("te", "ml", "വേണ്ട", "అవును"),
    ("hi", "kn", "ಹಾಂ", "नहीं"),
    ("kn", "te", "కాదండి", "ಖಂಡಿತ"),
])
async def test_polarity_cannot_invert_on_a_second_reading(current, label, initial, candidate):
    assert {yes_no_polarity(s, agreement=False) for s in (initial, candidate)} == {"yes", "no"}
    heard, _, _ = await reread(current, label, initial, candidate)
    assert heard == [initial]


@pytest.mark.parametrize("label,initial,candidate", [
    ("gu", "બંધ કરો", "बंद न करो"),
    ("kn", "ರದ್ದು", "रात"),
    ("te", "ఈరోజు", "रोज"),
    ("te", "కోడి", "गाड़ी"),
])
async def test_consonant_overlap_alone_does_not_authorise_another_meaning(label, initial, candidate):
    heard, _, _ = await reread("hi", label, initial, candidate)
    assert heard == [initial]


@pytest.mark.parametrize("current,label", [("ml", "hi"), ("hi", "ml")])
async def test_chillus_keep_both_consonants_when_transliterated(current, label):
    forms = {"hi": "पार्सल", "ml": "പാർസൽ"}
    heard, calls, _ = await reread(current, label, forms[label], forms[current])
    assert calls == [current + "-IN"]
    assert heard == [forms[current]]


@pytest.mark.parametrize("name", (
    "हिन्दी अंग्रेज़ी गुजराती तेलुगू तमिल कन्नड़ मलयालम "
    "Hindi English Gujarati Telugu Tamil Kannada Malayalam "
    "હિન્દી અંગ્રેજી ગુજરાતી તેલુગુ તમિલ કન્નડ મલયાલમ "
    "హిందీ ఆంగ్లం గుజరాతీ తెలుగు తమిళం కన్నడ మలయాళం "
    "இந்தி ஆங்கிலம் குஜராத்தி தெலுங்கு தமிழ் கன்னடம் மலையாளம் "
    "ಹಿಂದಿ ಇಂಗ್ಲಿಷ್ ಗುಜರಾತಿ ತೆಲುಗು ತಮಿಳು ಕನ್ನಡ ಮಲಯಾಳಂ "
    "ഹിന്ദി ഇംഗ്ലീഷ് ഗുജറാത്തി തെലുങ്ക് തമിഴ് കന്നഡ മലയാളം"
).split())
def test_names_in_each_of_the_seven_writing_systems(name):
    assert reread_check.names_a_language(name)


@pytest.mark.parametrize("label,form,other", [
    ("kn", "ತೆಲುಗಿನಲ್ಲಿ", "तिल गिन लो"),
    ("ta", "மலையாளத்தில்", "माल लता"),
    ("te", "ఆంగ్లంలో", "अंग लगने"),
    ("te", "తమిళంలో", "रेल गाड़ी"),
    ("ml", "കന്നഡയിൽ", "रेल गाड़ी"),
    ("gu", "ગુજરાતીમાં", "रेल गाड़ी"),
])
async def test_a_language_name_with_an_ending_cannot_trigger_a_pinned_read(label, form, other):
    heard, calls, _ = await reread("hi", label, form, other)
    assert (calls, heard) == ([], [form])


@pytest.mark.parametrize("word", [
    "ಹಿಂದಿನ", "ಕನ್ನಡಕ", "இந்தியா", "Bangladesh", "Englishwood",
])
def test_an_ordinary_word_or_place_is_not_a_language_request(word):
    assert not reread_check.names_a_language(word)


@pytest.mark.parametrize("name", ["इंग्लिश", "अंग्रेज़ी", "ಇಂಗ್ಲೀಷ್", "മലയാളം"])
def test_language_names_keep_their_identity_across_normalisation(name):
    assert all(reread_check.names_a_language(unicodedata.normalize(form, name))
               for form in ("NFD", "NFC"))


@pytest.mark.parametrize("name", ["Art:Telugu", "ink/Tamil", "red,Gujarati"])
def test_a_name_immediately_after_a_separator_still_counts(name):
    assert reread_check.names_a_language(name)



def paper(*labels, kind="intent", config=None, ids=None):
    nodes = [
        {"id": "start", "kind": "start"},
        {"id": "slot", "kind": kind, "config": {
            "prompt": "Pick the paper for the sketch.", **(config or {}),
        }},
    ]
    edges = [{"id": "open", "from": "start", "to": "slot"}]
    for i, label in enumerate(labels):
        target = f"p{i}"
        nodes.append({"id": target, "kind": "end", "config": {"text": f"Paper result {i}."}})
        edges.append({"id": ids[i] if ids else f"b{i}", "from": "slot", "to": target, "label": label})
    return {"name": "Paper", "id": "wf_paper", "version": 1, "nodes": nodes, "edges": edges}


async def answer(flow, locale, text, *, option=None, signal=None, judged=True, repeats=1):
    graph = workflow.build_definition_graph(flow, MemorySaver())
    config = {"configurable": {"thread_id": "craft"}}
    initial = {
        "current_node": "slot", "awaiting": "slot", "context_values": {},
        "slots": {}, "status": "collecting", "node_retries": {}, "audit": [],
    }
    for i in range(repeats):
        await graph.ainvoke({
            **(initial if i == 0 else {}), "user_text": text, "language": locale,
            "signal_authoritative": True, "signal_override": signal,
            "option_override": option, "option_judged": judged,
        }, config)
    return (await graph.aget_state(config)).values


NOW = datetime(2031, 1, 2, 10, 30)
TODAY = NOW.date()
CALENDARS = ("te", "kn", "ml", "ta", "gu")


@pytest.mark.parametrize("code", CALENDARS)
def test_each_calendar_entry_round_trips(code):
    pack = lang.get(code)

    def check(text, expected):
        assert dates.parse_day(text, TODAY).value == expected, text
        assert dates.parse_day(dates.extract_day(text, TODAY), TODAY).value == expected, text

    assert set(pack.weekday_words) == set(range(7))
    assert set(pack.month_words) == set(range(1, 13))
    for offset, forms in pack.day_words.items():
        for word in forms:
            check(word, TODAY + timedelta(days=offset))
    for weekday, forms in pack.weekday_words.items():
        for word in forms:
            check(word, TODAY + timedelta(days=(weekday - TODAY.weekday()) % 7 or 7))
    for month, forms in pack.month_words.items():
        for word in forms:
            check(f"14 {word}", TODAY.replace(month=month, day=14))
            check(f"{word} 14", TODAY.replace(month=month, day=14))
    for word in pack.date_words:
        for suffix in ("", *pack.ordinal_suffixes):
            check(f"14{suffix} {word}", TODAY.replace(day=14))


@pytest.fixture
def booking_form(monkeypatch):
    monkeypatch.setattr(dates, "now_in", lambda *_: NOW)
    return paper("", kind="ask", config={
        "prompt": "Pick the day for the craft fair.", "variable": "day",
        "entity": {"dataType": "spoken_day"},
        "alsoCapture": [{"variable": "clock", "entity": {"dataType": "spoken_time"}}],
        "validation": {
            "type": "future_datetime", "dayVariables": ["day"], "timeVariables": ["clock"],
            "normalizedDayVariable": "iso", "normalizedTimeVariable": "time",
        },
    })


@pytest.fixture
def book(booking_form):
    async def capture(code, text):
        return await answer(booking_form, code + "-IN", text, judged=False)

    return capture


@pytest.mark.parametrize("code,text", [
    ("te", "11 డేటాబేస్"), ("kn", "ಇಂದುಮತಿ"), ("ml", "ഇന്നലെ"),
    ("gu", "કાલ્પનિક"), ("gu", "23 ડેટા"),
    ("ta", "14 மேல்"), ("te", "14 మేడలు"),
])
async def test_false_date_prefixes_are_not_saved(book, code, text):
    saved = await book(code, text)
    assert saved.get("awaiting") == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("code,text,expected", [
    ("ta", "நாளைமறுநாள்", "2031-01-04"),
    ("ta", "14-ம் தேதி", "2031-01-14"), ("ta", "14 ஆம் தேதி", "2031-01-14"),
    ("te", "14 మేలో", "2031-05-14"), ("ta", "14 மேயில்", "2031-05-14"),
    ("ml", "14 ജൂണിന്", "2031-06-14"), ("gu", "14 મેના", "2031-05-14"),
    ("kn", "14 ಜೂನಿನಂದು", "2031-06-14"),
    ("te", "మంగళవారానికి", "2031-01-07"), ("kn", "ಶನಿವಾರದಂದು", "2031-01-04"),
])
async def test_calendar_inflections(book, code, text, expected):
    assert (await book(code, text))["slots"].get("iso") == expected


@pytest.mark.parametrize("code,text,expected", [
    ("te", "ఆగస్టు నెల 14వ తేదీ", "2031-08-14"),
    ("kn", "ಜೂನ್ ತಿಂಗಳ 14ನೇ ದಿನಾಂಕ", "2031-06-14"),
    ("ml", "ഡിസംബർ മാസം 14-ാം തീയതി", "2031-12-14"),
    ("ta", "மார்ச் மாதம் 14ஆம் தேதி", "2031-03-14"),
    ("gu", "એપ્રિલ મહિને 14મી તારીખ", "2031-04-14"),
    ("te", "14 డిసెంబర్‌లో 2033", "2033-12-14"),
    ("kn", "14 ಡಿಸೆಂಬರಿಗೆ 2033", "2033-12-14"),
    ("ml", "14 ഏപ്രിലിൽ 2033", "2033-04-14"),
    ("ta", "14 ஜனவரியில் 2033", "2033-01-14"),
    ("gu", "14 જાન્યુઆરીએ 2033", "2033-01-14"),
    ("kn", "14 ಡಿಸೆಂಬರ್ 2033", "2033-12-14"),
])
async def test_no_silent_loss_of_an_explicit_month_or_year(book, code, text, expected):
    saved = await book(code, text)
    assert saved["slots"].get("iso") == expected or saved["awaiting"] == "slot"


@pytest.mark.parametrize("code,text", [
    ("te", "ఎల్లుండి వద్దు"), ("kn", "ಶುಕ್ರವಾರ ಬೇಡ"), ("ml", "ശനിയാഴ്ച അല്ല"),
    ("ta", "இன்று இல்லை"), ("gu", "આવતીકાલે નહીં"),
    ("te", "14 నుంచి 17 తేదీ"), ("kn", "14 ರಿಂದ 17 ದಿನಾಂಕ"),
    ("ml", "14 മുതൽ 17 തീയതി"), ("ta", "14 முதல் 17 தேதி"), ("gu", "14 થી 17 તારીખ"),
    ("te", "14 లేదా 17 తేదీ"), ("kn", "14 ಅಥವಾ 17 ದಿನಾಂಕ"),
    ("ml", "14 അല്ലെങ്കിൽ 17 തീയതി"), ("ta", "14 அல்லது 17 தேதி"), ("gu", "14 કે 17 તારીખ"),
    ("te", "4వ తేదీ నుంచి 9వ తేదీ"), ("ta", "4-5 ஏப்ரல்"),
])
async def test_do_not_commit_a_refused_day_a_range_or_a_choice(book, code, text):
    saved = await book(code, text)
    assert saved.get("awaiting") == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("code,month,unit,zero", [
    ("te", "ఏప్రిల్", "గంటలకు", "౦"), ("kn", "ಏಪ್ರಿಲ್", "ಗಂಟೆಗೆ", "೦"),
    ("ml", "ഏപ്രിൽ", "മണിക്ക്", "൦"), ("ta", "ஏப்ரல்", "மணிக்கு", "௦"),
    ("gu", "એપ્રિલ", "વાગે", "૦"),
])
@pytest.mark.parametrize("clock", ["spoken", "native", "ascii", "pm"])
async def test_the_hour_never_becomes_the_day(book, code, month, unit, zero, clock):
    when = {"spoken": f"11 {unit}", "native": "16:30", "ascii": "16:30", "pm": "11:30 PM"}
    text = f"4 {month} {when[clock]}"
    if clock == "native":
        text = text.translate(str.maketrans("0123456789", "".join(chr(ord(zero) + i) for i in range(10))))
    saved = await book(code, text)
    assert saved["slots"].get("iso") == "2031-04-04"
    if clock != "spoken":
        assert saved["slots"].get("time") == ("23:30" if clock == "pm" else "16:30")


def offered(flow, locale):
    return workflow._awaiting_options(flow, flow["nodes"][1], locale) or []


@pytest.mark.parametrize("locale,first", [
    ("kn-IN", "red/ಕೆಂಪು"), ("kn-IN", "red ೫"), ("ml-IN", "red/ചുവപ്പ്"),
    ("ta-IN", "red/சிவப்பு"), ("te-IN", "red/ఎరుపు"), ("gu-IN", "red/લાલ"),
    ("te-IN", "red"),
])
async def test_one_local_label_or_digit_does_not_disable_the_other_options(locale, first):
    flow = paper(first, "blue", "else")
    options = offered(flow, locale)
    assert len(options) == 2
    text = {"kn": "ನೀಲಿ", "ta": "நீலம்", "ml": "നീല", "te": "నీలం", "gu": "વાદળી"}
    saved = await answer(flow, locale, text[locale[:2]], option=options[1]["id"])
    assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("locale,expected", [
    ("en-IN", 0), ("mr-IN", 0), ("hi-IN", 0), ("xx-IN", 0),
    ("te-IN", 2), ("ta-IN", 2), ("ml-IN", 2),
])
def test_distinct_scripts_and_same_script_controls(locale, expected):
    assert len(offered(paper("red/लाल", "blue/नीला", "else"), locale)) == expected


@pytest.mark.parametrize("pair", [
    ("card/लाल", "card/हरा"),
    ("নীল/1", "লাল/1"),
    ("a/b/c/d/blue/e/f/g/h/i/j", "a/b/c/d/red/e/f/g/h/i/j"),
    ("red/लाल", "blue/नीला"),
])
def test_a_model_can_distinguish_the_generated_meanings(pair):
    options = offered(paper(*pair, "else"), "kn-IN")
    assert len({option["meaning"] for option in options}) == 2


@pytest.mark.parametrize("ids", [
    ["blue", "green"], ["blue", "none"], ["blue", "NULL"], ["blue", "a" * 65],
    ["q" * 64, "q" * 64 + "x"], ["shade", "shade"],
])
async def test_every_offered_choice_round_trips_through_parse_decision(ids):
    flow = paper("blue", "green", "else", ids=[*ids, "else-id"])
    options = offered(flow, "te-IN")
    assert len(options) == 2
    decision = parse_decision({
        "option": options[1]["id"], "confidence": .99, "next_action": "continue_workflow",
    })
    assert decision is not None and decision.option_stated
    saved = await answer(flow, "te-IN", "ఆకుపచ్చ రంగు కాగితం", option=decision.option)
    assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("labels,word,signal", [
    (("yes", "no", "no/other"), "ಇಲ್ಲ", "refusal"),
    (("yes/no", "no"), "ಇಲ್ಲ", "refusal"),
    (("yes", "yes/other", "no"), "ಹೌದು", "affirm"),
])
async def test_a_bare_signal_cannot_decide_between_two_targets(labels, word, signal):
    flow = paper(*labels, "else")
    saved = await answer(flow, "kn-IN", word, signal=signal)
    assert saved["awaiting"] == "slot"


@pytest.mark.parametrize("chosen,expected", [(None, "p1"), ("b0", "p1")])
async def test_a_unique_no_has_priority(chosen, expected):
    flow = paper("yes", "no", "light card", "else")
    saved = await answer(flow, "kn-IN", "ಇಲ್ಲ", signal="refusal", option=chosen)
    assert saved["trace"][-1] == expected


@pytest.mark.parametrize("code,text", [
    ("hi", "नीले कागज पर छोटा तारा"), ("te", "నీలి రంగు కాగితం మీద నక్షత్రం"),
    ("ta", "நீல நிற தாளில் ஒரு பூ"), ("ml", "നീല കടലാസിൽ ഒരു ചെറിയ പൂവ്"),
    ("en", "Small star on blue paper"),
])
async def test_null_option_does_not_erase_a_declared_free_answer(code, text):
    flow = paper("ink", "else", config={"elseIsAnswer": True, "captureVariable": "art"})
    saved = await answer(flow, code + "-IN", text)
    assert saved["slots"].get("art") == text and saved["trace"][-1] == "p1"


@pytest.mark.parametrize("judged,option", [(True, None), (True, "b1"), (False, None)])
async def test_a_captured_correction_still_goes_to_the_declared_correction_edge(judged, option):
    flow = paper("yes", "no", "light", "correction", "else", config={
        "correctionCaptureVariable": "size",
        "alsoCapture": [{"variable": "size", "overwrite": True, "entity": {
            "dataType": "text", "matchCanonicalValues": False,
            "synonymPatterns": {"thick": ["ದಪ್ಪ"]},
        }}],
    })
    saved = await answer(flow, "kn-IN", "ಇಲ್ಲ ದಪ್ಪ ಕಾಗದ ಬೇಕು", signal="refusal",
                         option=option, judged=judged)
    assert saved["slots"]["size"] == "thick"
    assert saved["trace"][-1] == "p3"


@pytest.mark.parametrize("reaction", [False, True])
async def test_unanswered_retries_keep_the_hub_then_take_its_else(reaction):
    flow = paper("light", "dark", "else")
    text = "ಧನ್ಯವಾದಗಳು" if reaction else "ತೋಟದಲ್ಲಿ ಹೂವುಗಳು ಬಹಳ ಸುಂದರ"
    option = "b0" if reaction else None
    first = await answer(flow, "kn-IN", text, option=option)
    assert first["awaiting"] == "slot"
    last = await answer(flow, "kn-IN", text, option=option, repeats=3 if reaction else 2)
    assert last["trace"][-1] == "p2"
    assert last["audit"][-1]["matched"] == "unanswered_else"


class PaperSession:
    """Run the real decision and workflow adapters with a memory checkpointer."""

    def __init__(self, monkeypatch, flow, locale):
        self.flow = flow
        self.engine = workflow.WorkflowEngine()
        self.engine._checkpointer = MemorySaver()
        monkeypatch.setattr(workflow, "load_workflow_definition", lambda *a, **kw: flow)
        self.model = _AgenticLLMStub([], tokens=("Ready.",))
        b = self.brain = make_agentic_brain(
            llm=self.model, goal_policy={"role": "Paper desk"},
            workflows=self.engine, system_prompt="Choose craft paper.",
        )
        b._config.languages = list(LOCALES)
        b._active_workflow = flow["name"]
        b._workflow_ever_routed = True
        b._flow_dnc_targets[flow["name"]] = None
        b._conversation_language = b._config.language = locale
        b._caller_language_confirmed = True

    async def turn(self, text, *, detected=None, **decision):
        self.model._decisions = [{
            "confidence": .99, "next_action": "continue_workflow", **decision,
        }]
        await self.brain._maybe_switch_language(text, detected)
        await self.brain._handle_turn(text)
        return await self.state()

    async def state(self):
        graph = await self.engine._get_definition_graph(self.flow)
        tid = f"{self.brain._recorder.session_id}:{self.flow['name']}"
        return (await graph.aget_state({"configurable": {"thread_id": tid}})).values

    async def finish(self):
        self.brain._cancel_workflow_close("test finished")
        await self.brain.cleanup()


@pytest.mark.parametrize("label,initial", [
    ("te", "18 ఏప్రిల్"), ("kn", "೧೮ ಏಪ್ರಿಲ್"), ("ml", "18 ഏപ്രിൽ"),
    ("ta", "18 ஏப்ரல்"), ("gu", "૧૮ એપ્રિલ"),
])
@pytest.mark.parametrize("second", ["28 अप्रैल", "18 अप्रैल", ""])
async def test_a_conflicting_second_reading_cannot_reschedule_a_booking(
    monkeypatch, booking_form, label, initial, second,
):
    async def batch(_samples, _rate, locale):
        return second

    session = PaperSession(monkeypatch, booking_form, "hi-IN")
    b = session.brain
    b._allowed_stt_languages = resolve_allowed_languages({}, LOCALES)
    b._audio_gate = _GateStub()
    try:
        assert (await session.turn("Book the craft workshop"))["awaiting"] == "slot"
        b._audio_gate.retained = (b"\x01\x00" * 16000, 16000)
        b._batch_transcriber = batch
        session.model._decisions = [{"confidence": .99, "next_action": "continue_workflow"}]
        tag = label + "-IN"
        await b._on_transcription(transcript(
            initial, language=tag, language_code=tag, language_probability=.96,
        ))
        await b._consume_pending_turn()
        await b._generation
        assert (await session.state())["slots"].get("iso") == "2031-04-18"
    finally:
        await session.finish()


@pytest.mark.parametrize("authored", [True, False])
async def test_repeating_the_same_choice_does_not_reopen_a_finished_flow(monkeypatch, authored):
    config = {"answerOptions": [
        {"id": "b0", "to": "p0", "meaning": "light paper"},
        {"id": "b1", "to": "p1", "meaning": "dark paper"},
    ]} if authored else {}
    flow = paper("light paper/bright", "dark paper/shade", "else", config=config)
    session = PaperSession(monkeypatch, flow, "te-IN")
    try:
        await session.turn("Start the paper lesson")
        choice = session.brain._pending_hub_options[1]["id"]
        answered = await session.turn("ముదురు రంగు కాగితం కావాలి", option=choice)
        assert answered["trace"][-1] == "p1"
        await session.turn("ముదురు రంగు కాగితమే తీసుకోండి", option=choice)
        events = [kind for kind, _ in session.brain._recorder.events]
        assert "workflow_reopened_after_closing" not in events
        assert answered["answered_option"] == choice
    finally:
        await session.finish()


@pytest.mark.parametrize("start,end", [("te", "te"), ("hi", "te"), ("te", "hi")])
async def test_option_context_and_engine_agree_when_the_call_moves(monkeypatch, start, end):
    flow = paper("yes/हाँ", "no/नहीं", "green paper/हरा कागज", "else", config={
        "textByLanguage": {"te": "ఏ కాగితం తీసుకోవాలి?", "hi": "कौन सा कागज़ लें?"},
    })
    session = PaperSession(monkeypatch, flow, start + "-IN")
    try:
        await session.turn("Start the art lesson")
        reply = "నేను ఆకుపచ్చ రంగు నమూనా తీసుకుంటాను" if end == "te" else "मुझे हरे रंग की शीट चाहिए"
        target = end + "-IN"
        presented = session.brain._pending_hub_options or offered(flow, target)
        saved = await session.turn(reply, detected=target, option=presented[2]["id"])
        assert session.brain._conversation_language == target
        assert saved["trace"][-1] == "p2"
    finally:
        await session.finish()


@pytest.mark.parametrize("code,month,zero", [
    ("te", "ఏప్రిల్", "౦"), ("kn", "ಏಪ್ರಿಲ್", "೦"), ("ml", "ഏപ്രിൽ", "൦"),
    ("ta", "ஏப்ரல்", "௦"), ("gu", "એપ્રિલ", "૦"),
])
@pytest.mark.parametrize("digits", ["ascii", "local"])
async def test_compact_date_has_the_same_meaning_in_native_digits(book, code, month, zero, digits):
    number = "14" if digits == "ascii" else "".join(chr(ord(zero) + i) for i in (1, 4))
    text = number + month
    assert dates.parse_day(text, TODAY).value == TODAY.replace(month=4, day=14)
    assert (await book(code, text))["slots"].get("iso") == "2031-04-14"


@pytest.mark.parametrize("code,text", [
    ("te", "గత మంగళవారం"), ("kn", "ಕಳೆದ ಮಂಗಳವಾರ"), ("ml", "കഴിഞ്ഞ ചൊവ്വാഴ്ച"),
    ("ta", "கடந்த செவ்வாய்க்கிழமை"), ("gu", "ગયા મંગળવાર"),
])
async def test_a_past_weekday_is_not_booked_for_next_week(book, code, text):
    saved = await book(code, text)
    assert saved.get("awaiting") == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("day", "సోమవారం మంగళవారం బుధవారం గురువారం శుక్రవారం శనివారం ఆదివారం".split())
def test_a_complete_weekday_does_not_leave_a_fragment(day):
    assert dates.extract_day(day, TODAY) == day


@pytest.mark.parametrize("deterministic", [True, False])
async def test_ambiguous_refusal_does_not_take_the_first_edge_in_the_brain(monkeypatch, deterministic):
    flow = paper("yes", "no", "no/other", "else")
    session = PaperSession(monkeypatch, flow, "kn-IN")
    try:
        session.brain._deterministic_answers = deterministic
        await session.turn("Begin our studio exercise")
        saved = await session.turn("ಇಲ್ಲ", signal="refusal", option=None)
        assert saved["awaiting"] == "slot"
    finally:
        await session.finish()


@pytest.mark.parametrize("signal", ["question", "hold"])
async def test_a_contradictory_option_cannot_end_an_ordinary_wait(monkeypatch, signal):
    flow = paper("yes", "no", "heavy card", "else")
    session = PaperSession(monkeypatch, flow, "kn-IN")
    try:
        await session.turn("Begin our studio exercise")
        text = "ದಪ್ಪ ಕಾಗದವೇ?" if signal == "question" else "ಸ್ವಲ್ಪ ತಾಳಿ"
        saved = await session.turn(text, signal=signal, option="b2")
        assert saved["awaiting"] == "slot"
    finally:
        await session.finish()
