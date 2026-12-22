"""Independent round-two regressions. Only invented stationery and craft data.

Use the original memory graph and batch stub. No recordings, application DB,
remote model, clock-dependent date expectations or provider credentials.
"""
import asyncio
from datetime import date, timedelta
from itertools import permutations
import random
import unicodedata

import pytest

from shared.orchestration import lang, visit_datetime as dates, workflow_engine as workflow
from tests.unit.test_language_bot_independent_review import (
    CALENDARS, CODES, LANGUAGES, TODAY, PaperSession,
    answer, booking_form, offered, paper, reread,
)
from voice_runtime import reread_check


def native(*items):
    return dict(zip(CALENDARS, items, strict=True))


PARCEL = dict(zip(LANGUAGES, "पार्सल parcel પાર્સલ పార్సల్ பார்சல் ಪಾರ್ಸಲ್ പാർസൽ".split(), strict=True))
NON_ENGLISH = [code for code in LANGUAGES if code != "en"]
YES = dict(zip(LANGUAGES, "हाँ yes હા అవును ஆம் ಹೌದು അതെ".split(), strict=True))
NO = dict(zip(LANGUAGES, "नहीं no ના లేదు இல்லை ಇಲ್ಲ ഇല്ല".split(), strict=True))


@pytest.mark.parametrize("label,current", permutations(LANGUAGES, 2))
async def test_same_value_loanword_can_be_rescued_when_applicable(label, current):
    first, second = PARCEL[label] + " 35", PARCEL[current] + " 35"
    words, calls, _ = await reread(current, label, first, second)
    skip = "en" in (current, label)
    assert calls == ([] if skip else [current + "-IN"])
    assert words == [first if skip else second]


@pytest.mark.parametrize("label,current", permutations(NON_ENGLISH, 2))
@pytest.mark.parametrize("old,new", [(" + 82", " - 82"), (" 82%", " 82")])
async def test_quantities_keep_signs_and_percentages(label, current, old, new):
    first, second = PARCEL[label] + old, PARCEL[current] + new
    words, _, _ = await reread(current, label, first, second)
    assert words == [first]


# One conflicting pair in each direction. The two numbers are ordinary,
# explicit pack entries. Use the pack's one-based order, independently of STT.
@pytest.mark.parametrize("label,current,a,b", [
    ("te", "kn", 10, 1), ("te", "ml", 10, 11), ("te", "ta", 10, 11), ("te", "gu", 10, 12),
    ("kn", "te", 1, 10), ("kn", "ml", 1, 18), ("kn", "ta", 1, 18), ("kn", "gu", 1, 14),
    ("ml", "te", 11, 10), ("ml", "kn", 11, 9), ("ml", "ta", 11, 13), ("ml", "gu", 12, 15),
    ("ta", "te", 11, 10), ("ta", "kn", 11, 3), ("ta", "ml", 11, 13), ("ta", "gu", 11, 12),
    ("gu", "te", 11, 20), ("gu", "kn", 11, 2), ("gu", "ml", 12, 16), ("gu", "ta", 12, 11),
])
async def test_number_in_a_short_phrase_keeps_its_value(label, current, a, b):
    def phrase(code, n):
        return CODES[code] + " " + lang.get(code).calendar.numbers.split()[n - 1]

    first = phrase(label, a)
    words, _, _ = await reread(current, label, first, phrase(current, b))
    assert words == [first]


@pytest.mark.xfail(strict=True, reason=(
    "Known limitation B1, unchanged from production (2ea0b9a0): an unrecognised English-labelled"
    " fragment re-read in the call's language is accepted without a sound check. Pending decision."))
@pytest.mark.parametrize("current", NON_ENGLISH)
@pytest.mark.parametrize("initial,controls", [("slate", YES), ("canvas", NO)])
async def test_an_unclassified_english_noun_does_not_invent_consent_or_refusal(current, initial, controls):
    words, _, _ = await reread(current, "en", initial, controls[current])
    assert words == [initial]


@pytest.mark.parametrize("roman,local", [
    ("ha ji", "हाँ जी"), ("ha jee", "हाँ जी"), ("jee ha", "जी हाँ"),
    ("nahi jee", "नहीं जी"), ("jee nahi", "जी नहीं"), ("jee han", "जी हाँ"),
    ("pencil", "पेंसिल"), ("pata hai", "पता है"), ("paanch", "पाँच"),
])
async def test_agreeing_hindi_readings_keep_the_english_rescue(roman, local):
    words, calls, _ = await reread("hi", "en", roman, local)
    assert calls == ["hi-IN"] and words == [local]


