"""Round four. All utterances and workflows are synthetic print-shop fixtures.

Exercise local readers, actual turn handlers, in-memory graphs and scripted
recognition and decisions. No external service, saved speech or recording.
"""

import asyncio
import unicodedata
from itertools import permutations

import pytest

from shared.orchestration.router import classify_user_signal
from tests.unit.test_language_bot_independent_review import (
    CALENDARS, LANGUAGES, PaperSession, answer, booking_form, paper, reread,
)
from tests.unit.test_multilingual_platform_review_r2 import (
    BLUE, EVENING, HOUR, MONDAY, MORNING, PAPER, THICK, correction, filler_planner, native,
)
from tests.unit.test_multilingual_platform_review_r3 import (
    TOMORROW, authored_choices, native_delay, tool_preface,
)


# A Hindi turn transcribed phonetically in another supported alphabet.
# The check is what reaches the ordinary yes/no workflow, including the
# case where the first spelling is already enough to answer the question.
HINDI = {
    "courtesy": ("हाँ जी", native("హా జీ", "ಹಾಂ ಜೀ", "ഹാ ജി", "ஹா ஜி", "હાં જી"), "p0"),
    "negative": ("नहीं", native("నహీ", "ನಹೀ", "നഹീ", "நஹீ", "નહીં"), "p1"),
    "agreement": ("ठीक है", native("ఠీక్ హై", "ಠೀಕ್ ಹೈ", "ഠീക് ഹൈ", "தீக் ஹை", "ઠીક હૈ"), "p0"),
}


@pytest.mark.parametrize("label", CALENDARS)
@pytest.mark.parametrize("case", HINDI)
async def test_cross_script_hindi_rescue_keeps_the_answer(label, case):
    target, spellings, destination = HINDI[case]
    heard, _, _ = await reread("hi", label, spellings[label], target)
    state = await answer(paper("yes", "no", "else"), "hi-IN", heard[0],
                         signal=classify_user_signal(heard[0]), judged=False)
    assert state["trace"][-1] == destination


@pytest.mark.parametrize("source,target", permutations(CALENDARS, 2))
@pytest.mark.parametrize("candidate", ["new_value", "keep_value"])
async def test_native_numeric_guard_and_rescue_are_both_live(source, target, candidate):
    from tests.unit.test_multilingual_platform_review_r2 import PARCEL

    left = PARCEL[source] + " 57"
    right = PARCEL[target] + (" 67" if candidate == "new_value" else " 57")
    heard, calls, _ = await reread(target, source, left, right)
    assert calls == [target + "-IN"]
    assert heard == [left if candidate == "new_value" else right]


# All booking tests use the existing local clock at 2031-01-02 10:30.
EXCEPT = native("రేపు కాకుండా", "ನಾಳೆ ಬಿಟ್ಟು", "നാളെ ഒഴികെ", "நாளை தவிர", "કાલે સિવાય")
LIMIT = native(
    "రేపు సాయంత్రం 5 గంటలలోపు", "ನಾಳೆ ಸಂಜೆ 5 ಗಂಟೆಯೊಳಗೆ", "നാളെ വൈകിട്ട് 5 മണിക്കകം",
    "நாளை மாலை 5 மணிக்குள்", "કાલે સાંજે 5 વાગ્યા સુધીમાં",
)
DATE_NOUN = native("తేదీ", "ದಿನಾಂಕ", "തീയതി", "தேதி", "તારીખ")


def retry_without_capture(result):
    assert result["awaiting"] == "slot"
    assert not any(result["slots"].get(key) for key in ("day", "clock", "iso", "time", "clock_pending"))


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["except", "except_nfd", "refused", "bound", "limit", "onward", "deadline"])
async def test_visit_never_commits_an_exclusion_or_bound(booking_form, code, case):
    day = TOMORROW[code]
    text = {
        "except": EXCEPT[code],
        "except_nfd": unicodedata.normalize("NFD", EXCEPT[code] + " 6 PM"),
        "refused": day + " won't work",
        "bound": LIMIT[code],
        "limit": day + " 6 pm latest",
        "onward": day + " 5 pm onwards",
        "deadline": day + " by 6 pm",
    }[case]
    result = await answer(booking_form, code + "-IN", text, judged=False)
    retry_without_capture(result)


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("modifier", ["next month", "अगले महीने की", "Febuary", "February", ""])
async def test_the_mentioned_month_cannot_be_replaced_by_this_month(booking_form, code, modifier):
    text = f"{modifier} 9 {DATE_NOUN[code]}".strip()
    result = await answer(booking_form, code + "-IN", text, judged=False)
    if result["awaiting"] and modifier:
        retry_without_capture(result)
    else:
        assert result["slots"].get("iso") == ("2031-02-09" if modifier else "2031-01-09")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["noon", "conflict", "late_period", "conflicting_ampm", "exact", "end"])
