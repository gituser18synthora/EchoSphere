"""Synthetic short replies through the shared readers, barge-in and closing paths."""
import unicodedata
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import Frame, TranscriptionFrame, UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame
from pipecat.turns.types import ProcessFrameResult

from shared.orchestration import deterministic_answers as answers
from shared.orchestration import lang
from shared.orchestration.router import classify_user_signal, is_bare_hmm
from tests.closing_playback import finish_playback
from tests.unit.test_agentic_orchestration import _AgenticLLMStub
from tests.unit.test_barge_in_acknowledgements import elapsed  # noqa: F401
from tests.unit.test_barge_in_short_finals import final, interim, make, overlap
from tests.unit.test_caller_request_runtime import assert_request, request
from tests.unit.test_closing_lifecycle import REASONS, begin_with_audio, call, events, interrupt, spoken
from tests.unit.test_deterministic_answers import _Workflows, _brain, _pause_at, _result
from tests.unit.test_turn_contact_rule import StubBrain
from tests.unit.test_workflow_closing import DOWN, cleanup, endings, short_close_grace  # noqa: F401
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.transcript_gate import resolve_allowed_languages


def test_all_supported_packs_are_registered_in_order():
    assert lang.codes() == ("hi", "en", "ml", "ta", "te", "mr", "gu", "pa", "kn", "bn", "ur", "or")
    assert lang.union("bare_yes").isdisjoint(lang.union("bare_no"))


@pytest.mark.parametrize("pack", lang.packs(), ids=lambda p: p.code)
def test_hello_spellings_are_contacts_in_their_own_pack(pack):
    # A shared script can hide a missing entry when only the union is checked.
    assert pack.hello_words <= pack.contact_words <= pack.attention_words
    for word in pack.hello_words:
        for text in (word, f"{word} {word}"):
            assert answers.hello_only(text)
            assert answers.attention_only(text)
            assert answers.contact_check_only(text)


@pytest.mark.parametrize("word", [
    pytest.param(word, id=f"{pack.code}-{index}")
    for pack in lang.packs() for index, word in enumerate(sorted(pack.hello_words))
])
async def test_each_hello_final_after_recent_speech_is_held(elapsed, word):
    held = AsyncMock()
    strategy = WordConfirmedBargeInStrategy(
        on_contact_check=held, short_final_context=StubBrain("choice")._short_barge_in_context,
    )
    await overlap(strategy)
    elapsed[0] = 0.25
    await strategy.process_frame(VADUserStoppedSpeakingFrame())
    elapsed[0] = 0.35
    assert await strategy.process_frame(final(word)) == ProcessFrameResult.CONTINUE
    held.assert_awaited_once_with()


@pytest.mark.parametrize("pack", lang.packs(), ids=lambda p: p.code)
def test_short_reply_lexicons_are_consistent(pack):
    yes = pack.bare_yes.union(pack.affirm_tokens, pack.leading_affirm_tokens)
    assert yes.isdisjoint(pack.bare_no.union(pack.no_tokens))
    assert pack.contact_words <= pack.attention_words
    assert pack.agreement_words <= pack.bare_yes
    # Word sets only. The regex fields can intentionally match several words.
    for field in (
        "bare_yes", "bare_no", "agreement_words", "attention_words", "contact_words",
        "thanks_words", "farewell_words", "courtesy_words", "fillers", "lead_in_words",
        "intensifier_words", "copula_words", "polite_words", "closing_extra_words",
    ):
        for word in getattr(pack, field):
            assert unicodedata.is_normalized("NFC", word), (field, word)
            assert answers._tokens(word) == [word], (field, word)


