"""The call keeps its language: one utterance does not move a settled call,
sustained use and a request do, and a question asked again is asked in the
language of the call. Every line here is made up."""

import asyncio

import pytest

from shared.orchestration.decision_schema import ConversationDecision, parse_decision
from shared.orchestration.response_modes import language_code
from tests.unit.test_brain_language import make_brain
from voice_runtime import language_follow
from voice_runtime.language_follow import heard

LANGUAGES = ("en-IN", "hi-IN", "ta-IN", "te-IN")
HINDI = ("मुझे अपने ऑर्डर के बारे में जानना है", "मेरा सामान अभी तक नहीं आया है")
TELUGU = ("నాకు నా ఆర్డర్ గురించి తెలుసుకోవాలి", "నా సామాను ఇంకా రాలేదు అండి")
TAMIL = "எனக்கு என் ஆர்டர் பற்றி தெரிய வேண்டும்"
ENGLISH = ("I want to know about my order", "My parcel has not arrived yet")


def events(brain, kind):
    return [data for name, data in brain._recorder.events if name == kind]


async def settled(language="hi-IN", lines=HINDI):
    brain = make_brain(language=language, languages=LANGUAGES)
    for line in lines:
        await brain._maybe_switch_language(line, language)
    assert brain._language_follow.settled
    return brain