async def test_period_is_neither_erased_nor_used_to_book_a_conflict(booking_form, code, case):
    tail = {
        "noon": "at noon", "conflict": "noon and 5 PM",
        "late_period": f"{EVENING[code]} 12 {HOUR[code]}",
        "conflicting_ampm": f"{MORNING[code]} 9 PM",
        "exact": "12 PM", "end": f"{EVENING[code]} 5 {HOUR[code]}",
    }[case]
    result = await answer(booking_form, code + "-IN", f"{TOMORROW[code]} {tail}", judged=False)
    if case in ("conflict", "late_period", "conflicting_ampm") or (case == "noon" and result["awaiting"]):
        retry_without_capture(result)
    else:
        slots = result["slots"]
        assert (slots.get("iso"), slots.get("time")) == ("2031-01-03", "17:00" if case == "end" else "12:00")


@pytest.mark.parametrize("code", LANGUAGES)
@pytest.mark.parametrize("verb", ["book", "schedule", "visit"])
async def test_an_infinitive_is_not_a_range(booking_form, code, verb):
    text = f"I want to {verb} tomorrow"
    result = await answer(booking_form, code + "-IN", text, judged=False)
    assert result["slots"].get("iso") == "2031-01-03"



@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("shape", ["short", "long", "conflict", "agrees", "shared", "normal_conflict"])
async def test_short_product_code_is_as_specific_as_a_colour(code, shape):
    flow = paper("A4/paper", "A3/paper", "else")
    text, option = {
        "short": ("A4", None),
        "long": ("I want A4 paper", None),
        "conflict": ("A4 paper", "b1"),
        "agrees": ("A4 paper", "b0"),
        "shared": ("paper", "b1"),
        "normal_conflict": ("amber paper", "b1"),
    }[shape]
    if shape == "normal_conflict":
        flow = paper("amber/paper", "blue/paper", "else")
    state = await answer(flow, code + "-IN", text, option=option)
    if shape in ("conflict", "shared", "normal_conflict"):
        assert state["awaiting"] == "slot"
    else:
        assert state["trace"][-1] == "p0"


WANT = native("కావాలి", "ಬೇಕು", "വേണം", "வேண்டும்", "જોઈએ")
CHANGE = native("మార్చండి", "ಬದಲಿಸಿ", "മാറ്റൂ", "மாற்றவும்", "બદલો")


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", [
    "want", "polite", "danda", "change", "english", "question", "complaint", "negative", "other",
])
async def test_replacement_reaches_the_right_attribute_even_if_model_gave_no_key(code, case):
    attr, noun = THICK[code], PAPER[code]
    desired = f"{BLUE[code]} {attr} {noun} {WANT[code]}"
    text = {
        "want": desired,
        "polite": desired + " please",
        "danda": desired + "।",
        "change": f"please {attr} {noun} {CHANGE[code]}",
        "english": f"change it to {attr}",
        "question": desired + "?",
        "complaint": f"I dislike that {attr} material",
        "negative": "not " + attr,
        "other": f"not {attr} but {BLUE[code]} {noun} {WANT[code]}",
    }[case]
    f = paper("yes", "no", "correction", "else", config=correction(code))
    state = await answer(f, code + "-IN", text, signal=case if case in ("question", "complaint") else None)
    if case in ("negative", "other", "question", "complaint"):
        assert "style" not in state["slots"]
    else:
        assert state["trace"][-1] == "p2" and state["slots"]["style"] == "thick"


@pytest.mark.parametrize("code", [*LANGUAGES, "mr"])
@pytest.mark.parametrize("case", ["aligned", "independent", "swapped", "independent_exact"])
async def test_same_authored_token_at_close_is_not_a_change(monkeypatch, code, case):
    labels = ["amber", "blue", "navy"]
    cfg = authored_choices(labels)
    opts = cfg["answerOptions"]
    if case.startswith("independent"):
        for index, opt in enumerate(opts):
            opt["id"] = f"opt{index}"
        if case == "independent":
            opts[0]["meaning"] = "Wants amber paper"
    if case == "swapped":
        opts[0]["id"], opts[1]["id"] = opts[1]["id"], opts[0]["id"]
    opts[1]["to"] = "p0"
    flow = paper(*labels, "else", config=cfg)
    flow["edges"][2]["to"] = "p0"
    session = PaperSession(monkeypatch, flow, code + "-IN")
    try:
        await session.turn("Start the printing project")
        first = await session.turn("amber", option=None)
        assert first["trace"][-1] == "p0"
        await session.turn("amber", option=opts[0]["id"])
        assert not any(k == "workflow_reopened_after_closing" for k, _ in session.brain._recorder.events)
    finally:
        await session.finish()