@pytest.mark.parametrize("yes, no, listen, hello, thanks, bye, phrase", [
    pytest.param("అవును", "లేదు", "చెప్పండి", "హలో", "ధన్యవాదాలు", "బై", "సరే సరే", id="te"),
    pytest.param("होय", "नाही", "सांगा", "हॅलो", "आभारी", "ठेवतो", "ठीक आहे", id="mr"),
    pytest.param("હા", "ના", "બોલો", "હેલો", "આભાર", "આવજો", "ઠીક છે", id="gu"),
    pytest.param("ਹਾਂ", "ਨਹੀਂ", "ਦੱਸੋ", "ਹੈਲੋ", "ਧੰਨਵਾਦ", "ਬਾਏ", "ਹਾਂਜੀ ਠੀਕ ਹੈ", id="pa"),
    pytest.param("ಹೌದು", "ಇಲ್ಲ", "ಹೇಳಿ", "ಹಲೋ", "ಧನ್ಯವಾದ", "ಬೈ", "ಸರಿ ಸರಿ", id="kn"),
    pytest.param("হ্যাঁ", "না", "বলুন", "হ্যালো", "ধন্যবাদ", "বাই", "ঠিক আছে", id="bn"),
    pytest.param("ہاں", "نہیں", "بتائیے", "ہیلو", "شکریہ", "بائے", "ٹھیک ہے", id="ur"),
    pytest.param("ହଁ", "ନା", "କୁହନ୍ତୁ", "ହେଲୋ", "ଧନ୍ୟବାଦ", "ବାଏ", "ଠିକ୍ ଅଛି", id="or"),
    pytest.param("അതെ", "ഇല്ല", "പറയൂ", "ഹലോ", "നന്ദി", "ബൈ", "ശരി ശരി", id="ml"),
    pytest.param("ஆம்", "இல்லை", "சொல்லுங்க", "ஹலோ", "நன்றி", "பை", "சரி சரி", id="ta"),
])
def test_short_replies(yes, no, listen, hello, thanks, bye, phrase):
    for word, polarity in ((yes, "yes"), (no, "no")):
        assert answers.acknowledgement_only(word)
        assert answers.yes_no_polarity(word) == polarity
        assert answers.resolve_short_answer(word, "yes_no").value == polarity
        assert not answers.reaction_only(word)
    for word in (listen, hello, thanks, bye):
        assert answers.yes_no_polarity(word, with_thanks=True) is None
        assert answers.attention_only(word) == (word in (listen, hello))
        assert answers.contact_check_only(word) == (word == hello)
        assert answers.thanks_only(word) == (word in (thanks, bye))
        assert not answers.acknowledgement_only(word)
    assert answers.contact_check_only(hello + "?")
    for word in (yes, listen, hello, thanks, bye, phrase):
        assert answers.closing_reaction(word), word
    assert not answers.closing_reaction(no)


@pytest.mark.parametrize("hum", ["ఊ", "हं", "હં", "ਹੂੰ", "ಹ್ಮ್", "হুঁ", "ہمم", "ହୁଁ", "ഉം", "ம்"])
def test_listening_hums_are_acknowledgements(hum):
    assert is_bare_hmm(hum)
    assert answers.acknowledgement_only(hum)
    assert not answers.contact_check_only(hum)