@pytest.mark.parametrize("label,name", [
    ("te", "తెలుగుకు"), ("te", "ఇంగ్లీషులో"), ("te", "కన్నడంలో"),
    ("kn", "ಕನ್ನಡದಲ್ಲೇ"), ("kn", "ತಮಿಳಿನಲ್ಲಿ"), ("kn", "ಮಲಯಾಳದಲ್ಲಿ"),
    ("ml", "മലയാളത്തിലേക്ക്"), ("ml", "മലയാളത്തിൽത്തന്നെ"),
    ("ta", "தமிழிலேயே"), ("ta", "ஆங்கிலத்தில்"), ("ta", "தெலுங்கில்"),
    ("gu", "ગુજરાતીને"), ("gu", "ગુજરાતીમાંથી"), ("gu", "ગુજરાતીમા"),
])
async def test_inflected_language_word_never_goes_to_batch(label, name):
    words, calls, _ = await reread("hi", label, name, "")
    assert not calls and words == [name]


@pytest.mark.parametrize("word", ["ಕನ್ನಡಕ", "கண்ணாடி", "കണ്ണാടി", "ఆంగడి", "ગુજરાત", "Hindiwood"])
def test_similar_ordinary_words_do_not_suppress_a_rescue(word):
    assert not reread_check.names_a_language(word)


MONDAY = native("సోమవారం", "ಸೋಮವಾರ", "തിങ്കളാഴ്ച", "திங்கட்கிழமை", "સોમવાર")
JAN = native("జనవరి", "ಜನವರಿ", "ജനുവരി", "ஜனவரி", "જાન્યુઆરી")
SEP = native("సెప్టెంబర్", "ಸೆಪ್ಟೆಂಬರ್", "സെപ്റ്റംബർ", "செப்டம்பர்", "સપ્ટેમ્બર")
PLUS_TWO = native("ఎల్లుండి", "ನಾಡಿದ್ದು", "മറ്റന്നാൾ", "நாளை மறுநாள்", "પરમ દિવસે")
EVENING = native("సాయంత్రం", "ಸಂಜೆ", "വൈകുന്നേരം", "மாலை", "સાંજે")
MORNING = native("ఉదయం", "ಬೆಳಿಗ್ಗೆ", "രാവിലെ", "காலை", "સવારે")
HOUR = native("గంటలకు", "ಗಂಟೆಗೆ", "മണിക്ക്", "மணிக்கு", "વાગે")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("prefix,day", [(PLUS_TWO, 4), (MONDAY, 6)])
async def test_consistent_day_and_exact_date_resolve_together(booking_form, code, prefix, day):
    text = f"{prefix[code]}, {day} {JAN[code]}"
    saved = await answer(booking_form, code + "-IN", text, judged=False)
    assert saved["slots"].get("iso") == date(2031, 1, day).isoformat()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("other", ["Tuesday", "रविवार"])
async def test_inconsistent_mixed_weekday_is_not_lost(booking_form, code, other):
    text = f"{PLUS_TWO[code]}, {other}"  # Saturday
    saved = await answer(booking_form, code + "-IN", text, judged=False)
    assert saved["awaiting"] == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("code,numeral,day", [
    ("te", "ఇరవై రెండు", 22), ("ml", "ഇരുപത്തി ഒന്ന്", 21), ("ml", "ഇരുപത്തി രണ്ട്", 22),
    ("ta", "இருபத்து ஒன்று", 21), ("ta", "இருபத்து இரண்டு", 22),
    ("kn", "ಇಪ್ಪತ್ತೆರಡು", 22), ("gu", "બાવીસ", 22),
])
async def test_whole_spoken_compound_day(booking_form, code, numeral, day):
    saved = await answer(booking_form, code + "-IN", f"{numeral} {SEP[code]}", judged=False)
    assert saved["slots"].get("iso") == f"2031-09-{day}"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("period,clock", [(MORNING, "6 PM"), (EVENING, "6 AM"), (MORNING, "18:00")])
async def test_contradictory_clock_is_never_saved(booking_form, code, period, clock):
    saved = await answer(booking_form, code + "-IN", f"{PLUS_TWO[code]} {period[code]} {clock}", judged=False)
    assert saved["awaiting"] == "slot" and not saved["slots"].get("time")


