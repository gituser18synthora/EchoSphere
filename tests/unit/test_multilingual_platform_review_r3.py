"""Local round-three review. Synthetic printing workshop, paper and colour tasks.

Exercise the real brain, deterministic readers and in-memory workflow. Batch
results, voice and model choices come from the test doubles, never a service.
"""
import asyncio
from copy import deepcopy
from datetime import date, timedelta
from itertools import permutations
import unicodedata

import pytest

from shared.orchestration import lang, visit_datetime as dates, workflow_engine as workflow
from tests.unit.test_language_bot_independent_review import (
    CALENDARS, LANGUAGES, TODAY, PaperSession,
    answer, booking_form, offered, paper, reread,
)
from tests.unit.test_multilingual_platform_review_r2 import (
    BLUE, EVENING, HOUR, JAN, MONDAY, MORNING, NON_ENGLISH, PARCEL,
    PAPER, PLUS_TWO, SEP, THICK, correction, native,
)
from voice_runtime import reread_check


_A38 = pytest.mark.xfail(strict=True, reason=(
    "Known limitation A38, unchanged from production (7489fd72),"
    " pending the owner's decision. The re-read's numeric check compares"
    " numbers only, so a changed unit, a lost comparison sign or a lost plus passes."))


@pytest.mark.parametrize("source,target", permutations(NON_ENGLISH, 2))
@pytest.mark.parametrize("left,right", [
    pytest.param(" 82 cm", " 82 km", id="unit", marks=_A38),
    pytest.param(" > 82", " < 82", id="comparison", marks=_A38),
    pytest.param(" 82 +", " 82", id="plus", marks=_A38),
    pytest.param(" − 82", " 82", id="minus"), pytest.param(" 82 %", " 82", id="percent"),
])
async def test_short_read_preserves_whole_measure(source, target, left, right):
    original = PARCEL[source] + left
    observed, attempts, _ = await reread(target, source, original, PARCEL[target] + right)
    assert attempts == [target + "-IN"]
    assert observed == [original]


REGISTER = dict(zip(LANGUAGES, (
    "रजिस्ट्रेशन", "registration", "રજિસ્ટ્રેશન", "రిజిస్ట్రేషన్",
    "ரெஜிஸ்ட்ரேஷன்", "ರಿಜಿಸ್ಟ್ರೇಷನ್", "രജിസ്ട്രേഷൻ",
), strict=True))
STOP = dict(zip(LANGUAGES, (
    "कैंसल", "cancel", "કેન્સલ", "ఆపేయండి", "நிறுத்தவும்", "ನಿಲ್ಲಿಸು", "നിർത്തണം",
), strict=True))


@pytest.mark.xfail(strict=True, reason=(
    "Known limitations A39 and B1, unchanged from production (7489fd72),"
    " pending the owner's decision. A39: a non-English re-read that drops a cancel"
    " word passes the round-3 control check. B1: an unrecognised English-labelled fragment re-read"
    " into a cancel word is accepted without a sound check."))
@pytest.mark.parametrize("code", NON_ENGLISH)
@pytest.mark.parametrize("invent", [False, True])
async def test_short_read_keeps_the_cancellation_decision(code, invent):
    current = "kn" if code == "hi" else "hi"
    initial = f"{REGISTER[code]} {STOP[code]}"
    if invent:
        original, calls, _ = await reread(code, "en", "cartons", STOP[code])
        assert calls and original == ["cartons"]
    else:
        original, calls, _ = await reread(current, code, initial, REGISTER[current])
        assert calls and original == [initial]


@pytest.mark.parametrize("latin,expected", [
    ("naheen ji", "नहीं जी"), ("nahiji", "नहीं जी"), ("nehi", "नहीं"),
    ("jee na", "जी ना"), ("haaan ji", "हाँ जी"), ("jee bilkul", "जी बिल्कुल"),
    ("haa bilkul", "हाँ बिल्कुल"), ("nahi hai", "नहीं है"),
    ("nahin jee", "नहीं जी"), ("sach", "सच"),
])
async def test_phonetic_hindi_rescue_with_contraction_or_courtesy(latin, expected):
    heard, attempts, _ = await reread("hi", "en", latin, expected)
    assert attempts == ["hi-IN"] and heard == [expected]


