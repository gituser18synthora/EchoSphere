"""Synthetic checks of pickup, hearing replies and acknowledgements after a close."""
import unicodedata
from itertools import product
from unittest.mock import AsyncMock

import pytest

from shared.orchestration import deterministic_answers as answers
from shared.orchestration import lang
from shared.orchestration.decision_schema import ConversationDecision
from tests.closing_playback import finish_playback
from tests.unit.test_brain_turn_taking import make_brain
from tests.unit.test_pickup_greeting_recovery import greet, spoken
from tests.unit.test_remaining_runtime_corrections import probe_brain
from tests.unit.test_workflow_closing import cleanup, endings, short_close_grace  # noqa: F401
from tests.unit.test_workflow_closing_bounded import closed_call
from voice_runtime.brain import ConversationBrain


# Independent snapshots of the sets in brain.py at 4c1c282f. Build the old
# accepted inputs here so removing a word from a pack cannot erase its test.
_OLD_HELLOS = ("hello", "helo", "hallo", "hi", "hey", "हेलो", "हैलो", "हलो")
_OLD_HELLO_ADDRESSES = ("ji", "jee", "जी", "sir", "ma'am", "madam", "mam", "सर", "मैडम")
_OLD_PICKUP = ("hello", "helo", "hallo", "hi", "हेलो", "हैलो", "हलो", "नमस्ते", "नमस्कार")
_OLD_PICKUP_ADDRESSES = ("ji", "jee", "sir", "madam", "mam", "जी", "सर", "मैडम")
_OLD_PRESENCE = (
    "yes", "yeah", "yep", "haan", "han", "haa", "ha", "हाँ", "हां", "हा", "ji", "jee", "जी",
    "no", "nope", "nahi", "nahin", "नहीं", "नही", "hello", "helo", "hallo", "hi", "हेलो",
    "हैलो", "हलो", "sir", "madam", "mam", "सर", "मैडम", "ok", "okay", "theek", "thik", "ठीक",
    "hai", "है", "sunai", "sunayi", "sun", "raha", "rahi", "rahe", "de", "deta", "deti",
    "aawaz", "awaz", "awaaz", "aa", "aata", "aati", "hear", "hearing", "can", "you", "i", "me",
    "am", "able", "to", "here", "there", "on", "line", "speak", "speaking", "listening",
    "sunta", "sunti", "pa", "sakta", "sakti", "hoon", "hun", "hain", "hu", "boliye", "bolie",
    "bol", "bolo", "please", "सुन", "सुनाई", "दे", "रहा", "रही", "रहे", "हैं", "हूँ", "हूं",
    "आवाज़", "आवाज", "आ", "बोलिए", "बोलिये", "सकता", "सकती", "न", "not", "cannot", "now", "ab",
    "abhi", "mujhe", "aapki", "aap", "main", "your", "voice", "bilkul", "clearly", "clear",
    "audible", "आपकी", "आप", "मुझे", "अब", "अभी",
)
_OLD_CLOSING = (
    "yes", "yeah", "yep", "haan", "han", "ha", "हाँ", "हां", "ji", "jee", "जी", "ok", "okay",
    "theek", "thik", "ठीक", "hai", "है", "thanks", "thank", "you", "thankyou", "dhanyavaad",
    "dhanyawad", "धन्यवाद", "shukriya", "शुक्रिया", "bye", "goodbye", "sir", "madam", "mam",
    "सर", "मैडम", "hmm", "hm", "हम्म",
)
_DROPPED_CLOSING_WORDS = {"thank", "you"}


def _salutation_cases(salutations, addresses, limit):
    for salutation in salutations:
        yield salutation
        for word in salutations + addresses:
            yield f"{salutation} {word}"
            yield f"{word} {salutation}"
            yield " ".join([word] * (limit - 1) + [salutation])


def _answer_cases(words, limit):
    for word in words:
        yield word
        yield " ".join([word] * limit)
    for left, right in product(words, repeat=2):
        yield f"{left} {right}"


def test_old_contact_and_pickup_words_still_work():
    brain = make_brain()
    assert brain._closing_followup_limit is None
    for text in _salutation_cases(_OLD_HELLOS, _OLD_HELLO_ADDRESSES, 6):
        assert brain._attention_only_turn(text)
        assert brain._closing_acknowledgement(text)
    for text in _salutation_cases(_OLD_PICKUP, _OLD_PICKUP_ADDRESSES, 4):
        assert brain._pickup_hello_only(text)


def test_old_presence_words_still_work():
    assert len(set(_OLD_PRESENCE)) == 120
    for text in _answer_cases(_OLD_PRESENCE, 12):
        assert ConversationBrain._presence_check_only(text)