class TestOneUtteranceDoesNotMoveASettledCall:
    async def test_one_sentence_in_another_language_is_only_noted(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        assert brain._conversation_language == "hi-IN"
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "awaiting_sustained_use"
        assert not events(brain, "language_detected")

    async def test_the_second_turn_in_that_language_moves_the_call(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "te-IN"
        assert events(brain, "language_detected")[-1] == {
            "language": "te-IN", "previous": "hi-IN", "by": "sustained_use",
        }
        # The call is settled where it arrived: one sentence does not move it back.
        await brain._maybe_switch_language(HINDI[0], "hi-IN")
        assert brain._conversation_language == "te-IN"

    async def test_a_turn_in_the_current_language_between_them_starts_over(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language(HINDI[0], "hi-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "hi-IN"

    async def test_one_short_answer_between_them_does_not(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language("हाँ", "hi-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "te-IN"

    async def test_two_other_turns_between_them_do(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language("हाँ", "hi-IN")
        await brain._maybe_switch_language("ok", None)
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "hi-IN"

    async def test_a_different_language_each_time_moves_nowhere(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language(TAMIL, "ta-IN")
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        assert brain._conversation_language == "hi-IN"

    async def test_before_the_call_is_settled_the_first_real_turn_decides(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        assert brain._conversation_language == "te-IN"
        assert "by" not in events(brain, "language_detected")[-1]


class TestOneTurnOfSeveralSegments:
    async def test_real_content_under_two_labels_moves_nothing(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        raw = heard(heard(None, "hi-IN", HINDI[0]), "te-IN", TELUGU[0])
        await brain._maybe_switch_language(f"{HINDI[0]} {TELUGU[0]}", raw)
        assert brain._conversation_language == "en-IN"
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn"

    async def test_the_label_that_carries_the_sentence_decides_not_the_newest(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        raw = heard(heard(None, "ta-IN", TAMIL), "hi-IN", "हाँ जी")
        await brain._maybe_switch_language(f"{TAMIL} हाँ जी", raw)
        assert brain._conversation_language == "ta-IN"

    async def test_a_plain_label_is_one_segment(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        await brain._maybe_switch_language(TAMIL, "ta-IN")
        assert brain._conversation_language == "ta-IN"


class TestASegmentReadAgain:
    async def test_it_counts_with_the_words_it_was_first_heard_with(self):
        brain = await settled()
        for first, again in zip(TELUGU, ("मुझे ऑर्डर जानना है", "सामान नहीं आया")):
            await brain._maybe_switch_language(again, heard(None, "te-IN", again, first))
        assert brain._conversation_language == "te-IN"

    async def test_before_the_call_is_settled_the_second_reading_stands(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await brain._maybe_switch_language(
            "मुझे ऑर्डर जानना है", heard(None, "te-IN", "मुझे ऑर्डर जानना है", TELUGU[0]),
        )
        assert brain._conversation_language == "hi-IN"

    async def test_the_turn_that_completes_a_move_is_not_read_again(self):
        brain = await settled()
        assert not language_follow.keeps_heard(brain, "te-IN", TELUGU[1])
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        assert language_follow.keeps_heard(brain, "te-IN", TELUGU[1])
        assert not language_follow.keeps_heard(brain, "ta-IN", TAMIL)
        assert not language_follow.keeps_heard(brain, "te-IN", "అవును")


def decision(**fields):
    return ConversationDecision(signal="other", confidence=0.9, **fields)


class TestTheCallerAsksForALanguage:
    async def test_a_language_the_bot_speaks_is_used_from_this_reply(self):
        brain = await settled()
        asked = decision(language_request="Telugu", response_text="जी, बताइए।")
        assert await language_follow.follow_request(brain, asked)
        assert brain._conversation_language == "te-IN"
        assert events(brain, "language_detected")[-1]["by"] == "request"
        assert asked.response_text == ""          # written for the language the call left
        assert brain._language_follow.settled

    @pytest.mark.parametrize("name", ["telugu", "te", "te-IN"])
    async def test_the_name_may_be_a_code(self, name):
        brain = await settled()
        assert await language_follow.follow_request(brain, decision(language_request=name))
        assert brain._conversation_language == "te-IN"

    async def test_the_language_of_the_call_changes_nothing(self):
        brain = await settled()
        assert not await language_follow.follow_request(brain, decision(language_request="Hindi"))
        assert not events(brain, "language_detected")

    async def test_a_language_the_bot_does_not_speak_is_said_once(self):
        brain = await settled()
        said = []
        brain._speak_unsupported_language_notice = lambda language: _collect(said, language)
        for _ in range(2):
            assert not await language_follow.follow_request(brain, decision(language_request="Bengali"))
        assert brain._conversation_language == "hi-IN"
        assert said == ["bn"]
        assert len(events(brain, "language_request_unavailable")) == 2

    async def test_an_unsure_reading_changes_nothing(self):
        brain = await settled()
        unsure = ConversationDecision(signal="other", confidence=0.4, language_request="Telugu")
        assert not await language_follow.follow_request(brain, unsure)
        assert brain._conversation_language == "hi-IN"

    def test_the_decision_carries_the_name_only_when_it_is_one(self):
        assert parse_decision({"signal": "other", "language_request": " Tamil "}).language_request == "Tamil"
        assert parse_decision({"signal": "other", "language_request": True}).language_request == ""
        assert "language_request" not in parse_decision({"signal": "other"}).model_dump()

    def test_names_and_codes(self):
        assert [language_code(name) for name in ("Tamil", "hindi", "ta-IN", "en_IN", "Klingon", "", None)] == [
            "ta", "hi", "ta", "en", "", "", "",
        ]


async def _collect(into, value):
    into.append(value)


QUESTION = "What is your order number?"


class TestAQuestionAskedAgain:
    def adapted(self, brain, result="మీ ఆర్డర్ నంబర్ ఏమిటి?"):
        calls = []

        async def adapt(script):
            calls.append(script)
            return result

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        return calls

    async def test_it_is_put_into_the_language_of_the_call_once(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        language_follow.prepare_call_language(brain, QUESTION)
        assert await language_follow.in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ ఏమిటి?"
        assert await language_follow.in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ ఏమిటి?"
        assert calls == [QUESTION]
        assert events(brain, "pending_question_language_adapted")[-1] == {"language": "te-IN"}

    async def test_a_question_already_in_that_language_is_spoken_as_written(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert await language_follow.in_call_language(brain, "") == ""
        assert calls == []

    async def test_in_the_bots_own_language_the_authored_text_is_the_text(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        brain._conversation_language = "te-IN"
        assert await language_follow.in_call_language(brain, QUESTION) != QUESTION
        assert calls == [QUESTION]

    async def test_a_question_that_must_be_spoken_exactly_is(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        brain._language_follow.verbatim = True
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert calls == []

    async def test_a_failed_rewrite_leaves_the_authored_question_and_is_tried_again(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain, result=None)
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert calls == [QUESTION, QUESTION]

    async def test_each_language_has_its_own_rewrite(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        await language_follow.in_call_language(brain, QUESTION)
        brain._conversation_language = "ta-IN"
        await language_follow.in_call_language(brain, QUESTION)
        assert calls == [QUESTION, QUESTION]

    async def test_a_cancelled_reply_does_not_cancel_the_rewrite(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        release = asyncio.Event()

        async def adapt(script):
            await release.wait()
            return "మీ ఆర్డర్ నంబర్ ఏమిటి?"

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        reply = asyncio.create_task(language_follow.in_call_language(brain, QUESTION))
        await asyncio.sleep(0)
        reply.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reply
        release.set()
        assert await language_follow.in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ ఏమిటి?"

    def test_the_missing_words_prompt_takes_the_question_it_is_given(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        assert brain._missing_stt_repeat_prompt("మీ ఆర్డర్ నంబర్ ఏమిటి?").endswith("మీ ఆర్డర్ నంబర్ ఏమిటి?")