LANG_FORM = native(
    ("తెలుగులోకి", "తెలుగులోనా", "తెలుగునే"),
    ("ಕನ್ನಡಕ್ಕೆ", "ಕನ್ನಡದಲ್ಲೂ", "ಕನ್ನಡವನ್ನೇ"),
    ("മലയാളത്തിലും", "മലയാളത്തിലോ", "മലയാളത്തിലേക്കു"),
    ("தமிழுக்கு", "தமிழிலும்", "தமிழில்தான்"),
    ("ગુજરાતીનું", "ગુજરાતીમાંપણ", "ગુજરાતીનો"),
)


@pytest.mark.xfail(strict=True, reason=(
    "Known limitation A41, unchanged from production (7489fd72),"
    " pending the owner's decision. A case-marked language name in a pack language"
    " is not recognised by the names guard, so a pinned Hindi re-read starts."))
@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("index", range(3))
async def test_case_marked_language_never_starts_a_pinned_read(code, index):
    value = LANG_FORM[code][index]
    heard, calls, _ = await reread("hi", code, value, "")
    assert not calls and heard == [value]


@pytest.mark.parametrize("word", ["கண்ணாடிகள்", "మంగళవారం", "ಕನ್ನಡಕಗಳು", "മലയോരം", "ગુજરાતનું", "Hindsight"])
def test_name_guard_does_not_match_nearby_nouns(word):
    assert not reread_check.names_a_language(word)


# A Thursday anchor makes Friday, Saturday, Monday and the next three
# appointments distinct. Never use the real clock in the graph tests.
TOMORROW = native("రేపు", "ನಾಳೆ", "നാളെ", "நாளை", "આવતીકાલે")
AFTER = native("తర్వాత", "ನಂತರ", "ശേഷം", "பிறகு", "પછી")
MINUTE = native("నిమిషాలు", "ನಿಮಿಷ", "മിനിറ്റ്", "நிமிடம்", "મિનિટ")
FIFTEEN = native("పదిహేను", "ಹದಿನೈದು", "പതിനഞ്ച്", "பதினைந்து", "પંદર")
DECLINE = native(
    "రేపు రావద్దు", "ನಾಳೆ ಮಾಡಬೇಡಿ", "നാളെ ചെയ്യരുത്", "நாளை செய்யாதீர்கள்", "કાલે નહી આવે",
)
ORDINAL = native(
    "ఇరవై నాలుగో", "ಇಪ್ಪತ್ತ ನಾಲ್ಕನೇ", "ഇരുപത്തി നാലാം", "இருபத்து நான்காம்", "ચોવીસમી",
)
MONTH_SPELLING = native("సెప్టంబర్", "ಸೆಪ್ಟಂಬರ್", "സെപ്റ്റമ്പർ", "செப்ரெம்பர்", "સેપ્ટેમ્બર")


async def book_case(flow, code, text):
    return await answer(flow, code + "-IN", text, judged=False)


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["legacy", "local", "first", "agree", "conflict"])
async def test_only_positive_consistent_day_can_be_booked(booking_form, code, style):
    first, second = TOMORROW[code], MONDAY[code]
    text = {
        "legacy": f"{first}, not Monday", "local": f"{first}, not {second}",
        "first": f"not {second}, {first}", "agree": f"{second}, 13 {JAN[code]}",
        "conflict": f"{second}, 14 {JAN[code]}",
    }[style]
    result = await book_case(booking_form, code, text)
    if style != "agree":
        assert result["awaiting"] == "slot"
        assert not any(result["slots"].get(key) for key in ("day", "clock", "iso", "time"))
    else:
        assert result["slots"].get("iso") == "2031-01-13"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["local", "hindi", "after", "before", "to_book"])
async def test_calendar_distinguishes_refusal_interval_and_request(booking_form, code, style):
    value = {
        "local": DECLINE[code], "hindi": TOMORROW[code] + " नहीं",
        "after": f"14 {SEP[code]} {AFTER[code]}",
        "before": f"before {MONDAY[code]}", "to_book": f"I want to book {MONDAY[code]}",
    }[style]
    result = await book_case(booking_form, code, value)
    if style == "to_book":
        assert result["slots"].get("iso") == "2031-01-06"
    else:
        assert result["awaiting"] == "slot" and not result["slots"].get("iso")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("order", ["day_first", "month_first", "canonical"])