@pytest.mark.parametrize("code", CALENDARS)
async def test_agreeing_clock_and_readback_companions(booking_form, code):
    config = booking_form["nodes"][1]["config"]
    config["validation"]["spokenVariables"] = {"languages": list(LANGUAGES), "day": "say", "time": "at"}
    text = f"12 {SEP[code]} 2033 {EVENING[code]} 6:30 {HOUR[code]}"
    saved = await answer(booking_form, code + "-IN", text, judged=False)
    slots = saved["slots"]
    assert (slots["iso"], slots["time"]) == ("2033-09-12", "18:30")
    assert slots["say_hi"] == "सोमवार, 12 सितंबर 2033 को"
    assert slots["say_en"] == "on Monday, 12 September 2033"
    assert slots["at_hi"] == "शाम साढ़े 6 बजे" and slots["at_en"] == "at 6:30 PM"
    for locale in LANGUAGES:
        rendered = slots["say_" + locale]
        assert "2033" in rendered and "12" in rendered
        assert dates.normalize_time(dates.parse_time(slots["at_" + locale])) == "18:30"
        if locale in CALENDARS:
            assert SEP[locale] in rendered and MONDAY[locale] in rendered
            assert not any("\u0900" <= ch <= "\u097F" for ch in rendered + slots["at_" + locale])


BLUE = native("నీలం", "ನೀಲಿ", "നീല", "நீலம்", "વાદળી")
PAPER = native("కాగితం", "ಕಾಗದ", "കടലാസ്", "காகிதம்", "કાગળ")
THICK = native("మందం", "ದಪ್ಪ", "കട്ടിയുള്ള", "தடிமன்", "જાડું")


def correction(code):
    return {
        "correctionCaptureVariable": "style",
        "alsoCapture": [{"variable": "style", "overwrite": True, "entity": {
            "dataType": "text", "matchCanonicalValues": False,
            "synonymPatterns": {"thick": [THICK[code]]},
        }}],
    }


@pytest.mark.parametrize("code", CALENDARS)
async def test_a_shared_noun_is_not_script_coverage_for_the_distinguishing_words(code):
    noun = PAPER[code]
    f = paper("red/" + noun, "blue/" + noun, "else")
    opts = offered(f, code + "-IN")
    assert len(opts) == 2
    saved = await answer(f, code + "-IN", BLUE[code], option=opts[1]["id"])
    assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("local", [False, True])
async def test_a_shared_literal_is_not_a_unique_pick(code, local):
    noun = PAPER[code] if local else "sheet"
    f = paper("red/" + noun, "blue/" + noun, "else")
    saved = await answer(f, code + "-IN", noun, option=None)
    assert saved["awaiting"] == "slot"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("signal", ["question", "hold"])
async def test_parked_hub_cannot_write_a_proposed_correction(code, signal):
    f = paper("yes", "no", "correction", "else", config=correction(code))
    text = THICK[code] + ("?" if signal == "question" else "")
    saved = await answer(f, code + "-IN", text, signal=signal, option="b1")
    assert saved["awaiting"] == "slot"
    assert not saved["slots"].get("style")


@pytest.mark.parametrize("code", CALENDARS)
async def test_repeat_request_with_conflicting_option_cannot_finish_a_menu(code):
    f = paper("square", "oval", "else")
    saved = await answer(f, code + "-IN", "Please repeat the shapes", signal="clarify", option="b1")
    assert saved["awaiting"] == "slot"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("ambiguous", [False, True])
async def test_no_and_courtesy_cannot_select_the_wrong_destination(code, ambiguous):
    thanks = native("ధన్యవాదాలు", "ಧನ್ಯವಾದಗಳು", "നന്ദി", "நன்றி", "આભાર")
    f = paper("yes", "no", "no/redraw" if ambiguous else "redraw", "else")
    saved = await answer(f, code + "-IN", NO[code] + " " + thanks[code], signal="refusal", option="b0")
    if ambiguous:
        assert saved["awaiting"] == "slot"
    else:
        assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("arm", ["fresh", "prefetched-null", "prefetched-omission"])
async def test_a_script_change_gets_one_decision_with_the_actual_menu(monkeypatch, code, arm):
    session = PaperSession(monkeypatch, paper("red", "blue", "green", "else"), "hi-IN")
    brain = session.brain
    try:
        await session.turn("Start the art lesson")
        assert not brain._pending_hub_options
        session.model.generate_calls.clear()
        text = BLUE[code]
        # The synthetic reader picks blue exactly when it sees the blue option.
        original = session.model.generate

        async def generate(messages, **kw):
            payload = {"confidence": .99, "next_action": "continue_workflow"}
            if "says: blue" in str(messages):
                payload["option"] = "b1"
            elif arm != "prefetched-omission":
                payload["option"] = None
            session.model._decisions = [payload]
            return await original(messages, **kw)

        monkeypatch.setattr(session.model, "generate", generate)
        if arm != "fresh":
            brain._start_decision_prefetch(text_override=text)
            if brain._decision_prefetch:
                await brain._decision_prefetch[1]
        saved = await session.turn(text)
        assert saved["trace"][-1] == "p1"
        assert any("says: blue" in str(q["messages"]) for q in session.model.generate_calls)
    finally:
        await session.finish()