def test_old_plain_closing_words_except_the_two_fragments_still_work():
    brain = make_brain()
    assert brain._closing_followup_limit is None
    assert len(set(_OLD_CLOSING)) == 37
    assert {w for w in _OLD_CLOSING if not brain._closing_acknowledgement(w)} == _DROPPED_CLOSING_WORDS
    kept = set(_OLD_CLOSING) - _DROPPED_CLOSING_WORDS
    for text in _answer_cases(kept, 6):
        assert brain._closing_acknowledgement(text)
    assert brain._closing_acknowledgement("thank you")
    assert not answers.closing_acknowledgement_words("thank")
    assert not answers.closing_acknowledgement_words("you")


@pytest.mark.parametrize("pack", lang.packs(), ids=lambda p: p.code)
def test_pack_words_reach_their_readers(pack):
    for words, reader in (
        (pack.hello_words, answers.hello_only),
        (pack.greeting_words, answers.pickup_salutation_only),
        (pack.presence_words, answers.presence_reply_only),
    ):
        for word in words:
            assert unicodedata.is_normalized("NFC", word)
            assert answers._tokens(word) == [word]
            assert reader(word), word


@pytest.mark.parametrize("hello, greeting, address, presence, yes, thanks", [
    pytest.param("हेलो", "नमस्ते", "जी", "आपकी आवाज़", "हाँ", "धन्यवाद", id="hi"),
    pytest.param("helo", "hey", "ma'am", "voice clear", "yes", "thanks", id="en"),
    pytest.param("హెలో", "నమస్కారమండి", "సర్", "మీ మాటలు వినిపిస్తున్నది", "అవును", "థాంక్యూ", id="te"),
    pytest.param("हॅलो", "नमस्कार", "ताई", "मला स्पष्ट ऐकू येतंय", "हो", "आभारी", id="mr"),
    pytest.param("હેલો", "નમસ્તે", "બેન", "મને અવાજ સંભળાય", "હા", "આભાર", id="gu"),
    pytest.param("ਹਲੋ", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "ਜੀ", "ਤੁਹਾਡੀ ਆਵਾਜ਼", "ਹਾਂ", "ਧੰਨਵਾਦ", id="pa"),
    pytest.param("ಹೆಲೋ", "ನಮಸ್ಕಾರ", "ಸರ್", "ನಿಮ್ಮ ಧ್ವನಿ ಕೇಳುತ್ತಿದೆ", "ಹೌದು", "ಧನ್ಯವಾದ", id="kn"),
    pytest.param("হেলো", "নমস্কার", "দিদি", "আপনার কথা শুনতে পাচ্ছি", "হ্যাঁ", "ধন্যবাদ", id="bn"),
    pytest.param("ہلو", "السلام علیکم", "جناب", "آپ کی آواز", "ہاں", "شکریہ", id="ur"),
    pytest.param("ହାଲୋ", "ନମସ୍କାର", "ସାର୍", "ମୋତେ ଶୁଭୁଛି", "ହଁ", "ଧନ୍ୟବାଦ", id="or"),
    pytest.param("ഹെലോ", "നമസ്കാരം", "സാർ", "നിങ്ങളുടെ ശബ്ദം", "അതെ", "നന്ദി", id="ml"),
    pytest.param("ஹெலோ", "வணக்கம்", "சார்", "உங்கள் குரல் கேட்குது", "ஆம்", "நன்றி", id="ta"),
])
def test_business_content_stays_out_of_all_four_readings(hello, greeting, address, presence, yes, thanks):
    assert answers.hello_only(f"{hello} {address}")
    assert not answers.hello_only(f"{hello} invoice")
    assert answers.pickup_salutation_only(f"{address} {greeting}")
    assert not answers.pickup_salutation_only(f"{greeting} shipment")
    assert answers.presence_reply_only(presence)
    assert answers.presence_reply_only(yes)
    assert not answers.presence_reply_only(f"{yes} 7058")
    assert answers.closing_acknowledgement_words(f"{address} {thanks}")
    assert not answers.closing_acknowledgement_words(f"{yes} 7058")


@pytest.mark.parametrize("reader, word, bound", [
    (answers.hello_only, "hello", 6),
    (answers.pickup_salutation_only, "வணக்கம்", 4),
    (answers.presence_reply_only, "audible", 12),
    (answers.closing_acknowledgement_words, "thanks", 6),
])
def test_local_separators_and_word_bounds(reader, word, bound):
    assert not reader("")
    assert not reader("…？॥")
    for sep in (" ", "…", "？", "॥"):
        assert reader(sep.join([word] * bound))
        assert not reader(sep.join([word] * (bound + 1)))
        if sep != " ":
            joined = f"{word}{sep}{word}"
            assert answers._tokens(joined) == [joined]


def test_address_alone_is_no_hello_or_pickup():
    for address in ("sir", "जी", "ਸਰ", "جی"):
        assert not answers.hello_only(address)
        assert not answers.pickup_salutation_only(address)
    assert not answers.hello_only("வணக்கம்")
    assert not answers.pickup_salutation_only("హలో అవును")