async def test_ordinal_stem_is_resolved_as_one_day(booking_form, code, order):
    noun = lang.get(code).date_words[0]
    ordinal = ORDINAL[code] + " " + noun
    month = SEP[code]
    value = {
        "day_first": f"{ordinal} {month}", "month_first": f"{month} {ordinal}",
        "canonical": f"{month} {lang.get(code).calendar.numbers.split()[23]}",
    }[order]
    result = await book_case(booking_form, code, value)
    assert result["slots"].get("iso") == "2031-09-24"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("explicit", [True, False])
async def test_spelled_month_cannot_turn_into_current_month(booking_form, code, explicit):
    day = f"9 {lang.get(code).date_words[0]}"
    text = f"{MONTH_SPELLING[code]} {day}" if explicit else day
    result = await book_case(booking_form, code, text)
    if explicit and result["awaiting"]:
        assert not result["slots"].get("iso")
    else:
        assert result["slots"].get("iso") == ("2031-09-09" if explicit else "2031-01-09")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("period", ["english", "hindi", "native"])
async def test_calendar_day_cannot_be_used_twice_as_an_hour(booking_form, code, period):
    suffix = {"english": "in the evening", "hindi": "शाम", "native": EVENING[code]}[period]
    result = await book_case(booking_form, code, f"{SEP[code]} 9 {suffix}")
    slots = result["slots"]
    assert (slots.get("iso"), slots.get("time")) == ("2031-09-09", "evening")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["legacy_en", "legacy_hi", "native_minutes", "digits", "hour_word"])
async def test_day_and_clock_are_consumed_together(booking_form, code, style):
    prefix = f"{EVENING[code]} 5 {HOUR[code]}"
    clock = {
        "legacy_en": "5 in the evening", "legacy_hi": "शाम 5 बजे",
        "native_minutes": f"{prefix} {FIFTEEN[code]} {MINUTE[code]}",
        "digits": f"{prefix} 15 {MINUTE[code]}",
        "hour_word": f"{EVENING[code]} five {HOUR[code]}",
    }[style]
    text = f"{TOMORROW[code]} {clock}"
    result = await book_case(booking_form, code, text)
    clock_iso = "17:15" if style in ("native_minutes", "digits") else "17:00"
    slots = result["slots"]
    assert (slots.get("iso"), slots.get("time")) == ("2031-01-03", clock_iso)


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["exclude", "two_new_days", "local", "change"])
async def test_pending_hour_must_not_override_a_rejection_or_new_days(
    monkeypatch, booking_form, code, style,
):
    session = PaperSession(monkeypatch, booking_form, code + "-IN")
    try:
        await session.turn("Plan a paper display")
        pending = await session.turn(f"{PLUS_TWO[code]} 5 {HOUR[code]}")
        assert pending["awaiting"] == "slot" and pending["slots"].get("clock_pending")
        value = {
            "exclude": f"not {EVENING[code]}",
            "two_new_days": f"{MONDAY[code]} or {TOMORROW[code]} 6 PM",
            "local": EVENING[code], "change": f"{MONDAY[code]} 6 PM",
        }[style]
        result = await session.turn(value)
        slots = result["slots"]
        if style in ("exclude", "two_new_days"):
            assert result["awaiting"] == "slot" and not slots.get("time")
            for key in ("day", "clock", "clock_pending", "iso"):
                assert slots.get(key) == pending["slots"].get(key)
        else:
            expected = ("2031-01-04", "17:00") if style == "local" else ("2031-01-06", "18:00")
            assert (slots.get("iso"), slots.get("time")) == expected
    finally:
        await session.finish()