@pytest.mark.parametrize("case", ["alias", "condition", "ordinary"])
async def test_literal_path_keeps_the_id_of_the_edge_taken_across_a_close(monkeypatch, case):
    f = paper("red", "blue", "green", "else")
    if case == "alias":
        f["edges"][3]["to"] = "p1"
    elif case == "condition":
        f["nodes"][4].update(kind="condition", config={})
        f["edges"].append({"id": "choose", "from": "p2", "to": "p1", "label": "else"})
    session = PaperSession(monkeypatch, f, "kn-IN")
    try:
        await session.turn("Start the art lesson")
        saved = await session.turn("green", option=None)
        await session.turn("green", option="b2")
        events = [name for name, _ in session.brain._recorder.events]
        assert (saved.get("answered_option"), "workflow_reopened_after_closing" in events) == ("b2", False)
    finally:
        await session.finish()


@pytest.mark.parametrize("case", ["semantic", "literal", "capture"])
async def test_graph_revision_cannot_repurpose_a_pending_choice(monkeypatch, case):
    f = paper("red", "blue", "green", "else")
    session = PaperSession(monkeypatch, f, "kn-IN")
    try:
        await session.turn("Start the art lesson")
        old = session.brain._pending_hub_options[1]["id"]
        updated = paper("red", "blue", "green", "else", config=correction("kn"))
        updated["version"] = 2
        updated["edges"][2]["to"], updated["edges"][3]["to"] = "p2", "p1"
        monkeypatch.setattr(workflow, "load_workflow_definition", lambda *_a, **_kw: updated)
        session.flow = updated
        text = {"semantic": BLUE["kn"], "literal": "blue", "capture": THICK["kn"]}[case]
        state = await session.turn(text, option=old)
        assert "p2" not in state["trace"] and not state["slots"].get("style")
    finally:
        await session.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("size", [15, 16, 17])
async def test_complete_offer_or_literal_fallback_even_at_last_edge(code, size):
    f = paper(*(f"tone{i}" for i in range(size)), "else")
    opts = offered(f, code + "-IN")
    assert len(opts) == (size if size <= 16 else 0)
    text = BLUE[code] if opts else f"tone{size - 1}"
    saved = await answer(f, code + "-IN", text, option=opts[-1]["id"] if opts else None)
    assert saved["trace"][-1] == f"p{size - 1}"


async def test_cached_fields_are_private_and_versions_remain_distinct():
    from langgraph.checkpoint.memory import MemorySaver

    engine = workflow.WorkflowEngine()
    engine._checkpointer = MemorySaver()
    defs = [dict(paper("ruby", val, "else"), version=i) for i, val in enumerate(("cobalt", "cedar"), 1)]

    async def check(version, code, order):
        g = await engine._get_definition_graph(defs[version-1])
        offered_fields = g.hub_fields("slot", code)
        key = offered_fields["hubContext"]["key"]
        offered_fields["awaitingEdges"][0]["tokens"].clear()
        offered_fields["hubContext"]["blocked"].append("extraneous")
        if offered_fields["awaitingOptions"]:
            offered_fields["awaitingOptions"][0]["meaning"] = "poison"
        await asyncio.sleep(0)
        again = engine.refresh_hub(*key)
        assert again["awaitingEdges"][0]["tokens"] == ["ruby"]
        assert not again["hubContext"]["blocked"]
        opts = again["awaitingOptions"]
        if code in CALENDARS:
            assert opts[0]["meaning"] == "says: ruby"
            assert opts[1]["meaning"] == "says: " + ("cobalt" if version == 1 else "cedar")
        else:
            assert opts is None
        values = await g.ainvoke({
            "current_node": "slot", "awaiting": "slot", "context_values": {}, "slots": {},
            "status": "collecting", "node_retries": {}, "audit": [], "offer_key": key,
            "language": code + "-IN", "user_text": BLUE.get(code, "ruby"),
            "option_override": "b1" if opts else None, "option_judged": True,
        }, {"configurable": {"thread_id": f"craft-{order}-{version}-{code}"}})
        assert values["trace"][-1] == ("p1" if opts else "p0")

    await asyncio.gather(*(check(v, c, i) for i in range(2) for c in LANGUAGES for v in (1, 2)))
    graph = await engine._get_definition_graph(defs[0])
    for n in range(514):
        graph.hub_fields("slot", f"unmapped{n}")
    await check(1, "te", 3)