@pytest.mark.parametrize("code", LANGUAGES)
@pytest.mark.parametrize("case", ["question", "neutral", "hold"])
async def test_a_side_question_at_the_date_prompt_does_not_use_up_retries(
    monkeypatch, booking_form, code, case,
):
    session = PaperSession(monkeypatch, booking_form, code + "-IN")
    text, signal = {
        "question": ("Why do you need to know?", "question"),
        "neutral": ("Why is this important?", "question"),
        "hold": ("Please wait for a second before continuing", "hold"),
    }[case]
    try:
        first = await session.turn("Arrange a print review")
        assert first["awaiting"] == "slot"
        for _ in range(3):
            last = await session.turn(text, signal=signal)
        assert last["awaiting"] == "slot" and not last["node_retries"].get("slot")
    finally:
        await session.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("kind", ["negated", "conflict", "before"])
async def test_rejected_turn_can_be_followed_by_a_clear_new_appointment(
    monkeypatch, booking_form, code, kind,
):
    session = PaperSession(monkeypatch, booking_form, code + "-IN")
    try:
        await session.turn("Arrange a print review")
        day = TOMORROW[code]
        text = {"negated": f"not {day}, {MONDAY[code]}", "conflict": f"{day} 5 AM 6 PM",
                "before": f"{day} before 6 pm"}[kind]
        retry_without_capture(await session.turn(text))
        result = await session.turn(f"{MONDAY[code]} 4 pm")
        assert (result["slots"].get("iso"), result["slots"].get("time")) == ("2031-01-06", "16:00")
    finally:
        await session.finish()


def accepted_single_language_input(locale, text):
    from voice_runtime.transcript_gate import SegmentQuality, assess_transcript, resolve_allowed_languages

    quality = SegmentQuality(language=locale, language_probability=.96)
    assert assess_transcript(text, quality, resolve_allowed_languages({}, [locale])).accepted
    return text


@pytest.mark.parametrize("code", ["hi", "en", "mr"])
@pytest.mark.parametrize("other", CALENDARS)
async def test_an_unavailable_script_cannot_enable_inference_on_a_single_language_bot(
    monkeypatch, code, other,
):
    session = PaperSession(monkeypatch, paper("blue/paper", "red/paper", "else"), code + "-IN")
    session.brain._config.languages = [code + "-IN"]
    try:
        await session.turn("Set up a poster")
        assert not session.brain._pending_hub_options
        seen = []
        generate = session.model.generate

        async def capture(messages, **kw):
            offered = "says: " in str(messages)
            seen.append(offered)
            session.model._decisions = [dict(
                confidence=.99, next_action="continue_workflow", option="b1" if offered else None,
            )]
            return await generate(messages, **kw)

        monkeypatch.setattr(session.model, "generate", capture)
        text = accepted_single_language_input(code + "-IN", "please order paper " + PAPER[other])
        await session.turn(text)
        assert seen and not any(seen)
    finally:
        await session.finish()


@pytest.mark.parametrize("code", ["hi", "en", "mr"])
@pytest.mark.parametrize("other", CALENDARS)
async def test_a_material_in_another_alphabet_does_not_reinterpret_the_booking(
    booking_form, code, other,
):
    base = "I want to schedule a printing session tomorrow for "
    text = accepted_single_language_input(code + "-IN", base + PAPER[other])
    result = await answer(booking_form, code + "-IN", text, judged=False)
    assert result["slots"].get("iso") == "2031-01-03"


ACCOUNT = native("ఖాతా", "ಖಾತೆ", "അക്കൗണ്ട്", "கணக்கு", "ખાતું")
INITIALS = {
    "cvv": native("సి వి వి", "ಸಿ ವಿ ವಿ", "സി വി വി", "சி வி வி", "સી વી વી"),
    "pin": native("పి ఐ ఎన్", "ಪಿ ಐ ಎನ್", "പി ഐ എൻ", "பி ஐ என்", "પી આઈ એન"),
}
MONEY = native("రూపాయి", "ರೂಪಾಯಿ", "പണം", "பணம்", "રૂપિયા")