@pytest.mark.parametrize("code", CALENDARS)
def test_read_back_dates_and_clocks_in_the_same_expression(code):
    for days in (0, 1, 2, 3, 10, 45, 121, 364, 365, 367, 511):
        day = TODAY + timedelta(days=days)
        for hhmm in ("05:30", "09:45", "16:15", "17:07", "17:30", "evening"):
            script = dates.spoken_day(day, TODAY, code) + " " + dates.spoken_time(hhmm, code)
            assert dates.parse_day(dates.extract_day(script, TODAY), TODAY).value == day
            assert dates.normalize_time(dates.parse_time(dates.extract_time(script))) == hhmm


# Hubs, overlapping vocabulary and stale decisions.
@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("label", ["red", "carmine"])
async def test_a_mixed_phrase_needs_a_local_discriminator(code, label):
    noun = PAPER[code]
    flow = paper(f"{label} {noun}", f"blue {noun}", "else")
    menu = offered(flow, code + "-IN")
    text = f"{BLUE[code]} {noun}"
    saved = await answer(flow, code + "-IN", text, option="b1" if menu else None)
    assert (len(menu or ()), saved["trace"][-1]) == (2, "p1")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("style", ["bare", "single", "unique", "native", "native_noun"])
async def test_shared_word_does_not_prevent_a_more_informative_answer(code, style):
    noun = PAPER[code] if style == "native_noun" else "sheet"
    flow = paper("red/" + noun, "blue/" + noun, "else")
    text = {
        "bare": noun, "unique": "blue", "single": "blue sheet",
        "native": f"{BLUE[code]} sheet", "native_noun": f"{BLUE[code]} {noun}",
    }[style]
    choice = "b1" if style.startswith("native") else None
    saved = await answer(flow, code + "-IN", text, option=choice)
    if style == "bare":
        assert saved["awaiting"] == "slot"
    else:
        assert saved["trace"][-1] == "p1" and saved.get("answered_option") == "b1"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("signal", ["complaint", "hold", "clarify", "question", "correct"])
async def test_inferred_hub_does_not_save_the_complaint_as_a_correction(code, signal):
    cfg = correction(code)
    flow = paper("yes", "no", "correction", "else", config=cfg)
    text = {
        "complaint": f"I dislike this {THICK[code]} material",
        "hold": f"Wait before choosing {THICK[code]}",
        "clarify": f"Please repeat {THICK[code]}",
        "question": f"Did you mention {THICK[code]}?",
        "correct": f"Change it to {THICK[code]}",
    }[signal]
    saved = await answer(flow, code + "-IN", text, signal=None if signal == "correct" else signal)
    if signal == "correct":
        assert saved["trace"][-1] == "p2" and saved["slots"]["style"] == "thick"
    else:
        assert saved["awaiting"] == "slot" and "style" not in saved["slots"]


def authored_choices(labels):
    return {"answerOptions": [
        {"id": f"b{i}", "to": f"p{i}", "meaning": label}
        for i, label in enumerate(labels)
    ]}


@pytest.mark.parametrize("code", LANGUAGES)
@pytest.mark.parametrize("shared", [True, False])
async def test_repeating_an_authored_choice_does_not_reopen_its_own_target(
    monkeypatch, code, shared,
):
    labels = ["orange", "cerulean", "indigo"]
    flow = paper(*labels, "else", config=authored_choices(labels))
    if shared:
        flow["edges"][3]["to"] = "p1"
        flow["nodes"][1]["config"]["answerOptions"][2]["to"] = "p1"
    session = PaperSession(monkeypatch, flow, code + "-IN")
    try:
        await session.turn("Start the art lesson")
        first = await session.turn("cerulean", option=None)
        assert first["trace"][-1] == "p1"
        await session.turn("cerulean", option="b1")
        events = session.brain._recorder.events
        assert not any(kind == "workflow_reopened_after_closing" for kind, _ in events)
    finally:
        await session.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("target", ["hi", "en"])
