"""Synthetic replies to the identity question spoken on one call."""
import pytest

from shared.orchestration.deterministic_answers import contact_check_only
from shared.orchestration.goal_engine import _WARMUP_MAX_TOKENS
from shared.orchestration.identity_confirmation import STANDARD, STRICT
from tests.unit.test_agentic_orchestration import events
from tests.unit.test_brain_collection_policy import bot_replies, turn
from tests.unit.test_workflow_identity_coherence import CONTACT, QUESTION, brain_with_engine, engine
from voice_runtime.identity_confirmation import (
    CONFIRM, EXPLICIT_REASK, IdentityConfirmation, classify_identity_reply, identity_reask,
)


NAME = "मीरा जोशी"
OPENING = f"नमस्कार। आज समय तय करेंगे। क्या मेरी बात {NAME} जी से हो रही है?"
ANSWERS = [
    "हाँ, हो रही है।",
    "हाँ ये हो रही है।",
    "हाँ मीरा जोशी जी से हो रही है।",
    "जी हाँ, मेरी बात हो रही है।",
    "हाँ मेरी बात तो हो रही है।",
]


@pytest.fixture(params=[STANDARD, STRICT])
def listener(request):
    identity = IdentityConfirmation(mode=request.param, subject_name=NAME)
    identity.observe_bot(OPENING)
    return identity


@pytest.mark.parametrize("answer", ANSWERS)
def test_leading_yes_with_the_spoken_question_confirms(listener, answer):
    assert listener.rule(answer) == CONFIRM


@pytest.mark.parametrize("answer", [
    "हो रही है।", "हाँ नहीं हो रही है।", "हाँ मेरी बात हो रही है?",
    "हाँ क्या हो रही है।", "हाँ उनकी बहन हूँ।", "हाँ उनका भाई बोल रहा हूँ।",
    "हाँ रीमा से हो रही है।", "हाँ मेरी बात कल हो रही है।",
    "हाँ समय।",  # A word from a different sentence of the opening.
    "हाँ हो रहा है।", "हाँ हेलो।", "hello?",
    "हाँ जी जी जी जी जी जी जी हो रही है।",
])
def test_echo_does_not_override_an_open_answer(listener, answer):
    assert listener.rule(answer) is None


@pytest.mark.parametrize("answer", ANSWERS)
def test_bare_classifier_has_no_question_words(answer):
    assert classify_identity_reply(answer, NAME) is None


@pytest.mark.parametrize("answer", ["yes indeed", "yes Mira", "yes hi"])
def test_collections_classifier_without_question_preserves_its_open_reading(answer):
    assert classify_identity_reply(answer, "Mira") is None


def test_reask_adds_its_own_words_to_only_this_call():
    first = IdentityConfirmation(mode=STANDARD, subject_name=NAME)
    second = IdentityConfirmation(mode=STANDARD, subject_name=NAME)
    assert first.rule("हाँ हो रही है।") is None
    for identity in (first, second):
        identity.observe_bot(OPENING)
        assert identity.rule("हाँ जी हैं।") is None
    first.observe_bot(f"क्या आप {NAME} जी हैं?")
    assert first.rule("हाँ जी हैं।") == CONFIRM
    assert first.rule("हाँ हो रही है।") == CONFIRM
    assert second.rule("हाँ जी हैं।") is None


def test_saying_the_subject_is_also_there_leaves_identity_open(listener):
    answer = f"हाँ, {NAME} भी हैं।"
    assert listener.rule(answer) is None
    listener.observe_bot(f"क्या आप {NAME} जी हैं?")
    assert listener.rule(answer) is None


@pytest.mark.parametrize("answer", ["हाँ, भी।", "haan bhi"])
def test_also_after_yes_leaves_identity_open(listener, answer):
    assert listener.rule(answer) is None


@pytest.mark.parametrize("answer", ["हाँ जी, बात तो हो रही है।", "हाँ जी, बात हो ही रही है।"])
def test_emphasizing_the_question_words_still_confirms(listener, answer):
    assert listener.rule(answer) == CONFIRM


@pytest.mark.parametrize(("locale", "unrelated"), [("ta", "புத்தகம்"), ("ml", "പുസ്തകം")])
def test_native_script_words_after_yes_leave_identity_open(locale, unrelated):
    identity = IdentityConfirmation(mode=STANDARD, subject_name="Mira")
    question = identity_reask(0, locale, "Mira")
    assert identity.is_identity_ask(question)
    identity.observe_bot(question)
    last_word = question.split()[-1].rstrip("?")
    assert unrelated not in question
    assert identity.rule(f"yes {last_word}") is None
    assert identity.rule(f"yes {unrelated}") is None


def test_english_echo_may_use_the_subjects_first_name():
    identity = IdentityConfirmation(mode=STANDARD, subject_name="Mira Patel")
    identity.observe_bot("Hello, am I speaking with Mira Patel?")
    assert identity.rule("Yes, speaking with Mira.") == CONFIRM
    assert identity.rule("Yes, speaking with Leah.") is None
    assert identity.rule("Yes, hello.") is None
    assert identity.rule("Yes, indeed speaking with Mira.") == CONFIRM


@pytest.mark.parametrize("mode", [STANDARD, STRICT])
def test_yes_beside_a_contact_check_stays_open(mode):
    identity = IdentityConfirmation(mode=mode, subject_name="Mira Patel")
    identity.observe_bot("Hello, am I speaking with Mira Patel?")
    reply = "Yes, hi."
    assert contact_check_only(reply)
    assert identity.rule(reply) is None


@pytest.mark.parametrize(("mode", "outcome"), [(STANDARD, CONFIRM), (STRICT, EXPLICIT_REASK)])
def test_filler_does_not_turn_a_go_ahead_into_an_explicit_confirmation(mode, outcome):
    identity = IdentityConfirmation(mode=mode, subject_name=NAME)
    identity.observe_bot(OPENING)
    assert identity.rule("हाँ तो बोलिए।") == outcome
    assert identity.rule("haan hi boliye") == outcome


async def test_spoken_echo_passes_the_authored_identity_gate_once(engine):
    instance, _ = engine
    brain, llm = brain_with_engine(instance)
    try:
        await brain._say(QUESTION)
        await turn(brain, "हाँ जी, मेरी बात तो हो रही है।")
        assert [e["outcome"] for e in events(brain, "identity_rule")] == ["identity_confirmed"]
        assert len(events(brain, "workflow_identity_accepted")) == 1
        assert brain._identity.confirmed and brain._recorder.workflow_slots["identity_answer"] == "yes"
        assert "contact_answer" not in brain._recorder.workflow_slots
        opening, first_business_question = bot_replies(brain)
        assert opening == QUESTION and first_business_question.endswith(CONTACT)
        assert all(c["max_tokens"] == _WARMUP_MAX_TOKENS for c in llm.generate_calls)
    finally:
        await brain.cleanup()