async def filler_permissions(active, label, text):
    b, stub = native_delay()
    b._conversation_language = active + "-IN"
    b._early_ack_ms = 300
    try:
        await b._maybe_switch_language(text, label + "-IN")
        await b._arm_latency_filler(text)
        armed = stub.arms[0] if stub.arms else {}
        return (b._conversation_language, bool(armed.get("acknowledgement")),
                bool(armed.get("allow_voiced")), bool(armed.get("allow_spoken")),
                tool_preface(b, text))
    finally:
        await b.cleanup()


@pytest.mark.parametrize("active,detected", permutations(CALENDARS, 2))
@pytest.mark.parametrize("kind", ["address", "account", "money", "date", "paper"])
async def test_native_filler_checks_the_input_during_a_pending_switch(active, detected, kind):
    from tests.unit.test_multilingual_platform_review_r2 import ADDRESS

    words = {"address": ADDRESS, "account": ACCOUNT, "money": MONEY, "date": TOMORROW,
             "paper": BLUE}
    status = await filler_permissions(active, detected, words[kind][detected])
    assert status[0] == active + "-IN"
    if kind == "paper":
        assert status[2] and status[4]
    else:
        assert not any(status[1:])


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("kind", ["cvv", "pin", "otp", "english", "same_address"])
async def test_native_security_initials_keep_slow_turns_quiet(code, kind):
    from tests.unit.test_multilingual_platform_review_r2 import ADDRESS, OTP

    text = {**{k: v[code] for k, v in INITIALS.items()}, "otp": OTP[code],
            "english": "C V V", "same_address": ADDRESS[code]}[kind]
    status = await filler_permissions(code, code, text)
    assert not any(status[1:])


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["inflected", "long_year", "explicit_year", "two_years"])
async def test_native_month_and_year_modifiers_survive_or_prompt_again(booking_form, code, case):
    from tests.unit.test_multilingual_platform_review_r2 import JAN

    july = native("జులైలో", "ಜೂಲೈನಲ್ಲಿ", "ജൂലായിൽ", "ஜுலையில்", "જુલાઈમાં")
    text, want = {
        "inflected": (f"{july[code]} 9 {DATE_NOUN[code]}", "2031-07-09"),
        "long_year": (f"next year {JAN[code]} 9", "2032-01-09"),
        "explicit_year": (f"{JAN[code]} 9 2032", "2032-01-09"),
        "two_years": (f"2032 {JAN[code]} 9 2033", None),
    }[case]
    result = await answer(booking_form, code + "-IN", text, judged=False)
    if want is None or (result["awaiting"] and case != "explicit_year"):
        retry_without_capture(result)
    else:
        assert result["slots"].get("iso") == want


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["clock", "weekday"])
async def test_hindi_day_or_hour_mislabel_survives_the_booking_path(booking_form, code, case):
    if case == "clock":
        first = native("పాంచ్ బజే", "ಪಾಂಚ್ ಬಜೆ", "പാഞ്ച് ബജേ", "பாஞ்ச் பஜே", "પાંચ બજે")
        prefix, second, want = "कल शाम ", "पाँच बजे", ("2031-01-03", "17:00")
    else:
        first = native("సోమవార్", "ಸೋಮವಾರ್", "സോമവാർ", "சோம்வார்", "સોમવાર")
        prefix, second, want = "", "सोमवार", ("2031-01-06", "")
    actual, calls, _ = await reread("hi", code, first[code], second)
    assert calls == ["hi-IN"]
    result = await answer(booking_form, "hi-IN", prefix + actual[0], judged=False)
    assert (result["slots"].get("iso"), result["slots"].get("time")) == want


@pytest.mark.parametrize("source", CALENDARS)
@pytest.mark.parametrize("with_choice", [False, True])
async def test_a_short_code_remains_specific_after_a_switch_to_english(monkeypatch, source, with_choice):
    s = PaperSession(monkeypatch, paper("A4/paper", "A3/paper", "else"), source + "-IN")
    try:
        await s.turn("Arrange the display")
        result = await s.turn("I would like A4 paper for my illustration", detected="en-IN",
                              option="b0" if with_choice else None)
        assert s.brain._conversation_language == "en-IN"
        assert result["trace"][-1] == "p0"
    finally:
        await s.finish()