@pytest.mark.parametrize("arm", ["fresh", "inferred", "authored"])
async def test_prefetch_requires_the_live_language_even_when_the_menu_is_retained(
    monkeypatch, code, target, arm,
):
    labels = ["orange", "blue", "purple"]
    cfg = authored_choices(labels) if arm == "authored" else {}
    session = PaperSession(monkeypatch, paper(*labels, "else", config=cfg), code + "-IN")
    brain = session.brain
    try:
        await session.turn("Start a paper project")
        assert brain._pending_hub_options
        text = ("Please choose the navy shade for my sketch" if target == "en"
                else "मेरे लिए नीले रंग का कागज लेना है")
        original = session.model.generate
        seen = []

        async def generate(messages, **kw):
            prompt = str(messages)
            if "Conversation language" in prompt:
                seen.append(brain._conversation_language)
            # The synthetic decision can pick a colour when given the
            # current language and the colour list together.
            can_pick = (target + "-IN" in prompt and
                        ("says: blue" in prompt or "b1 = blue" in prompt))
            session.model._decisions = [dict(
                confidence=.99, next_action="continue_workflow", option="b1" if can_pick else None,
            )]
            return await original(messages, **kw)

        monkeypatch.setattr(session.model, "generate", generate)
        if arm != "fresh":
            brain._start_decision_prefetch(text_override=text)
            assert brain._decision_prefetch
            await brain._decision_prefetch[1]
            assert seen == [code + "-IN"]
        result = await session.turn(text, detected=target + "-IN")
        assert brain._conversation_language == target + "-IN"
        assert (seen[-1], result["trace"][-1]) == (target + "-IN", "p1")
    finally:
        await session.finish()


NATIVE_ACKS = "native_acknowledgements"
SAVED = "latency_filler_cue_selection"


@pytest.mark.parametrize("enabled", [None, False, True])
def test_the_tenant_form_can_save_other_changes_without_a_bot_permission(enabled):
    from types import SimpleNamespace

    from backend.serializers import serialize_tenant_settings
    from shared.orchestration.naturalness import validate_human_speech

    # Settings.tsx returns the whole editable form, including its sparse
    # humanSpeech payload. Earlier versions could persist this key here.
    stored = {"filler_words": True, SAVED: {"te": {"primary": "hmm"}}}
    if enabled is not None:
        stored[NATIVE_ACKS] = enabled
    untouched = deepcopy(stored)
    form = serialize_tenant_settings(SimpleNamespace(
        tenant_id="ink", display_name="Workshop", timezone="UTC", default_languages=[],
        human_speech=stored, branding={}, holidays=[], business_hours={}, notifications={},
        security={}, retention_days=10,
    ))
    assert form["humanSpeechEffective"][NATIVE_ACKS] is False
    assert form["humanSpeechSources"][NATIVE_ACKS] == "platform"
    assert validate_human_speech({NATIVE_ACKS: True}, tenant=True)
    assert untouched == stored and form["humanSpeech"][SAVED] == stored[SAVED]
    assert not validate_human_speech(form["humanSpeech"], existing=stored, tenant=True)


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("source", ["bot", "tenant"])
def test_resolved_cache_cannot_upgrade_a_tenant_to_a_bot_permission(code, source):
    from shared.bot_config import ResolvedBotConfig
    from shared.orchestration.naturalness import SpeechNaturalnessPlanner

    # A d96b7566 resolver could write either source. This is the same
    # snapshot round trip and constructor as a warm call, without Redis.
    original = ResolvedBotConfig(
        "craft", "draft", "Print preview", "v1", True,
        human_speech={
            NATIVE_ACKS: True, SAVED: {code: {"primary": "confirm", "alternates": ["hmm"]}},
        },
        human_speech_sources={NATIVE_ACKS: source},
    )
    result = ResolvedBotConfig.from_json(original.to_json())
    planner = SpeechNaturalnessPlanner(result.human_speech, config_sources=result.human_speech_sources)
    cue = planner.plan_latency_cue(language=code, context="confirm", turn_index=2)
    assert cue.cue_ids[0] == ("confirm" if source == "bot" else "hmm")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("override", [None, False, True])
