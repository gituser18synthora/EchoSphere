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


class TestWhatCountsAsATurn:
    async def test_hesitation_sounds_settle_nothing(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        for _ in range(3):
            await brain._maybe_switch_language("hmm umm uh", "en-IN")
        assert not brain._language_follow.settled
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        assert brain._conversation_language == "te-IN"

    async def test_hesitation_sounds_do_not_erase_a_nomination(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language("अच्छा हाँ जी", "hi-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "te-IN"

    async def test_a_turn_taken_back_is_counted_once_with_the_words_that_replace_it(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], heard(None, "en-IN", ENGLISH[0]))
        language_follow.rewound(brain, ENGLISH[0])
        merged = f"{ENGLISH[0]} {ENGLISH[1]}"
        await brain._maybe_switch_language(merged, heard(None, "en-IN", ENGLISH[1]))
        state = brain._language_follow
        assert brain._conversation_language == "hi-IN"
        assert (state.nominee, state.nominee_turns) == ("en-IN", 1)
        # Read as one turn it is what two finals collected before dispatch are.
        together = await settled()
        await together._maybe_switch_language(
            merged, heard(heard(None, "en-IN", ENGLISH[0]), "en-IN", ENGLISH[1]),
        )
        assert together._language_follow.counters() == state.counters()

    async def test_a_turn_taken_back_and_mixed_with_the_current_language_moves_nothing(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], heard(None, "en-IN", ENGLISH[0]))
        language_follow.rewound(brain, ENGLISH[0])
        await brain._maybe_switch_language(f"{ENGLISH[0]} {HINDI[0]}", heard(None, "hi-IN", HINDI[0]))
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn"
        assert brain._language_follow.nominee is None

    async def test_another_turn_is_not_the_one_taken_back(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        language_follow.rewound(brain, "some other words")
        await brain._maybe_switch_language(ENGLISH[1], "en-IN")
        assert brain._conversation_language == "en-IN"

    async def test_a_final_that_was_dropped_leaves_no_words_behind(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        raw = heard(heard(None, "en-IN", ENGLISH[0]), "hi-IN", "लाल")
        await brain._maybe_switch_language("लाल", raw)
        assert brain._conversation_language == "hi-IN"

    async def test_a_longer_reading_of_the_same_speech_is_counted_once(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        raw = heard(heard(None, "en-IN", "orchid"), "en-IN", "orchid bloom")
        await brain._maybe_switch_language("orchid bloom", raw)
        assert brain._conversation_language == "hi-IN"       # two words, not three


class TestOneTurnOfSeveralSegments:
    async def test_a_mixed_turn_with_the_current_language_ends_a_nomination(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        mixed = heard(heard(None, "en-IN", ENGLISH[1]), "hi-IN", HINDI[0])
        await brain._maybe_switch_language(f"{ENGLISH[1]} {HINDI[0]}", mixed)
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        assert brain._conversation_language == "hi-IN"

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

    async def test_asked_for_and_already_moved_to_by_the_same_words(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await brain._maybe_switch_language(TELUGU[0], "te-IN")           # moved by use
        asked = decision(language_request="Telugu", response_text="जी, बताइए।")
        assert not await language_follow.follow_request(brain, asked)
        assert brain._language_follow.settled and asked.response_text == ""
        assert len(events(brain, "language_detected")) == 1

    async def test_a_reply_written_before_this_turn_moved_the_call_is_not_spoken(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")           # moved by sustained use
        prepared = decision(response_text="जी, बताइए।")
        await language_follow.follow_request(brain, prepared)
        assert prepared.response_text == ""
        await brain._maybe_switch_language(TELUGU[0], "te-IN")           # the next turn moved nothing
        kept = decision(response_text="సరే, చెప్పండి.")
        await language_follow.follow_request(brain, kept)
        assert kept.response_text == "సరే, చెప్పండి."

    async def test_a_turn_that_only_asks_for_a_language_answers_nothing(self):
        brain = await settled()
        alone = decision(language_request="Telugu")
        await language_follow.follow_request(brain, alone)
        assert alone.context_question                # a waiting workflow step keeps waiting
        answer = ConversationDecision(signal="affirm", confidence=0.9, language_request="Tamil")
        await language_follow.follow_request(brain, answer)
        assert not answer.context_question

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
        assert events(brain, "language_request_unavailable") == [{"language": "bn"}] * 2
        unknown = decision(language_request="Klingon", response_text="Sure, in Klingon.")
        await language_follow.follow_request(brain, unknown)
        assert events(brain, "language_request_unavailable")[-1] == {"language": "other"}
        assert unknown.response_text == ""

    async def test_an_unsure_reading_changes_nothing(self):
        brain = await settled()
        unsure = ConversationDecision(signal="other", confidence=0.4, language_request="Telugu")
        assert not await language_follow.follow_request(brain, unsure)
        assert brain._conversation_language == "hi-IN"

    def test_the_decision_carries_the_name_only_when_it_is_one(self):
        assert parse_decision({"signal": "other", "language_request": " Tamil "}).language_request == "Tamil"
        assert parse_decision({"signal": "other", "language_request": True}).language_request == ""
        assert "language_request" not in parse_decision({"signal": "other"}).model_dump()
        for other_text in ("ta-blue-pot", "Talk about the blue pot", "x", "Tamil 2"):
            assert parse_decision({"signal": "other", "language_request": other_text}).language_request == ""
        # The request can be all the model returned.
        assert parse_decision({"language_request": "Gujarati", "confidence": 0.9}).language_request == "Gujarati"
        assert parse_decision({"language_request": "blue pot 2", "confidence": 0.9}) is None

    def test_names_and_codes(self):
        names = ("Tamil", "hindi", "ta-IN", "en_IN", "Klingon", "ta-blue-pot", "", None)
        assert [language_code(name) for name in names] == ["ta", "hi", "ta", "en", "", "", "", ""]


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
        language_follow.asked(brain, QUESTION, exact=True)
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert language_follow.ready_in_call_language(brain, QUESTION) == QUESTION
        assert calls == []
        # The step's own rule, each time the workflow gives the question.
        language_follow.asked(brain, QUESTION, exact=False)
        assert await language_follow.in_call_language(brain, QUESTION) != QUESTION

    async def test_a_question_given_for_another_language_is_not_the_bots_own_text(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = self.adapted(brain, result="What is your order number, please?")
        brain._conversation_language = "te-IN"
        language_follow.asked(brain, "మీ ఆర్డర్ నంబర్ ఏమిటి?", exact=False)
        brain._conversation_language = "en-IN"               # back in the bot's own language
        assert await language_follow.in_call_language(brain, "మీ ఆర్డర్ నంబర్ ఏమిటి?") == "What is your order number, please?"
        assert calls == ["మీ ఆర్డర్ నంబర్ ఏమిటి?"]

    async def test_a_rewrite_for_a_language_the_call_has_left_is_not_spoken(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        release = asyncio.Event()

        async def adapt(script):
            await release.wait()
            return "மீ ఆర్డర్"

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        waiting = asyncio.create_task(language_follow.in_call_language(brain, QUESTION))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        brain._conversation_language = "ta-IN"
        release.set()
        assert await waiting == QUESTION
        assert ("te-IN", QUESTION) not in brain._language_follow.rewrites      # tried again when needed

    async def test_what_was_just_spoken_needs_no_second_rewrite(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        language_follow.remember(brain, QUESTION, "మీ ఆర్డర్ నంబర్ చెప్పండి.")
        assert await language_follow.in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ చెప్పండి."
        assert language_follow.ready_in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ చెప్పండి."
        assert calls == []

    async def test_no_rewrite_outlives_the_call(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)

        async def adapt(script):
            await asyncio.Event().wait()

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        language_follow.prepare_call_language(brain, QUESTION)
        task = brain._language_follow.rewrites[("te-IN", QUESTION)]
        await asyncio.sleep(0)
        language_follow.close(brain)
        await asyncio.sleep(0)
        assert task.cancelled() and not brain._language_follow.rewrites
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert not brain._language_follow.rewrites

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

    async def test_the_missing_words_prompt_never_waits_for_a_rewrite(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        brain._active_workflow, brain._pending_workflow_question = "flow", QUESTION
        assert brain._missing_stt_repeat_prompt().endswith(QUESTION)       # not ready: as authored
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert brain._missing_stt_repeat_prompt().endswith("మీ ఆర్డర్ నంబర్ ఏమిటి?")
        assert calls == [QUESTION]