@pytest.mark.parametrize("code", CALENDARS)
@pytest.mark.parametrize("case", ["after", "day"])
async def test_a_pending_time_keeps_the_right_day_through_a_retry(monkeypatch, booking_form, code, case):
    from tests.unit.test_multilingual_platform_review_r2 import PLUS_TWO

    s = PaperSession(monkeypatch, booking_form, code + "-IN")
    try:
        await s.turn("Arrange the display")
        first = await s.turn(f"{PLUS_TWO[code]} 8 {HOUR[code]}")
        assert first["slots"].get("clock_pending")
        turn = "after 6 pm" if case == "after" else f"{MONDAY[code]} or {TOMORROW[code]}"
        again = await s.turn(turn)
        assert again["awaiting"] == "slot" and again["slots"] == first["slots"]
        resolved = await s.turn(f"{MONDAY[code]} 6 PM")
        assert (resolved["slots"].get("iso"), resolved["slots"].get("time")) == ("2031-01-06", "18:00")
    finally:
        await s.finish()


@pytest.mark.parametrize("source,target", permutations(CALENDARS, 2))
@pytest.mark.parametrize("authored", [False, True])
async def test_mid_menu_reuse_requires_the_language_used_to_decide(
    monkeypatch, source, target, authored,
):
    from voice_runtime import language_follow

    labels = ["blue", "orange", "red"]
    cfg = authored_choices(labels) if authored else {}
    s = PaperSession(monkeypatch, paper(*labels, "else", config=cfg), source + "-IN")
    try:
        await s.turn("Arrange the display")
        b = s.brain
        text = "the sky shade"
        seen = []
        generate = s.model.generate

        async def capture(messages, **kw):
            if "Conversation language" in str(messages):
                seen.append(b._conversation_language)
            s.model._decisions = [dict(
                confidence=.99, next_action="continue_workflow",
                option="b0" if b._conversation_language == target + "-IN" else None,
            )]
            return await generate(messages, **kw)

        monkeypatch.setattr(s.model, "generate", capture)
        b._start_decision_prefetch(text_override=text)
        assert b._decision_prefetch
        await b._decision_prefetch[1]
        await language_follow._speak_in(b, target + "-IN")
        result = await s.turn(text)
        assert seen == [source + "-IN", target + "-IN"]
        assert result["trace"][-1] == "p0"
    finally:
        await s.finish()


@pytest.mark.parametrize("code", LANGUAGES)
@pytest.mark.parametrize("enabled", [False, True])
async def test_resumed_speech_owns_the_fragment_during_the_native_field_lookup(
    monkeypatch, code, enabled,
):
    """Stop at the first pending lookup or at generation if dispatch needs none."""
    import threading

    from pipecat.frames.frames import UserStartedSpeakingFrame
    from pipecat.processors.frame_processor import FrameDirection

    from shared.orchestration import workflow_engine
    from tests.unit.test_latency_filler import _FillerStub

    flow = paper("blue", "red", "else")
    session = PaperSession(monkeypatch, flow, code + "-IN")
    brain = session.brain
    loop = asyncio.get_running_loop()
    blocked = asyncio.Event()
    release = threading.Event()
    dispatch = None
    try:
        assert (await session.turn("Arrange the display"))["awaiting"] == "slot"
        brain._naturalness = filler_planner(enabled)
        brain._latency_filler = _FillerStub()

        def load(*args, **kwargs):
            loop.call_soon_threadsafe(blocked.set)
            if not release.wait(timeout=6):
                raise TimeoutError("Synthetic definition lookup was not released")
            return flow

        # In the control paths the reply already owns the fragment. Let the
        # same user start arrive before this reply has made any sound.
        real_handler = brain._handle_turn

        async def handle(text):
            blocked.set()
            if not release.is_set():
                await asyncio.to_thread(release.wait, 6)
            await real_handler(text)

        monkeypatch.setattr(workflow_engine, "load_workflow_definition", load)
        monkeypatch.setattr(brain, "_handle_turn", handle)
        session.model._decisions = [dict(confidence=.99, next_action="continue_workflow", option="b0")]
        brain._pending_segments.append("blue")
        await brain._schedule_finalize(0)
        dispatch = brain._finalize_task
        await asyncio.wait_for(blocked.wait(), timeout=3)
        await brain._on_user_started_speaking(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        release.set()
        await asyncio.wait_for(dispatch, timeout=3)
        generation = brain._generation
        if generation is not None and not generation.cancelled():
            await asyncio.wait_for(generation, timeout=3)
        state = await session.state()
        assert brain._turn_active
        assert state["awaiting"] == "slot" and state["status"] == "collecting"
        assert list(brain._pending_segments) == ["blue"]
    finally:
        release.set()
        if dispatch is not None and not dispatch.done():
            dispatch.cancel()
            await asyncio.gather(dispatch, return_exceptions=True)
        await session.finish()