def test_saved_native_cues_do_not_escape_their_bot_even_if_reordered(code, override):
    from shared.orchestration.naturalness import (
        LATENCY_CUE_CONTEXTS, SpeechNaturalnessPlanner, resolve_human_speech_with_sources,
    )

    options = ["positive_ack", "confirm", "oh", "hmm"]
    for rotation in permutations(options):
        tenant = {
            NATIVE_ACKS: True,
            SAVED: {code: {"primary": rotation[0], "alternates": list(rotation[1:])}},
        }
        bot = {} if override is None else {NATIVE_ACKS: override}
        untouched = deepcopy(tenant)
        effective, sources = resolve_human_speech_with_sources(tenant, bot)
        planner = SpeechNaturalnessPlanner(effective, config_sources=sources)
        assert tenant == untouched
        assert planner.native_acknowledgements is (override is True)
        if override:
            assert planner.cue_selection_for(code) == tenant[SAVED][code]
        else:
            for context in LATENCY_CUE_CONTEXTS:
                cue = planner.plan_latency_cue(language=code, context=context, turn_index=2)
                assert cue.cue_ids == ["hmm"]


def tool_preface(brain, text):
    from voice_runtime.language_follow import native_field_pending

    return brain._naturalness.plan_turn(
        language=brain._conversation_language, identity=brain._active_identity(), turn_index=4,
        route_kind="tool", critical=True,
        critical_reason="tool_result", allow_safe_tool_preface=True, caller_text=text,
        exact_pending=native_field_pending(brain),
    ).has_preface


def native_delay():
    from tests.unit.test_latency_filler import make_brain, _FillerStub

    stub = _FillerStub()
    b = make_brain(stub, human_speech={
        NATIVE_ACKS: True, "latency_filler_ladder": True, "latency_fillers": True,
        "latency_cue_probability": 1., "tool_ack_probability": 1., "filler_words": True,
    })
    b._config.languages = [code + "-IN" for code in LANGUAGES]
    b._caller_language_confirmed = True
    return b, stub


@pytest.mark.parametrize("active", CALENDARS)
@pytest.mark.parametrize("detected", LANGUAGES)
async def test_recognised_calendar_day_stays_critical_while_a_switch_is_pending(active, detected):
    b, stub = native_delay()
    b._conversation_language = active + "-IN"
    value = {**MONDAY, "hi": "कल", "en": "tomorrow"}[detected]
    try:
        assert dates.parse_day(dates.extract_day(value, TODAY), TODAY).value > TODAY
        await b._maybe_switch_language(value, detected + "-IN")
        assert b._conversation_language == active + "-IN"
        await b._arm_latency_filler(value)
        assert (bool(stub.arms), tool_preface(b, value)) == (False, False)
    finally:
        await b.cleanup()


THOUSANDS = native(
    "యాభై వేలు", "ಐವತ್ತು ಸಾವಿರ", "അമ്പതിനായിരം", "ஐம்பதாயிரம்", "પચાસ હજાર",
)
STREET = native(
    "గులాబీ వీధి పూల నగరం", "ಗುಲಾಬಿ ಬೀದಿ ಹೂ ನಗರ", "റോസ് വീഥി പൂ നഗർ",
    "ரோஜா தெரு பூ நகர்", "ગુલાબ શેરી ફૂલ નગર",
)


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["clock", "value", "security", "local", "ordinary"])
async def test_delayed_and_lookup_words_agree_on_critical_native_turns(code, case):
    b, stub = native_delay()
    b._conversation_language = code + "-IN"
    text = {
        "clock": "five pm", "value": THOUSANDS[code], "security": "P. I. N.",
        "local": TOMORROW[code] + " " + MORNING[code], "ordinary": BLUE[code],
    }[case]
    try:
        if case == "clock":
            assert dates.normalize_time(dates.parse_time(dates.extract_time(text))) == "17:00"
        await b._arm_latency_filler(text)
        expected = case == "ordinary"
        assert (bool(stub.arms), tool_preface(b, text)) == (expected, expected)
    finally:
        await b.cleanup()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("field", ["address", "spoken_day", "number", "paper"])