@pytest.mark.parametrize("code", LANGUAGES)
async def test_explicit_menu_stays_authoritative_even_above_the_inferred_limit(code):
    source = paper(*(f"tint{i}" for i in range(18)), "else", config={"answerOptions": [
        {"id": f"opt{i}", "meaning": f"tint {i}", "to": f"p{i}"} for i in range(18)
    ]})
    opts = offered(source, code + "-IN")
    assert [o["id"] for o in opts] == [f"opt{n}" for n in range(18)]
    saved = await answer(source, code + "-IN", "paper", option="opt17")
    assert saved["trace"][-1] == "p17"


def filler_planner(active, choice=None):
    from shared.orchestration.naturalness import SpeechNaturalnessPlanner

    cfg = {
        "latency_fillers": True, "latency_filler_ladder": True,
        "latency_cue_probability": 1.0, "tool_ack_probability": 1.0,
    }
    if active is not None:
        cfg["native_acknowledgements"] = active
    if choice:
        cfg["latency_filler_cue_selection"] = choice
    return SpeechNaturalnessPlanner(cfg, rng=random.Random(2))


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("enabled", [None, False, True])
def test_a_saved_new_selection_must_not_bypass_the_opt_in(code, enabled):
    selection = {code: {"primary": "positive_ack", "alternates": []}}
    planner = filler_planner(enabled, selection)
    plan = planner.plan_latency_cue(language=code, context="affirm", turn_index=3)
    assert plan.verbal
    assert plan.cue_ids == (["positive_ack"] if enabled else ["hmm"])


@pytest.mark.parametrize("code", LANGUAGES)
def test_legacy_rotation_and_unaffected_languages(code):
    from shared.orchestration.naturalness import LATENCY_CUE_CONTEXTS

    def plans(active):
        planner = filler_planner(active)
        items = []
        for n, ctx in enumerate(sorted(LATENCY_CUE_CONTEXTS), 1):
            cue = planner.plan_latency_cue(language=code, context=ctx, turn_index=n)
            early = planner.plan_early_ack(language=code, context="answer", turn_index=n, force=True)
            tool = planner.plan_turn(language=code, route_kind="tool", turn_index=n, critical=True,
                                     critical_reason="tool_result", allow_safe_tool_preface=True)
            items.append((cue.cue_ids, cue.verbal, cue.reason, early, tool.preface))
        return items

    assert plans(False) == plans(None)
    if code in ("hi", "en"):
        assert plans(True) == plans(False)
    else:
        assert filler_planner(None).cue_selection_for(code) == {"primary": "hmm", "alternates": []}


ADDRESS = native("చిరునామా", "ವಿಳಾಸ", "വിലാസം", "முகவரி", "સરનામું")
OTP = native("ఓ టీ పీ", "ಒ ಟಿ ಪಿ", "ഒ ടി പി", "ஓ டி பி", "ઓ ટી પી")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("kind", ["date", "relative", "address", "otp", "digits", "ordinary", "exact"])
async def test_native_critical_turns_hold_both_early_and_tool_words(code, kind):
    from tests.unit.test_latency_filler import make_brain, _FillerStub

    stub = _FillerStub()
    b = make_brain(stub, human_speech={
        "native_acknowledgements": True, "latency_cue_probability": 1.,
        "tool_ack_probability": 1., "filler_words": True, "latency_filler_ladder": True,
    })
    b._conversation_language = code + "-IN"
    b._pending_exact_ahead = kind == "exact"
    text = {
        "date": lang.get(code).calendar.numbers.split()[7] + " " + SEP[code],
        "relative": PLUS_TWO[code] + " " + EVENING[code],
        "address": ADDRESS[code], "otp": OTP[code], "digits": "907",
        "ordinary": BLUE[code], "exact": BLUE[code],
    }[kind]
    try:
        await b._arm_latency_filler(text)
        if kind == "ordinary":
            assert stub.arms
            return
        if kind == "exact":
            assert not stub.arms
            return
        plan = b._naturalness.plan_turn(
            language=b._conversation_language, turn_index=1, route_kind="tool",
            critical=True, critical_reason="tool_result", allow_safe_tool_preface=True,
            caller_text=text,
        )
        assert (bool(stub.arms), plan.has_preface) == (False, False)
    finally:
        await b.cleanup()