@pytest.mark.parametrize("text, word", [
    ("థాంక్ యూ", "thanks"), ("గుడ్ బై", "bye"), ("थँक यू", "thanks"),
    ("થેન્ક યુ", "thanks"), ("મૂકું છું", "bye"),
    ("ਥੈਂਕ ਯੂ", "thanks"), ("ਰੱਬ ਰਾਖਾ", "bye"), ("ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "namaste"),
    ("ಥ್ಯಾಂಕ್ ಯು", "thanks"), ("ಬೈ ಬೈ", "bye"),
    ("থ্যাংক ইউ", "thanks"), ("বাই বাই", "bye"),
    ("تھینک یو", "thanks"), ("خدا حافظ", "bye"), ("السلام علیکم", "namaste"),
    ("താങ്ക് യൂ", "thanks"), ("ബൈ ബൈ", "bye"),
    ("தேங்க் யூ", "thanks"), ("பை பை", "bye"),
])
def test_reaction_phrases_fold_to_one_category(text, word):
    assert answers._reaction_tokens(text) == [word]
    assert answers.attention_only(text) == (word == "namaste")
    assert not answers.contact_check_only(text)
    assert answers.thanks_only(text) == (word in ("thanks", "bye"))


def test_bengali_contact_and_telugu_agreement():
    assert answers.contact_check_only("শুনছেন")
    assert answers.yes_no_polarity("మంచిది") == "yes"
    assert answers.yes_no_polarity("మంచిది", agreement=False) is None


@pytest.mark.parametrize("polite, no", [("ਜੀ", "ਨਹੀਂ"), ("جی", "نہیں")])
def test_politeness_does_not_reverse_a_no(polite, no):
    assert answers.yes_no_polarity(polite) == "yes"
    assert answers.yes_no_polarity(f"{polite} {no}") == "no"


@pytest.mark.parametrize("text", ["हो.", "हो हो."])
def test_marathi_yes_is_a_whole_reply(text):
    assert answers._reaction_tokens(text) == ["haan"]
    assert answers.yes_no_polarity(text) == "yes"
    assert answers.acknowledgement_only(text)


@pytest.mark.parametrize("text", [
    "आप ठीक हो।", "हाँ सुन रहे हो तो बताइए।", "हाँ बोला था।", "भैया बोला तो ठीक है।",
])
def test_hindi_sentences_keep_their_handover_reading(text):
    assert answers._reaction_tokens(text) == answers._tokens(text)
    assert answers.yes_no_polarity(text) is None
    assert answers.yes_no_polarity(text, with_thanks=True) is None
    assert classify_user_signal(text) is None
    assert not answers.acknowledgement_only(text)
    assert not answers.attention_only(text)
    assert not answers.contact_check_only(text)
    assert not answers.thanks_only(text)
    assert not answers.closing_reaction(text)


@pytest.mark.parametrize("text", ["సరే సరే", "चालेल चालेल", "બરાબર બરાબર"])
async def test_listening_does_not_cut_by_word_count_or_duration(elapsed, text):
    strategy = make()
    await overlap(strategy)
    elapsed[0] = .3
    assert await strategy.process_frame(interim(text)) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.CONTINUE
    elapsed[0] = 2
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.CONTINUE
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize("text", ["हेलो", "హలో", "हॅलो", "હેલો"])
async def test_hello_reports_contact_without_cutting_the_bot(elapsed, text):
    contact = AsyncMock()
    strategy = make(on_contact_check=contact, short_final_context=lambda _: "attention")
    await overlap(strategy)
    elapsed[0] = .3
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.CONTINUE
    contact.assert_awaited_once_with()
    elapsed[0] = 2
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.CONTINUE
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize("locale, text", [
    ("te-IN", "ధన్యవాదాలు"), ("te-IN", "సరే"), ("te-IN", "సరే ధన్యవాదాలు"),
    ("gu-IN", "આભાર"), ("gu-IN", "ઓકે"), ("gu-IN", "ઠીક છે આભાર"),
    ("bn-IN", "ধন্যবাদ"), ("bn-IN", "ওকে"), ("bn-IN", "ঠিক আছে ধন্যবাদ"),
])
async def test_reaction_after_played_goodbye_keeps_one_close_without_a_decision(locale, text):
    brain, flow, _ = call()
    try:
        # The closing harness defaults to a Hindi-only bot and Hindi STT.
        brain._config.languages.append(locale)
        brain._allowed_stt_languages = resolve_allowed_languages({}, brain._config.languages)
        await begin_with_audio(brain, "decision")
        await interrupt(brain, "grace")
        frame = TranscriptionFrame(text=text, user_id="caller", timestamp="t", language=locale)
        await brain.process_frame(frame, DOWN)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        assert not events(brain, "stt_segment_rejected")
        if brain._pending_segments:
            await brain._consume_pending_turn()
        if brain._generation is not None:
            await brain._generation
        assert events(brain, "closing_retained") == [{"close": "decision", "by": "reaction"}]
        brain._take_decision.assert_not_called()
        assert not flow.calls
        assert len(spoken(brain)) == 1
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS["decision"]]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text, farewell", [
    ("ok bye", True), ("okay bye", True), ("ठीक है, बाय", True), ("ठीक है, थैंक यू", False),
])
async def test_answer_options_leave_a_farewell_to_the_decision_but_keep_thanks(text, farewell):
    assert answers.yes_no_polarity(text) is None
    assert answers.yes_no_polarity(text, with_thanks=True) == (None if farewell else "yes")
    llm = _AgenticLLMStub([{
        "next_action": "answer", "confidence": .98, "caller_request": request("end_call", text),
    }])
    flow = _Workflows([_result()])
    brain = _brain(llm, flow)
    try:
        _pause_at(brain, hub=["affirm", "refusal"])
        brain._pending_hub_options = [{"id": "yes", "meaning": "agrees"}, {"id": "no", "meaning": "declines"}]
        await brain._handle_turn(text)
        if farewell:
            assert len(llm.generate_calls) == 1
            assert_request(brain, "end_call")
            assert not flow.calls
            await finish_playback(brain)
            assert [end.reason for end in endings(brain)] == [REASONS["hangup"]]
        else:
            assert not llm.generate_calls
            assert [turn["signal"] for turn in flow.calls] == ["affirm"]
    finally:
        await cleanup(brain)