async def test_the_actual_waiting_field_suppresses_voiced_fillers(monkeypatch, code, field):
    from tests.unit.test_latency_filler import _FillerStub
    from tests.unit.test_multilingual_platform_review_r2 import filler_planner

    text = STREET[code] if field == "address" else BLUE[code]
    if field == "address":
        flow = paper("later", "else", config={
            "prompt": "Where should we deliver the art materials?",
            "elseIsAnswer": True, "captureVariable": "new_address", "semanticCapture": True,
        })
        flow["nodes"][0]["config"] = {"semanticSlots": "jeeves_address_v1"}
    else:
        flow = paper("", kind="ask", config={
            "variable": "paper", "entity": {"dataType": "text" if field == "paper" else field},
        })
    session = PaperSession(monkeypatch, flow, code + "-IN")
    try:
        assert (await session.turn("Start a printing project"))["awaiting"] == "slot"
        b = session.brain
        b._naturalness = filler_planner(True)
        stub = b._latency_filler = _FillerStub()
        await b._arm_latency_filler(text)
        expected = field == "paper"
        assert (bool(stub.arms), tool_preface(b, text)) == (expected, expected)
    finally:
        await session.finish()


@pytest.mark.parametrize("old,new", permutations(LANGUAGES, 2))
async def test_preserved_owner_and_dispatched_tool_are_retired_on_a_locale_change(old, new):
    from tests.unit.test_latency_filler import make_brain, make_filler
    from voice_runtime import language_follow
    from voice_runtime.frames import FillerAudioOwner, FillerClearFrame

    filler = make_filler(delay_ms=3000)
    b = make_brain(filler, human_speech={
        NATIVE_ACKS: True, "tool_ack_probability": 1., "filler_words": True,
    })
    b._conversation_language = old + "-IN"
    b._config.languages = [old + "-IN", new + "-IN"]
    retired = FillerAudioOwner(10)
    second = FillerAudioOwner(11)
    planner = b._naturalness
    b._turn_speech_plan = planner.plan_turn(
        language=b._conversation_language, identity=b._active_identity(), turn_index=2, route_kind="tool",
        critical=True, critical_reason="tool_result", allow_safe_tool_preface=True, caller_text="ink",
    )
    try:
        assert b._turn_speech_plan.has_preface
        filler._output_owners.append(retired)
        await filler._cut("tts_audio", preserve=retired)
        assert not retired.cancelled
        filler._output_owners.append(second)
        await language_follow._speak_in(b, new + "-IN")
        assert retired.cancelled and second.cancelled
        assert sorted(frame.owner.turn_id for frame, _ in filler.pushed
                      if isinstance(frame, FillerClearFrame)) == [10, 11]
        assert not b._consume_speech_preface()
        await filler.arm(turn_id=12, gender="female", language=old + "-IN")
        assert filler._armed is None
        await filler.arm(turn_id=13, gender="female", language=new + "-IN")
        assert filler._armed.language == new + "-IN"
    finally:
        await filler.cancel()
        await b.cleanup()


@pytest.mark.parametrize("code", CALENDARS)
async def test_switch_while_an_old_arm_waits_for_its_clear(code):
    from tests.unit.test_latency_filler import make_brain, make_filler
    from voice_runtime import language_follow
    from voice_runtime.frames import FillerAudioOwner, FillerClearFrame

    filler = make_filler(delay_ms=3000)
    brain = make_brain(filler, human_speech={NATIVE_ACKS: True})
    brain._conversation_language = code + "-IN"
    held, release = asyncio.Event(), asyncio.Event()

    async def pending_clear(frame, *_a, **_k):
        if isinstance(frame, FillerClearFrame):
            held.set()
            await release.wait()

    filler.push_frame = pending_clear
    filler._output_owners.append(FillerAudioOwner(8))
    old = asyncio.create_task(filler.arm(turn_id=9, gender="female", language=code + "-IN"))
    try:
        await asyncio.wait_for(held.wait(), timeout=2)
        await language_follow._speak_in(brain, "en-IN")
        await filler.arm(turn_id=10, gender="female", language="en-IN")
        release.set()
        await asyncio.wait_for(old, timeout=2)
        assert (filler._armed.turn_id, filler._armed.language) == (10, "en-IN")
    finally:
        release.set()
        await asyncio.gather(old, return_exceptions=True)
        await filler.cancel()
        await brain.cleanup()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("allowance", [0, 1, 2])