@pytest.mark.parametrize("old,new", [
    ("kn", "ml"), ("ml", "ta"), ("ta", "gu"), ("gu", "te"), ("te", "hi"), ("hi", "en"),
])
@pytest.mark.parametrize("already_queued", [True, False])
async def test_switch_retires_unheard_queued_packets_not_just_the_producer(old, new, already_queued):
    from tests.unit.test_latency_filler import _AcknowledgementCueStub, make_filler, make_brain
    from tests.unit.test_filler_buffer_cleanup import make_sender, response
    from voice_runtime import language_follow
    from voice_runtime.frames import FillerAudioRawFrame, FillerClearFrame

    library = _AcknowledgementCueStub(clip_ms=120)
    filler = make_filler(delay_ms=1, cue_library=library)
    b = make_brain(filler, human_speech={"native_acknowledgements": True})
    b._config.languages = [old + "-IN", new + "-IN"]
    b._conversation_language = old + "-IN"
    _, sender = make_sender(20)
    pending = []
    queued_one = asyncio.Event()

    async def stash(frame, *_, **__):
        if isinstance(frame, FillerAudioRawFrame):
            if already_queued and not pending:
                await sender.handle_audio_frame(frame)
            pending.append(frame)
            queued_one.set()
        if isinstance(frame, FillerClearFrame):
            await sender.clear_filler(frame.owner)

    filler.push_frame = stash
    try:
        await filler.arm(turn_id=1, gender="female", language=old + "-IN",
                         engine={"provider": "mock"}, acknowledgement={"text": "Sample"})
        await asyncio.wait_for(queued_one.wait(), timeout=2)
        assert library.ack_requests and not pending[0].owner.cancelled
        # The switch can meet a packet already queued or still in transit.
        await language_follow._speak_in(b, new + "-IN")
        if not already_queued:
            await sender.handle_audio_frame(pending[0])
        await sender.handle_audio_frame(response(ms=20))
        stream = sender._next_frame()
        try:
            first = await asyncio.wait_for(anext(stream), timeout=2)
            assert not isinstance(first, FillerAudioRawFrame)
        finally:
            await stream.aclose()
    finally:
        await filler.cancel()
        await b.cleanup()


@pytest.mark.parametrize("label,current,initial,replacement", [
    ("hi", "kn", "डिलीवरी रोकें", "ಡೆಲಿವರಿ"),
    ("kn", "hi", "ರಿಜಿಸ್ಟ್ರೇಷನ್ ಮಾಡಬೇಡಿ", "रजिस्ट्रेशन"),
    ("te", "hi", "పార్సల్ రద్దు", "पार्सल"),
    ("ta", "hi", "டெலிவரி வேணாம்", "डिलीवरी"),
    ("ml", "hi", "രജിസ്ട്രേഷൻ വേണ്ടാ", "रजिस्ट्रेशन"),
    ("gu", "hi", "પાર્સલ રદ", "पार्सल"),
])
async def test_a_second_read_cannot_remove_the_stop_or_cancel_word(label, current, initial, replacement):
    words, _, _ = await reread(current, label, initial, replacement)
    assert words == [initial]


@pytest.mark.parametrize("code,month_day", [
    ("te", "సెప్టెంబరులోని 9వ తేదీ"), ("kn", "ಸೆಪ್ಟೆಂಬರಿನಲ್ಲೇ 9ನೇ ತಾರೀಖು"),
    ("ml", "സെപ്റ്റംബര്‍ 9-ാം തീയതി"), ("ta", "செப்டெம்பர் 9ஆம் தேதி"),
    ("gu", "સપ્ટેંબરની 9મી તારીખ"),
])
async def test_a_month_variant_cannot_silently_become_this_month(booking_form, code, month_day):
    saved = await answer(booking_form, code + "-IN", month_day, judged=False)
    if saved["awaiting"]:
        assert not saved["slots"].get("iso")
    else:
        assert saved["slots"].get("iso") == "2031-09-09"


@pytest.mark.parametrize("code,when", [
    ("te", "రేపు కుదరదు"), ("kn", "ನಾಳೆ ಬರಬೇಡಿ"), ("ml", "നാളെ പറ്റില്ല"),
    ("ta", "நாளை முடியாது"), ("gu", "કાલે ન આવશો"),
    ("te", "గడిచిన సోమవారం"), ("kn", "ಹೋದ ಸೋಮವಾರ"), ("ml", "ഇക്കഴിഞ്ഞ തിങ്കളാഴ്ച"),
    ("ta", "போன திங்கட்கிழமை"), ("gu", "ગઇકાલે સોમવારે"),
])
async def test_declined_or_elapsed_visit_never_sets_a_future_booking(booking_form, code, when):
    saved = await answer(booking_form, code + "-IN", when, judged=False)
    assert saved["awaiting"] == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("code,when", [
    ("te", "సెప్టెంబర్ ఎనిమిదవ తేదీ"), ("kn", "ಸೆಪ್ಟೆಂಬರ್ 8ರಂದು"),
    ("ml", "സെപ്റ്റംബർ 8-ന്"), ("ta", "செப்டம்பர் எட்டாம் தேதி"),
    ("gu", "સપ્ટેમ્બર 8ના"),
])
async def test_calendar_readable_day_case_endings(booking_form, code, when):
    saved = await answer(booking_form, code + "-IN", when, judged=False)
    assert saved["slots"].get("iso") == "2031-09-08"