def test_only_a_whole_hum_escapes_the_hearing_reply_bound():
    long_hum = " ".join(["hmm"] * 13)
    assert answers.presence_reply_only(long_hum)
    assert not answers.presence_reply_only(f"yes {long_hum}")
    assert not answers.closing_acknowledgement_words(long_hum)
    assert answers.presence_reply_only("హలో ఊ")
    assert answers.closing_acknowledgement_words("ಹ್ಮ್ ಸರಿ")


@pytest.mark.parametrize("reply", ["అవును", "हो", "હા", "ਹਾਂ ਜੀ", "হ্যাঁ", "ಹೌದು"])
async def test_hearing_check_keeps_the_yes_no_question_pending(reply):
    brain, workflow = await probe_brain()
    try:
        brain._deterministic_answers = True
        brain._take_decision = AsyncMock()
        question = brain._pending_workflow_question
        assert brain._pending_ask().kind == "yes_no"
        assert brain._deterministic_answer(reply).value == "yes"
        await brain._handle_turn(reply)
        assert brain._hearing_probe_pending is None
        assert brain._last_bot_reply.endswith(question)
        assert brain._pending_workflow_question == question
        assert brain._recorder.turns[-2].route == "presence_check_answer"
        assert brain._recorder.event_kinds().count("presence_check_answered") == 1
        assert not workflow.calls
        brain._take_decision.assert_not_called()
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("reply, repeat_question", [
    ("हाँ सही है।", False), ("Yes, correct.", False), ("కరెక్ట్", False), ("હા બરાબર", False),
    ("हांजी।", True), ("ओके।", True), ("ना।", True), ("ఓకే", True), ("ঠিক আছে", True),
])
async def test_hearing_check_distinguishes_confirmation_from_presence(reply, repeat_question):
    brain, workflow = await probe_brain()
    try:
        brain._deterministic_answers = True
        brain._take_decision = AsyncMock(return_value=ConversationDecision(
            next_action="continue_workflow", signal="affirm", confidence=1,
        ))
        assert brain._pending_ask().kind == "yes_no"
        question = brain._pending_workflow_question
        before = len(spoken(brain))
        await brain._handle_turn(reply)
        assert brain._hearing_probe_pending is None
        assert ("presence_check_answered" in brain._recorder.event_kinds()) is repeat_question
        assert (question in " ".join(spoken(brain)[before:])) is repeat_question
        if repeat_question:
            assert brain._pending_workflow_question == question
            assert not workflow.calls
            brain._take_decision.assert_not_called()
        else:
            assert [(call["user_text"], call["signal"]) for call in workflow.calls] == [(reply, "affirm")]
    finally:
        await cleanup(brain)


async def test_content_after_a_hearing_check_reaches_the_business_turn():
    brain, workflow = await probe_brain()
    try:
        brain._deterministic_answers = True
        reply = "అవును, రేపు రండి"
        brain._take_decision = AsyncMock(return_value=ConversationDecision(
            next_action="continue_workflow", signal="affirm", confidence=1,
        ))
        await brain._handle_turn(reply)
        brain._take_decision.assert_awaited_once()
        assert brain._hearing_probe_pending is None
        assert "presence_check_answered" not in brain._recorder.event_kinds()
        assert [turn["user_text"] for turn in workflow.calls] == [reply]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text", ["हेलो", "హలో", "নমস্কার", "வணக்கம்"])
async def test_pickup_keeps_the_opening_in_progress(text):
    brain = make_brain()
    try:
        brain._config.greeting = "This is the violet kite desk. Am I speaking with Mira?"
        brain._take_decision = AsyncMock()
        await greet(brain)
        assert brain._pickup_hello_pending(text)
        await brain._handle_turn(text)
        assert spoken(brain) == [brain._config.greeting]
        assert [t.route for t in brain._recorder.turns if t.role == "user"] == ["pickup_greeting"]
        assert not brain._identity.confirmed and not brain._identity.denied
        assert "pickup_hello_answered" in brain._recorder.event_kinds()
        brain._take_decision.assert_not_called()
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text", [
    "हांजी।", "हाँ सही है।", "थैंक यू।", "ओके, बाय।", "సరే, థాంక్యూ", "ঠিক আছে",
])
async def test_plain_workflow_retains_the_goodbye(text):
    brain, workflow, llm = await closed_call(followups=None)
    try:
        assert brain._closing_followup_limit is None
        before = spoken(brain)
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn(text)
        assert spoken(brain) == before
        assert "workflow_closing_acknowledgement" in brain._recorder.event_kinds()
        brain._take_decision.assert_not_called()
        assert not llm.systems and len(workflow.calls) == 2
        await finish_playback(brain)
        assert [frame.reason for frame in endings(brain)] == ["workflow_completed"]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text", ["नहीं", "एक बात पूछनी थी", "बोलिए"])
async def test_plain_workflow_keeps_a_followup_open(text):
    brain, _, _ = await closed_call(followups=None)
    try:
        assert not brain._closing_acknowledgement(text)
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn(text)
        assert "workflow_closing_acknowledgement" not in brain._recorder.event_kinds()
        brain._take_decision.assert_awaited_once()
        assert not endings(brain)
    finally:
        await cleanup(brain)