@pytest.mark.parametrize("kind", ["shared", "ordinary", "question"])
async def test_unanswered_statement_obeys_authored_miss_limit_even_with_a_shared_noun(
    code, allowance, kind,
):
    flow = paper("red/sheet", "blue/sheet", "else", config={"answerMaxMisses": allowance})
    value = {"ordinary": "I need a different tone", "shared": "I need a different sheet",
             "question": "Can you show a sheet?"}[kind]
    state = await answer(flow, code + "-IN", value, option=None, repeats=allowance + 1,
                         signal="question" if kind == "question" else None)
    if kind == "question":
        assert state["awaiting"] == "slot" and not state["node_retries"].get("slot")
    else:
        assert state["trace"][-1] == "p2"


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("kind", ["before", "after", "exact", "am_conflict"])
async def test_a_clock_deadline_is_not_the_exact_appointment(booking_form, code, kind):
    time = {
        "before": f"before {EVENING[code]} 5 {HOUR[code]}", "after": "after 6 PM",
        "exact": f"{EVENING[code]} 5 {HOUR[code]}", "am_conflict": f"{EVENING[code]} 5 AM",
    }[kind]
    result = await book_case(booking_form, code, f"{TOMORROW[code]} {time}")
    if kind == "exact":
        assert result["slots"].get("time") == "17:00"
    else:
        assert result["awaiting"] == "slot" and not result["slots"].get("time")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("orthography", ["standard", "decomposed"])
async def test_same_day_is_critical_with_either_unicode_spelling(code, orthography):
    word = PLUS_TWO[code]
    if orthography == "decomposed":
        word = unicodedata.normalize("NFD", word)
        if code == "ml":
            word = word.replace("ൾ", "ള്\u200d")
    b, stub = native_delay()
    b._conversation_language = code + "-IN"
    try:
        day = dates.parse_day(dates.extract_day(word, TODAY), TODAY).value
        assert day == date(2031, 1, 4)
        await b._arm_latency_filler(word)
        assert (bool(stub.arms), tool_preface(b, word)) == (False, False)
    finally:
        await b.cleanup()


@pytest.mark.parametrize("code", CALENDARS)
async def test_stale_graph_even_with_prefetch_still_reoffers_before_updating(monkeypatch, code):
    session = PaperSession(monkeypatch, paper("orange", "blue", "purple", "else"), code + "-IN")
    b = session.brain
    try:
        await session.turn("Open a paper project")
        assert b._pending_hub_options[1]["id"] == "b1"
        phrase = f"{BLUE[code]} {THICK[code]}"
        session.model._decisions = [dict(confidence=.99, next_action="continue_workflow", option="b1")]
        b._start_decision_prefetch(text_override=phrase)
        assert b._decision_prefetch is not None
        await b._decision_prefetch[1]
        replacement = paper("maroon", "jade", "correction", "else", config=correction(code))
        replacement["version"] = 3
        session.flow = replacement
        monkeypatch.setattr(workflow, "load_workflow_definition", lambda *_a, **_kw: replacement)
        result = await session.turn(phrase, option="b1")
        assert result["awaiting"] == "slot" and not result["node_retries"].get("slot")
        assert "style" not in result["slots"]
        assert b._pending_hub_edges.context["key"][0].endswith(":v3")
        assert "jade" in b._pending_hub_options[1]["meaning"]
        assert (await session.turn("jade", option="b1"))["trace"][-1] == "p1"
    finally:
        await session.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["duplicate", "two_days", "deadline", "typo", "initial", "mixed", "refused"])
async def test_unsafe_visit_has_no_partial_capture(booking_form, code, case):
    day = TOMORROW[code]
    text = {
        "duplicate": f"{day} 5 PM 5 PM",
        "two_days": f"{day}, {PLUS_TWO[code]} 5 PM",
        "deadline": f"{day} by 5 PM",
        "initial": f"x{SEP[code][1:]} 9 {lang.get(code).date_words[0]} 5 PM",
        "typo": f"Septembru 9 {lang.get(code).date_words[0]} 5 PM",
        "mixed": "tomorrow 5 AM evening",
        "refused": f"{day} 5 PM no",
    }[case]
    result = await book_case(booking_form, code, text)
    assert result["awaiting"] == "slot"
    assert not any(result["slots"].get(k) for k in ("day", "clock", "clock_pending", "iso", "time"))