@pytest.mark.parametrize("code", CALENDARS)
async def test_english_hour_does_not_disappear_beside_a_native_period(booking_form, code):
    text = f"7 {SEP[code]} {EVENING[code]} seven"
    saved = await answer(booking_form, code + "-IN", text, judged=False)
    assert saved["slots"].get("time") == "19:00"


@pytest.mark.parametrize("code", CALENDARS)
def test_pack_surface_forms_and_clock_round_trip(code):
    pack = lang.get(code)
    zero = native("౦", "೦", "൦", "௦", "૦")[code]
    for offset, variants in pack.day_words.items():
        for value in variants:
            for form in ("NFC", "NFD"):
                days = dates.extract_day(unicodedata.normalize(form, value), TODAY)
                assert dates.parse_day(days, TODAY).value == TODAY + timedelta(days=offset)
    for day, value in enumerate(pack.calendar.numbers.split(), 1):
        native_day = "".join(chr(ord(zero) + int(ch)) for ch in str(day))
        for token in (value, str(day), native_day):
            for suffix in ("", *pack.ordinal_suffixes):
                day_text = f"{token}{suffix} {JAN[code]} 2032"
                got = dates.parse_day(dates.extract_day(day_text, TODAY), TODAY)
                assert got.value == date(2032, 1, day)
    for hour in range(1, 24):
        for minute in (0, 15, 30, 45):
            clock = f"{hour:02}:{minute:02}"
            read = dates.spoken_time(clock, code + "-IN")
            assert dates.normalize_time(dates.parse_time(dates.extract_time(read))) == clock


@pytest.mark.parametrize("code", CALENDARS)
async def test_explicit_option_hub_keeps_its_named_question_exception(code):
    f = paper("red", "blue", "else", config={"optionHub": True})
    saved = await answer(f, code + "-IN", "Could I use blue?", signal="question", option="b1")
    assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("code", CALENDARS)
async def test_null_on_free_answer_still_captures_an_ordinary_description(code):
    f = paper("ink", "else", config={"elseIsAnswer": True, "captureVariable": "art"})
    text = f"{PAPER[code]} {BLUE[code]} — art project"
    assert not offered(f, code + "-IN")
    saved = await answer(f, code + "-IN", text, option=None)
    assert saved["slots"]["art"] == text and saved["trace"][-1] == "p1"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["native", "PM", "evening", "शाम"])
async def test_mixed_period_answers_complete_the_native_clock(monkeypatch, booking_form, code, style):
    tomorrow = native("రేపు", "ನಾಳೆ", "നാളെ", "நாளை", "આવતીકાલે")
    s = PaperSession(monkeypatch, booking_form, code + "-IN")
    try:
        await s.turn("Start the craft fair lesson")
        pending = await s.turn(f"{tomorrow[code]} 5 {HOUR[code]}")
        assert pending["awaiting"] == "slot" and pending["slots"].get("clock_pending")
        saved = await s.turn(EVENING[code] if style == "native" else style)
        assert saved["slots"].get("iso") == "2031-01-03"
        assert saved["slots"].get("time") == "17:00" and not saved["awaiting"]
    finally:
        await s.finish()


@pytest.mark.parametrize("bot_value", [True, False, None])
def test_native_filler_permission_belongs_to_each_bot(bot_value):
    from shared.orchestration.naturalness import resolve_human_speech_with_sources

    key = "native_acknowledgements"
    bot = {key: bot_value} if bot_value is not None else {}
    effective, sources = resolve_human_speech_with_sources(tenant={key: True}, bot=bot)
    assert effective[key] is (bot_value is True)
    if bot_value is not None:
        assert sources[key] == "bot"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("tail", ["minutes", "unmarked", "malformed"])
async def test_pending_clock_cannot_be_completed_by_truncating_minutes(
    monkeypatch, booking_form, code, tail,
):
    minute = native("నిమిషాలు", "ನಿಮಿಷ", "മിനിറ്റ്", "நிமிடம்", "મિનિટ")
    s = PaperSession(monkeypatch, booking_form, code + "-IN")
    try:
        await s.turn("Start the lesson")
        pending = await s.turn(f"{PLUS_TWO[code]} 5 {HOUR[code]}")
        assert pending["slots"].get("clock_pending")
        revised = {
            "minutes": f"5 {HOUR[code]} 30 {minute[code]}",
            "unmarked": f"5 {HOUR[code]} 30",
            "malformed": "5:3",
        }[tail]
        saved = await s.turn(f"{EVENING[code]} {revised}")
        if tail == "malformed":
            assert saved["awaiting"] == "slot" and not saved["slots"].get("time")
        elif tail == "unmarked" and saved["awaiting"] == "slot":
            assert not saved["slots"].get("time")
        else:
            assert saved["slots"].get("time") == "17:30"
    finally:
        await s.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("clock", ["6 PM", "6 PM {unit}", "6 {unit} PM"])
async def test_explicit_pm_and_a_native_hour_unit_can_coexist(booking_form, code, clock):
    text = f"7 {SEP[code]} " + clock.format(unit=HOUR[code])
    saved = await answer(booking_form, code + "-IN", text, judged=False)
    assert saved["slots"].get("iso") == "2031-09-07"
    assert saved["slots"].get("time") == "18:00"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("kind", ["ordinary", "range", "joined", "choice", "until"])
async def test_a_range_or_a_choice_cannot_collapse_to_the_only_word_recognised(booking_form, code, kind):
    forms = {
        "ordinary": native("9 మేకలు", "9 ಮೇಜುಗಳು", "9 മേശകൾ", "9 மேசைகள்", "9 મેદાનો"),
        "range": native(
            "సోమవారం నుంచి బుధవారం", "ಸೋಮವಾರದಿಂದ ಬುಧವಾರದವರೆಗೆ", "തിങ്കളാഴ്ച മുതൽ ബുധനാഴ്ച വരെ",
            "திங்கள் முதல் புதன் வரை", "સોમવારથી બુધવાર સુધી",
        ),
        "joined": native(
            "సోమవారంనుంచి బుధవారం", "ಸೋಮವಾರದಿಂದ ಬುಧವಾರ", "തിങ്കളാഴ്ചമുതൽ ബുധനാഴ്ച",
            "திங்களிலிருந்து புதன்", "સોમવારથી બુધવાર",
        ),
        "choice": native(
            "సోమవారమా బుధవారం", "ಸೋಮವಾರವೋ ಬುಧವಾರ", "തിങ്കളാഴ്ചയോ ബുധനാഴ്ച",
            "திங்களா புதன்", "સોમવાર કે બુધવાર",
        ),
        "until": native(
            "బుధవారం వరకూ", "ಬುಧವಾರದ ತನಕ", "ബുധനാഴ്ചവരെ", "புதன் வரையில்", "બુધવાર સુધીમાં",
        ),
    }
    saved = await answer(booking_form, code + "-IN", forms[kind][code], judged=False)
    assert saved["awaiting"] == "slot" and not saved["slots"].get("iso")


@pytest.mark.parametrize("code", ["hi", "en", "mr", "xx", "te", "kn", "ml", "ta", "gu"])
@pytest.mark.parametrize("letters", [False, True])
async def test_only_the_five_packs_need_an_inferred_menu(code, letters):
    labels = ("crimson/लाल", "indigo/नीला") if letters else ("crimson", "indigo")
    f = paper(*labels, "else")
    opts = offered(f, code + "-IN")
    assert len(opts) == (2 if code in CALENDARS else 0)
    saved = await answer(f, code + "-IN", "indigo", option=None)
    assert saved["trace"][-1] == "p1"


@pytest.mark.parametrize("code", CALENDARS)
async def test_an_unambiguous_correction_updates_the_slot_and_takes_its_edge(code):
    f = paper("yes", "no", "correction", "else", config=correction(code))
    saved = await answer(f, code + "-IN", NO[code] + " " + THICK[code], signal="refusal", option="b1")
    assert saved["slots"].get("style") == "thick"
    assert saved["trace"][-1] == "p2" and saved["answered_option"] == "b2"


@pytest.mark.parametrize("code", CALENDARS)
async def test_an_acknowledgement_repeats_the_offer_then_takes_its_declared_exit(code):
    thanks = native("ధన్యవాదాలు", "ಧನ್ಯವಾದಗಳು", "നന്ദി", "நன்றி", "આભાર")
    f = paper("azure", "ochre", "else")
    for count in (1, 2, 3):
        out = await answer(f, code + "-IN", thanks[code], option="b0", repeats=count)
        if count < 3:
            assert out["awaiting"] == "slot"
        else:
            assert out["trace"][-1] == "p2"
