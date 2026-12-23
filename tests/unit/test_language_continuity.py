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


async def turn(brain, text, *finals):
    """One dispatched turn as the brain makes it: each ``(label, words)`` is a
    final that reached the turn being collected, ``text`` is what is dispatched."""
    for label, words in finals:
        brain._pending_language = heard(brain._pending_language, label, words)
    pending, brain._pending_language = brain._pending_language, None
    await brain._maybe_switch_language(text, pending)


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

    async def test_hesitation_sounds_do_not_make_the_language_the_callers(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await brain._maybe_switch_language("अच्छा हाँ जी", "hi-IN")
        assert not brain._caller_language_confirmed      # a short segment is not read again yet
        await brain._maybe_switch_language(HINDI[0], "hi-IN")
        assert brain._caller_language_confirmed

    async def test_hesitation_sounds_do_not_erase_a_nomination(self):
        brain = await settled()
        await brain._maybe_switch_language(TELUGU[0], "te-IN")
        await brain._maybe_switch_language("अच्छा हाँ जी", "hi-IN")
        await brain._maybe_switch_language(TELUGU[1], "te-IN")
        assert brain._conversation_language == "te-IN"

    async def test_a_turn_taken_back_is_counted_once_with_the_words_that_replace_it(self):
        brain = await settled()
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=True)
        merged = f"{ENGLISH[0]} {ENGLISH[1]}"
        await turn(brain, merged, ("en-IN", ENGLISH[1]))
        state = brain._language_follow
        assert brain._conversation_language == "hi-IN"
        assert (state.nominee, state.nominee_turns) == ("en-IN", 1)
        # Read as one turn it is what two finals collected before dispatch are.
        together = await settled()
        await turn(together, merged, ("en-IN", ENGLISH[0]), ("en-IN", ENGLISH[1]))
        assert together._language_follow.counters() == state.counters()

    async def test_a_turn_taken_back_and_mixed_with_the_current_language_moves_nothing(self):
        brain = await settled()
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=True)
        await turn(brain, f"{ENGLISH[0]} {HINDI[0]}", ("hi-IN", HINDI[0]))
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn"
        assert brain._language_follow.nominee is None

    async def test_a_turn_that_moved_the_call_and_is_taken_back_is_counted_once(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        assert brain._conversation_language == "en-IN"            # moved by use
        await language_follow.rewound(brain, ENGLISH[0], heard=True)
        await turn(brain, f"{ENGLISH[0]} {ENGLISH[1]}", ("en-IN", ENGLISH[1]))
        assert brain._conversation_language == "en-IN"
        assert brain._language_follow.settled_turns == 1          # as when collected before dispatch
        assert len(events(brain, "language_detected")) == 1

    async def test_taken_back_and_continued_in_the_language_it_left_it_does_not_move_twice(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=True)
        await turn(brain, f"{ENGLISH[0]} हाँ जी", ("hi-IN", "हाँ जी"))
        assert brain._conversation_language == "en-IN"
        assert len(events(brain, "language_detected")) == 1
        # A whole sentence in it at the end of the utterance is the caller going back.
        await language_follow.rewound(brain, f"{ENGLISH[0]} हाँ जी", heard=True)
        await turn(brain, f"{ENGLISH[0]} हाँ जी {HINDI[0]}", ("hi-IN", HINDI[0]))
        assert brain._conversation_language == "hi-IN"

    async def test_a_move_for_a_reply_nobody_heard_is_taken_back_with_the_turn(self):
        for first, label in ((ENGLISH[0], "en-IN"), (TELUGU[0], "te-IN")):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, first, (label, first))
            assert brain._conversation_language == label              # moved by use
            await language_follow.rewound(brain, first, heard=False)
            assert brain._conversation_language == brain._recorder.language == "hi-IN"
            assert not brain._caller_language_confirmed
            assert events(brain, "language_move_taken_back") == [{"language": "hi-IN", "previous": label}]
            # The utterance went on in the language of the call: it is read as one turn, from there.
            await turn(brain, f"{first} {HINDI[0]}", ("hi-IN", HINDI[0]))
            assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn"
            for answer in ("दो किलो", "लाल रंग", "कल सुबह"):
                await turn(brain, answer, ("hi-IN", answer))
                assert brain._conversation_language == "hi-IN", answer

    async def test_the_brain_takes_the_move_back_only_before_the_reply_is_heard(self):
        # The last case: audio started, and the brain judged the reply cut before it said anything.
        for started, judged, stays in ((False, None, "hi-IN"), (True, None, "en-IN"), (True, False, "hi-IN")):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
            brain._recorder.turns = []
            brain._open_turn.text = ENGLISH[0]
            brain._reply_audio_started = started
            await brain._rollback_open_turn(heard=judged)
            assert brain._conversation_language == stays
            assert brain._pending_segments == [ENGLISH[0]]

    async def test_a_clarification_that_never_started_is_not_a_reply_that_was_heard(self):
        import time
        from types import SimpleNamespace
        for started_at, stays in ((None, "hi-IN"), (time.monotonic(), "en-IN")):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
            brain._recorder.turns = []
            brain._reply_audio_started_at = started_at
            asked = SimpleNamespace(text="Sorry?")
            brain._clarify_rollback = (ENGLISH[0], SimpleNamespace(), asked, time.monotonic() + 5)
            await brain._merge_clarified_fragment(HINDI[0])
            assert brain._conversation_language == stays

    async def test_the_language_to_speak_in_is_not_dropped_by_an_interruption(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=False)
        switches = [frame for frame in brain._pushed if type(frame).__name__ == "SwitchVoiceLanguageFrame"]
        assert [frame.language for frame in switches] == ["en-IN", "hi-IN"]
        assert not any(frame.interruptible for frame in switches)
        assert not type(switches[0])(language="ta-IN").interruptible     # whoever sends it

    async def test_taken_back_unheard_and_continued_in_its_language_the_call_moves_again(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=False)
        await turn(brain, f"{ENGLISH[0]} {ENGLISH[1]}", ("en-IN", ENGLISH[1]))
        state = brain._language_follow
        assert (brain._conversation_language, state.settled_turns) == ("en-IN", 1)
        # A request the caller made is not undone by words that follow it.
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        asking = "Please continue this call in Telugu"
        await turn(brain, asking, ("en-IN", asking))
        await language_follow.follow_request(brain, decision(language_request="Telugu"))
        await language_follow.rewound(brain, asking, heard=False)
        assert brain._conversation_language == "te-IN"

    async def test_a_request_that_moved_the_call_stays_settled_when_its_turn_is_taken_back(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        asking = "Please continue this call in Telugu"
        await turn(brain, asking, ("en-IN", asking))
        await language_follow.follow_request(brain, decision(language_request="Telugu"))
        state = brain._language_follow
        said = asking
        for more in (ENGLISH[1], ENGLISH[0]):                      # taken back twice
            await language_follow.rewound(brain, said, heard=True)
            said = f"{said} {more}"
            await turn(brain, said, ("en-IN", more))
            assert (brain._conversation_language, state.settled_turns, state.nominee) == ("te-IN", 2, None)
        assert len(events(brain, "language_detected")) == 1
        # The words of another turn are read as usual, also one that begins like the request.
        await language_follow.rewound(brain, said, heard=True)
        await turn(brain, f"{said}? {ENGLISH[0]}", ("en-IN", f"{said}? {ENGLISH[0]}"))
        assert state.nominee == "en-IN"

    async def test_a_request_for_the_language_the_call_is_in_settles_it(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))          # moved by use, not settled
        await language_follow.rewound(brain, TELUGU[0], heard=True)
        await turn(brain, f"{TELUGU[0]} {HINDI[0]}", ("hi-IN", HINDI[0]))
        await language_follow.follow_request(brain, decision(language_request="Telugu"))
        state = brain._language_follow
        assert (brain._conversation_language, state.settled, state.nominee) == ("te-IN", True, None)
        await turn(brain, HINDI[1], ("hi-IN", HINDI[1]))
        assert brain._conversation_language == "te-IN"             # one turn does not move it back

    async def test_taking_a_turn_back_gives_back_what_it_alone_established(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        short = "hmm orchid bloom ok"                    # two content words: a nomination only
        await turn(brain, short, ("en-IN", short))
        assert brain._language_candidate_count == 1
        await language_follow.rewound(brain, short, heard=True)
        assert brain._language_candidate_count == 0
        await turn(brain, f"{short} hmm")                # counted once, with the words that replace it
        assert brain._conversation_language == "hi-IN" and brain._language_candidate_count == 1
        # Also that the language is the caller's own (the gate of the short-segment re-read).
        fresh = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(fresh, HINDI[0], ("hi-IN", HINDI[0]))
        assert fresh._caller_language_confirmed
        await language_follow.rewound(fresh, HINDI[0], heard=True)
        assert not fresh._caller_language_confirmed

    async def test_words_that_replace_nothing_get_no_label_from_a_turn_taken_back(self):
        brain = await settled()
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await language_follow.rewound(brain, ENGLISH[0], heard=True)
        brain._pending_language = None                   # the words put back were dropped
        await turn(brain, f"{ENGLISH[0]} again")         # another turn, without a label
        state = brain._language_follow
        assert (brain._conversation_language, state.nominee) == ("hi-IN", None)
        assert brain._last_turn_detected_language is None

    async def test_another_turn_is_not_the_one_taken_back(self):
        brain = await settled()
        await brain._maybe_switch_language(ENGLISH[0], "en-IN")
        await language_follow.rewound(brain, "some other words", heard=True)
        await brain._maybe_switch_language(ENGLISH[1], "en-IN")
        assert brain._conversation_language == "en-IN"

    async def test_a_final_that_was_dropped_leaves_no_words_behind(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        raw = heard(heard(None, "en-IN", ENGLISH[0]), "hi-IN", "लाल")
        await brain._maybe_switch_language("लाल", raw)
        assert brain._conversation_language == "hi-IN"

    async def test_a_dropped_final_lends_its_label_to_no_other_words(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        # Its words never reached the turn; the words that did carry no label.
        await brain._maybe_switch_language(ENGLISH[1], heard(None, "en-IN", ENGLISH[0]))
        assert brain._conversation_language == "hi-IN"
        assert brain._last_turn_detected_language is None

    async def test_a_final_that_was_held_brings_its_label_when_it_joins_the_turn(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        entry, unlabelled = {"text": ENGLISH[0]}, {"text": "ok"}
        language_follow.held(entry, "en-IN", ENGLISH[0], None)
        language_follow.held(unlabelled, None, "ok", None)
        assert brain._pending_language is None           # held: nothing is collected yet
        for joined in (entry, unlabelled):
            language_follow.reclaimed(brain, joined)
        await turn(brain, f"{ENGLISH[0]} ok")
        assert brain._conversation_language == "en-IN"

    async def test_a_label_counts_with_whole_words_in_any_script(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        # The turn's last word only begins like the word heard under the label.
        raw = heard(None, "hi-IN", "मुझे अपने ऑर्डर के बारे में जान")
        await brain._maybe_switch_language("मुझे अपने ऑर्डर के बारे में जाना है", raw)   # a vowel sign more
        assert brain._last_turn_detected_language is None
        raw = heard(None, "hi-IN", "मेरा सामान अभी तक नहीं आया")
        await brain._maybe_switch_language("मेरा सामान अभी तक नहीं आयी", raw)
        assert brain._last_turn_detected_language is None

    async def test_a_notice_cut_out_of_the_turn_moves_no_language(self):
        hindi = HINDI[0] + " violet garden planter"
        notice, tail = "This call may be", "monitored for the violet garden planter"

        async def after(left, *finals):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            for label, said in finals:
                if label:
                    brain._pending_language = heard(brain._pending_language, label, said)
            raw, brain._pending_language = brain._pending_language, None
            await brain._maybe_switch_language(left, raw)
            return brain

        # The notice ends in words the caller said too, before it or after it, labelled or not.
        for finals in (
            (("hi-IN", hindi), ("en-IN", notice), ("en-IN", tail)),
            (("mr-IN", notice), ("mr-IN", f"recorded {hindi}"), ("hi-IN", hindi)),
            (("hi-IN", hindi), (None, notice), (None, f"recorded {hindi}")),
        ):
            brain = await after(hindi, *finals)
            assert (brain._conversation_language, brain._last_turn_detected_language) == ("hi-IN", "hi-IN")
        # A segment the notice was cut out of says nothing in this turn: the next one does.
        brain = await after(ENGLISH[0], ("en-IN", notice), ("en-IN", f"monitored. {ENGLISH[0]}"))
        assert brain._last_turn_detected_language is None

    async def test_a_longer_reading_retires_what_the_shorter_one_was_labelled(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        short, longer = "violet garden planter", f"violet garden planter {HINDI[0]}"
        pending = heard(None, "en-IN", short)
        # The longer reading came without a label: the three words of the shorter one are not the turn.
        assert language_follow.replaced(pending, longer) is None
        # With its own label, that label is all there is.
        kept = language_follow.replaced(heard(pending, "hi-IN", longer), longer)
        assert kept.segments == (("hi-IN", longer, None),) and kept == "hi-IN"
        # A request taken back with the turn stays with it.
        pending.requested = short
        assert language_follow.replaced(pending, longer).requested == short

    async def test_the_end_of_another_segment_is_not_the_segment(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        last = " ".join(ENGLISH[0].split()[-3:])
        await brain._maybe_switch_language(f"{HINDI[0]} {last}", heard(None, "en-IN", ENGLISH[0]))
        assert brain._last_turn_detected_language is None

    async def test_a_label_counts_with_whole_words_only(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        # "plant" was heard under a label; the turn says "planter".
        raw = heard(None, "en-IN", "The balcony needs another violet plant")
        await brain._maybe_switch_language("The balcony needs another violet planter today", raw)
        assert brain._conversation_language == "hi-IN"
        assert brain._last_turn_detected_language is None

    async def test_a_word_said_twice_takes_nothing_from_the_segment_before(self):
        split = make_brain(language="hi-IN", languages=LANGUAGES)
        first, again = "The balcony needs another violet planter", "violet"
        await split._maybe_switch_language(
            f"{first} {again}", heard(heard(None, "en-IN", first), "en-IN", again),
        )
        whole = make_brain(language="hi-IN", languages=LANGUAGES)
        await whole._maybe_switch_language(f"{first} {again}", "en-IN")
        assert split._conversation_language == whole._conversation_language == "en-IN"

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

    async def test_a_sentence_before_words_under_another_label_waits_for_the_next_turn(self):
        # A sentence and a name look alike: what follows under another label withholds the vote.
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        raw = heard(heard(None, "ta-IN", TAMIL), "hi-IN", "हाँ जी")
        await brain._maybe_switch_language(f"{TAMIL} हाँ जी", raw)
        assert brain._conversation_language == "en-IN"
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "not_where_the_turn_ends"
        await brain._maybe_switch_language(TAMIL, "ta-IN")
        assert brain._conversation_language == "ta-IN"

    async def test_a_plain_label_is_one_segment(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        await brain._maybe_switch_language(TAMIL, "ta-IN")
        assert brain._conversation_language == "ta-IN"


class TestWordsUnderNoLabel:
    """A final that came without a label, words put back from a turn taken back, what is left of
    a segment a notice was cut out of: said in some language too."""
    NAME = "violet garden planter"

    async def test_a_few_labelled_words_do_not_speak_for_a_turn_that_contradicts_them(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{HINDI[0]} {self.NAME}", ("en-IN", self.NAME))
        assert brain._conversation_language == "hi-IN"
        assert not events(brain, "language_detected")
        # Nor do they nominate their language on a settled call.
        brain = await settled()
        await turn(brain, f"{HINDI[0]} {self.NAME}", ("en-IN", self.NAME))
        assert brain._language_follow.nominee is None

    async def test_a_turn_taken_back_without_a_label_is_not_outvoted_by_what_follows_it(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, HINDI[0])
        await language_follow.rewound(brain, HINDI[0], heard=True)
        await turn(brain, f"{HINDI[0]} {self.NAME}", ("en-IN", self.NAME))
        assert brain._conversation_language == "hi-IN"

    async def test_a_turn_taken_back_keeps_the_place_its_segments_had_in_it(self):
        # The final lost its last mark at the edge of the turn; continued, that edge is inside.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, HINDI[0], ("hi-IN", f"{HINDI[0]}।"))
        assert brain._language_follow.settled_turns == 1
        await language_follow.rewound(brain, HINDI[0], heard=True)
        assert brain._language_follow.settled_turns == 0
        await turn(brain, f"{HINDI[0]} अभी तक")
        assert brain._caller_language_confirmed and brain._language_follow.settled_turns == 1

    async def test_words_the_label_holds_for_move_the_call_with_it(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{ENGLISH[0]} {ENGLISH[1]}", ("en-IN", ENGLISH[1]))
        assert brain._conversation_language == "en-IN"

    async def test_the_current_language_is_confirmed_by_its_own_words(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{self.NAME} {HINDI[0]}", ("hi-IN", HINDI[0]))
        assert brain._caller_language_confirmed and brain._language_follow.settled_turns == 1

    async def test_only_at_the_edges_of_the_turn_the_marks_do_not_count(self):
        # What is left of a turn a notice was cut out of has lost the marks at its two edges.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{ENGLISH[0]} {HINDI[0]}", ("en-IN", ENGLISH[0]), ("hi-IN", f"{HINDI[0]}?"))
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn"
        # Inside the turn a word with a mark is a word of another final.
        words = f"{HINDI[0]} {self.NAME} {HINDI[1]}".split()
        assert language_follow._placed(words, (("en-IN", f"{self.NAME}.", None),)) == []

    async def test_with_a_label_out_of_place_they_do_not_carry_another_label(self):
        # One word under a label, and a final a notice was cut out of: its label has no place
        # in the turn, and its words are not the one word's.
        brain = make_brain(language="hi-IN", languages=("hi-IN", "mr-IN", "en-IN"))
        await turn(brain, "आज मुझे फूल खरीदने हैं", ("mr-IN", "आज"), ("hi-IN", "recorded. मुझे फूल खरीदने हैं"))
        assert brain._conversation_language == "hi-IN" and brain._language_follow.nominee is None

    async def test_the_turn_is_read_in_the_order_it_was_said(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        raw = heard(heard(None, "hi-IN", "गमला"), "hi-IN", "चाहिए")
        parts, newest, complete, _ = language_follow._spoken(
            brain, "sarvam", raw, "मुझे गमला violet planter चाहिए", raw.segments,
        )
        assert parts == [("", "मुझे"), ("hi-IN", "गमला"), ("", "violet planter"), ("hi-IN", "चाहिए")]
        assert (newest, complete) == ("hi-IN", True)
        # Every part has its finals, and no part has none.
        for label, text in ((raw, "गमला चाहिए"), (None, "गमला चाहिए"), (None, "")):
            parts, _, _, ends = language_follow._spoken(
                brain, "sarvam", label, text, label.segments if label else (),
            )
            assert len(parts) == len(ends)
        parts, _, _, ends = language_follow._spoken(brain, "sarvam", raw, "गमला चाहिए", raw.segments)
        assert (parts, ends) == ([("hi-IN", "गमला चाहिए")], [["गमला", "चाहिए"]])


class TestTheTurnAsAWhole:
    """A label speaks for its own words; the turn as a whole can still say no."""
    ASKED, NAME = "दुकान कहाँ", "blue moon bakery"

    async def test_a_name_at_the_end_of_a_question_is_not_its_language(self):
        said = f"{self.ASKED} {self.NAME}"
        for finals in (
            (("hi-IN", self.ASKED), ("en-IN", self.NAME)),       # both finals labelled as they are
            (("hi-IN", self.ASKED), ("en-IN", "bakery")),        # the start of the name without a label
            (("en-IN", "bakery"),),
        ):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, *finals)
            assert brain._conversation_language == "hi-IN", finals
            brain = await settled()
            await turn(brain, said, *finals)
            assert brain._language_follow.nominee is None, finals
        assert events(brain, "language_switch_blocked") == []    # the one word was too few anyway
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, said, ("hi-IN", self.ASKED), ("en-IN", self.NAME))
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "rest_of_turn"

    async def test_a_turn_that_ends_in_the_language_of_the_call_is_not_one_in_another(self):
        for name in (self.NAME, "violet garden planter shops"):     # the second outweighs the question
            said = f"{name} {self.ASKED}"
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, ("en-IN", name), ("hi-IN", self.ASKED))
            assert brain._conversation_language == "hi-IN", name
            brain = await settled()
            await turn(brain, said, ("en-IN", name), ("hi-IN", self.ASKED))
            assert brain._language_follow.nominee is None, name
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "current_language_in_turn"

    async def test_a_sentence_in_another_language_after_two_words_still_moves_the_call(self):
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        english = f"{ENGLISH[0]} {ENGLISH[1]}"
        await turn(brain, f"{self.ASKED} {english}", ("hi-IN", self.ASKED), ("en-IN", english))
        assert brain._conversation_language == "en-IN"
        # So does one after a single word under the label of the call (short labels are often wrong).
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"दुकान {TELUGU[0]}", ("hi-IN", "दुकान"), ("te-IN", TELUGU[0]))
        assert brain._conversation_language == "te-IN"

    async def test_a_turn_that_reads_as_another_language_does_not_confirm_the_current_one(self):
        # A place under the label of the bot's language, and a question in the caller's own.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        place, asked = "नया डाक घर", "ఎక్కడికి వెళ్ళాలండి"
        await turn(brain, f"{place} {asked}", ("hi-IN", place), ("te-IN", asked))
        state = brain._language_follow
        assert not brain._caller_language_confirmed and state.settled_turns == 0
        assert brain._conversation_language == "hi-IN"
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))           # the next turn is free to move it
        assert brain._conversation_language == "te-IN"

    async def test_a_turn_in_the_current_language_with_a_name_ends_a_nomination(self):
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        assert brain._language_follow.nominee == "te-IN"
        name, asked = "Om Sai Inn", "विश्वविद्यालय पहुँचाइए"
        await turn(brain, f"{name} {asked}", ("en-IN", name), ("hi-IN", asked))
        assert brain._language_follow.nominee is None
        # In the other order too: the name is contradicted by the turn, and the turn reads as Hindi.
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(brain, f"{asked} {name}", ("hi-IN", asked), ("en-IN", name))
        assert brain._language_follow.nominee is None

    async def test_a_name_before_a_question_ends_the_nomination_of_a_third_language(self):
        name = "violet garden planter shops"                  # outweighs the question: Hindi is not confirmed
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(brain, f"{name} {self.ASKED}", ("en-IN", name), ("hi-IN", self.ASKED))
        blocked = events(brain, "language_switch_blocked")[-1]
        assert (blocked["reason"], blocked["detected"]) == ("current_language_in_turn", "en-IN")
        assert brain._language_follow.nominee is None
        await turn(brain, TELUGU[1], ("te-IN", TELUGU[1]))
        assert brain._conversation_language == "hi-IN"         # one turn again, not the second of two
        # A turn that says nothing leaves the nomination its one gap.
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(brain, "हाँ", ("hi-IN", "हाँ"))
        await turn(brain, TELUGU[1], ("te-IN", TELUGU[1]))
        assert brain._conversation_language == "te-IN"

    async def test_a_nominated_language_the_turn_reads_in_keeps_its_gap(self):
        # A town under the label of the call, a name, and two words of the nominated language.
        town, name, asked = "पुणे", "Om Sai Inn", "విశ్వవిద్యాలయానికి తీసుకెళ్లండి"
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, f"{town} {name} {asked}", ("hi-IN", town), ("en-IN", name), ("te-IN", asked),
        )
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "rest_of_turn"
        assert brain._language_follow.nominee == "te-IN"
        await turn(brain, TELUGU[1], ("te-IN", TELUGU[1]))
        assert brain._conversation_language == "te-IN"
        # Also when the name is so long that the turn reads in no language.
        name = "Wellington Boulevard Emporium"
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, f"{town} {name} {asked}", ("hi-IN", town), ("en-IN", name), ("te-IN", asked),
        )
        assert brain._language_follow.nominee == "te-IN"
        await turn(brain, TELUGU[1], ("te-IN", TELUGU[1]))
        assert brain._conversation_language == "te-IN"

    async def test_a_stopped_turn_that_does_not_end_in_the_call_s_language_spends_one_gap(self):
        town, name = "पुणे", "Om Sai Inn"
        for finals in (
            # Hesitations inside a short answer in the nominated language.
            (("hi-IN", town), ("en-IN", name), ("te-IN", "hmm uhh umm నీరు కావాలి")),
            # A number under the nominated language's label, its sentence under none, a town.
            (("te-IN", "5"), ("", TELUGU[1]), ("hi-IN", town)),
        ):
            brain = await settled()
            await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
            said = " ".join(words for _, words in finals)
            await turn(brain, said, *(final for final in finals if final[0]))
            assert brain._language_follow.nominee == "te-IN", finals
            await turn(brain, TELUGU[1], ("te-IN", TELUGU[1]))
            assert brain._conversation_language == "te-IN", finals

    async def test_one_word_of_a_nominated_language_before_a_name_and_a_word_of_the_call(self):
        # A town in the nominated language's script, a name, a word of the call: the turn ends
        # in the language of the call (a first reading that was corrected looks the same).
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, "హైదరాబాద్ Om Sai Inn दुकान",
            ("te-IN", "హైదరాబాద్"), ("en-IN", "Om Sai Inn"), ("hi-IN", "दुकान"),
        )
        assert brain._language_follow.nominee is None

    async def test_a_number_under_the_label_of_the_call_is_not_where_the_turn_ends(self):
        town = "पुणे"
        for tail in ("5", "10:30", "जी"):
            said = f"{town} {TELUGU[1]} {tail}"
            # The language was nominated by the turn before: this one is its second.
            brain = await settled()
            await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
            await turn(brain, said, ("hi-IN", town), ("te-IN", TELUGU[1]), ("hi-IN", tail))
            assert brain._conversation_language == "te-IN", tail
            # Without that it earns nothing (a name before a number looks the same).
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, ("hi-IN", town), ("te-IN", TELUGU[1]), ("hi-IN", tail))
            assert brain._conversation_language == "hi-IN", tail
        # A word of the call that says something, at the end, is where it ends.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(
            brain, f"{town} {TELUGU[0]} दुकान", ("hi-IN", town), ("te-IN", TELUGU[0]), ("hi-IN", "दुकान"),
        )
        assert brain._conversation_language == "hi-IN"
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "current_language_in_turn"

    async def test_a_nominated_language_finishes_whatever_label_a_word_that_says_nothing_has(self):
        # Marathi is not a language of this bot. A second sentence in a language already
        # nominated moves the call as it does when the small word after it has a label the bot
        # speaks, or none.
        for tail in ("जी", "5"):
            for label in ("mr-IN", "hi-IN"):
                brain = await settled()
                await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
                assert brain._conversation_language == "hi-IN"
                await turn(brain, f"{ENGLISH[1]} {tail}", ("en-IN", ENGLISH[1]), (label, tail))
                assert brain._conversation_language == "en-IN", (tail, label)
            # A town under that label before it, a number of the call after it.
            brain = await settled()
            await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
            await turn(
                brain, f"पुणे {ENGLISH[1]} {tail}", ("mr-IN", "पुणे"), ("en-IN", ENGLISH[1]), ("hi-IN", tail),
            )
            assert brain._conversation_language == "en-IN", tail
            # Without the nomination it earns nothing, as with a label the bot speaks.
            brain = await settled()
            await turn(brain, f"{ENGLISH[1]} {tail}", ("en-IN", ENGLISH[1]), ("mr-IN", tail))
            assert brain._conversation_language == "hi-IN" and brain._language_follow.nominee is None
        # A refusal after it is an answer in another language: the call stays.
        brain = await settled()
        await turn(brain, ENGLISH[0], ("en-IN", ENGLISH[0]))
        await turn(brain, f"{ENGLISH[1]} नहीं", ("en-IN", ENGLISH[1]), ("mr-IN", "नहीं"))
        assert brain._conversation_language == "hi-IN"

    async def test_a_name_before_an_answer_in_the_call_s_language_earns_nothing(self):
        name = "blue moon bakery"
        for answer in ("नहीं", "हाँ जी", "टावर5", "टावर-5", "टावर 5", "जी धन्यवाद"):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, f"{name} {answer}", ("en-IN", name), ("hi-IN", answer))
            assert brain._conversation_language == "hi-IN", answer
            brain = await settled()
            for _ in range(2):
                await turn(brain, f"{name} {answer}", ("en-IN", name), ("hi-IN", answer))
            assert brain._conversation_language == "hi-IN", answer
        # Nor when the answer came under the label of a language the bot does not speak, or a
        # town under such a label came first.
        for said, finals in (
            (f"{name} नहीं", (("en-IN", name), ("mr-IN", "नहीं"))),
            (
                "पुणे violet garden planter shops नहीं",
                (("mr-IN", "पुणे"), ("en-IN", "violet garden planter shops"), ("hi-IN", "नहीं")),
            ),
        ):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, *finals)
            assert brain._conversation_language == "hi-IN", finals
            assert events(brain, "language_switch_blocked")[-1]["failed"] == "order"
        # Nor do three yeses or noes under another label before a word of thanks.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, "yes yes yes जी धन्यवाद", ("en-IN", "yes yes yes"), ("hi-IN", "जी धन्यवाद"))
        assert brain._conversation_language == "hi-IN"

    async def test_a_name_in_the_call_s_language_before_a_sentence_in_another_is_a_name(self):
        name = "श्री गणेश भवन"
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{name} {TELUGU[0]}", ("hi-IN", name), ("te-IN", TELUGU[0]))
        assert brain._conversation_language == "te-IN"
        brain = await settled()
        for line in TELUGU:
            await turn(brain, f"{name} {line}", ("hi-IN", name), ("te-IN", line))
        assert brain._conversation_language == "te-IN"

    async def test_words_under_no_label_after_a_name_can_only_withhold(self):
        for said, finals in (
            # A name, the question in the call's language without a label, a courtesy word.
            (
                "హైదరాబాద్ విశ్వవిద్యాలయానికి దగ్గర दुकान कहाँ है जी",
                (("te-IN", "హైదరాబాద్ విశ్వవిద్యాలయానికి దగ్గర"), ("hi-IN", "जी")),
            ),
            # A name, a word of the call's language, another name without a label.
            ("blue moon bakery पास Wellington", (("en-IN", "blue moon bakery"), ("hi-IN", "पास"))),
        ):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, *finals)
            assert brain._conversation_language == "hi-IN", said

    async def test_a_turn_that_ends_in_the_call_s_language_after_a_title_keeps_it_the_caller_s(self):
        # A title that stands on its own under another label, two words of the call at the end:
        # no turn is counted, but a short answer that follows may be read again in it.
        brain = make_brain(language="hi-IN", languages=("hi-IN", "mr-IN", "en-IN"))
        title, asked = "माझे नवीन पुस्तकालय", "कहाँ है"
        await turn(brain, f"{title} {asked}", ("mr-IN", title), ("hi-IN", asked))
        assert brain._conversation_language == "hi-IN" and brain._caller_language_confirmed
        assert brain._language_follow.settled_turns == 0
        # The same language under two forms of its tag is one language.
        for first, last in (("hi-IN", "hi"), ("hi", "hi-IN")):
            brain = make_brain(language="hi-IN", languages=("hi-IN", "mr-IN", "en-IN"))
            await turn(brain, f"{title} {asked} जी", ("mr-IN", title), (first, asked), (last, "जी"))
            assert brain._conversation_language == "hi-IN", (first, last)
            assert brain._caller_language_confirmed, (first, last)
        # Not when a word under a third label came last, even one that says nothing: the last
        # label is not the call's, and a short answer after it is not read again in it.
        brain = make_brain(language="hi-IN", languages=("hi-IN", "mr-IN", "en-IN"))
        await turn(
            brain, f"{title} {asked} okay", ("mr-IN", title), ("hi-IN", asked), ("en-IN", "okay"),
        )
        assert brain._conversation_language == "hi-IN" and not brain._caller_language_confirmed

    async def test_the_last_final_under_a_label_speaks_for_itself(self):
        # A place in another script under the label of the call, then a word of the call in a
        # final of its own: the turn ends in the language of the call.
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, "Om Sai Inn హైదరాబాద్ విశ్వవిద్యాలయానికి कहाँ",
            ("en-IN", "Om Sai Inn"), ("hi-IN", "హైదరాబాద్ విశ్వవిద్యాలయానికి"), ("hi-IN", "कहाँ"),
        )
        assert brain._language_follow.nominee is None
        # A number in a final of its own after that word changes nothing.
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, "Om Sai Inn హైదరాబాద్ విశ్వవిద్యాలయానికి कहाँ 5",
            ("en-IN", "Om Sai Inn"), ("hi-IN", "హైదరాబాద్ విశ్వవిద్యాలయానికి"), ("hi-IN", "कहाँ"),
            ("hi-IN", "5"),
        )
        assert brain._language_follow.nominee is None

    async def test_a_word_whose_script_is_not_its_label_s_does_not_end_a_nomination(self):
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, "Om Sai Inn నీరు కావాలి హైదరాబాద్",
            ("en-IN", "Om Sai Inn"), ("te-IN", "నీరు కావాలి"), ("hi-IN", "హైదరాబాద్"),
        )
        assert brain._language_follow.nominee == "te-IN"

    async def test_a_number_under_its_label_does_not_keep_a_nomination(self):
        # A name, a place written in the nominated language's script under no label, a number
        # under its label, a word of the call: nothing here was said in the nominated language.
        name, place, word = "Om Sai Inn", "విశ్వవిద్యాలయానికి హైదరాబాద్", "दुकान"
        brain = await settled()
        await turn(brain, TELUGU[0], ("te-IN", TELUGU[0]))
        await turn(
            brain, f"{name} {place} 5 {word}", ("en-IN", name), ("te-IN", "5"), ("hi-IN", word),
        )
        assert brain._language_follow.nominee is None

    async def test_a_name_before_a_sentence_in_a_third_language_is_not_a_mixed_turn(self):
        name = "Om Sai Inn"
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"{name} {TELUGU[0]}", ("en-IN", name), ("te-IN", TELUGU[0]))
        assert brain._conversation_language == "te-IN"
        # A settled call takes it as one turn of that language.
        brain = await settled()
        await turn(brain, f"{name} {TELUGU[0]}", ("en-IN", name), ("te-IN", TELUGU[0]))
        assert (brain._conversation_language, brain._language_follow.nominee) == ("hi-IN", "te-IN")
        # The name last, or the language of the call among the two: mixed, as before.
        for said, finals in (
            (f"{TELUGU[0]} {name}", (("te-IN", TELUGU[0]), ("en-IN", name))),
            (f"{TELUGU[0]} {name} 5", (("te-IN", TELUGU[0]), ("en-IN", name), ("te-IN", "5"))),
            # A time, or a bare yes in its own script, is not where the turn ends either.
            (f"{TELUGU[0]} {name} 10:30", (("te-IN", TELUGU[0]), ("en-IN", name), ("te-IN", "10:30"))),
            (f"{TELUGU[0]} {name} అవును", (("te-IN", TELUGU[0]), ("en-IN", name), ("te-IN", "అవును"))),
            # Two names, then a question of the call's language that came without a label.
            (
                "Om Sai Inn హైదరాబాద్ విశ్వవిద్యాలయానికి దగ్గర दुकान कहाँ है जी",
                (("en-IN", name), ("te-IN", "హైదరాబాద్ విశ్వవిద్యాలయానికి దగ్గర"), ("hi-IN", "जी")),
            ),
            (f"{HINDI[0]} {TELUGU[0]}", (("hi-IN", HINDI[0]), ("te-IN", TELUGU[0]))),
        ):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, said, *finals)
            assert brain._conversation_language == "hi-IN", said
            assert events(brain, "language_switch_blocked")[-1]["reason"] == "mixed_turn", said

    async def test_a_turn_neither_language_reads_ends_what_a_weak_one_began(self):
        weak, place = ("hmm orchid bloom ok", "hmm violet garden ok"), "Wellington Boulevard"
        for finals in (
            (("hi-IN", self.ASKED), ("en-IN", place)),
            (("en-IN", place), ("hi-IN", self.ASKED)),
            (("", self.ASKED), ("en-IN", place)),              # the question came without a label
        ):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, weak[0], ("en-IN", weak[0]))
            assert brain._language_candidate_count == 1
            said = " ".join(words for _, words in finals)
            await turn(brain, said, *(final for final in finals if final[0]))
            assert brain._language_candidate_count == 0, finals
            await turn(brain, weak[1], ("en-IN", weak[1]))
            assert brain._conversation_language == "hi-IN", finals
        # Two such turns one after the other still move a call that has not settled.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        for said in weak:
            await turn(brain, said, ("en-IN", said))
        assert brain._conversation_language == "en-IN"

    async def test_a_language_the_bot_does_not_speak_is_noticed_after_a_word_of_the_call(self):
        asked = ("मला उद्या सकाळी पुण्याला जायचे आहे", "माझे सामान अजून आले नाही")
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        said = []
        brain._speak_unsupported_language_notice = lambda language: _collect(said, language)
        for word, words in zip(("Depot", "Counter"), asked):
            await turn(brain, f"{word} {words}", ("en-IN", word), ("mr-IN", words))
        assert said == ["mr-IN"] and brain._conversation_language == "en-IN"
        # Not when the turn ends in the language of the call.
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        brain._speak_unsupported_language_notice = lambda language: _collect(said, language)
        for words in asked:
            await turn(brain, f"{words} {ENGLISH[0]}", ("mr-IN", words), ("en-IN", ENGLISH[0]))
        assert said == ["mr-IN"]

    async def test_a_label_the_turn_contradicts_does_not_hide_one_it_supports(self):
        # A name under one label, then a sentence in a third language, its end labelled.
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        name, start, end = "Om Sai Inn", " ".join(HINDI[0].split()[:-2]), " ".join(HINDI[0].split()[-2:])
        await turn(brain, f"{name} {start} {end}", ("en-IN", name), ("hi-IN", end))
        assert brain._conversation_language == "hi-IN"
        # Two words of it alone are not enough: the call waits.
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        await turn(brain, f"{name} {end}", ("en-IN", name), ("hi-IN", end))
        assert brain._conversation_language == "te-IN"
        assert events(brain, "language_switch_blocked")[-1]["reason"] == "rest_of_turn"

    async def test_without_real_content_under_any_label_the_newest_label_is_read(self):
        # One word under another label inside a sentence of the current language.
        brain = make_brain(language="hi-IN", languages=("hi-IN", "mr-IN", "en-IN"))
        await turn(brain, "मुझे आज नए गमले खरीदने हैं जी", ("hi-IN", "मुझे"), ("mr-IN", "आज"), ("hi-IN", "जी"))
        assert brain._conversation_language == "hi-IN" and brain._caller_language_confirmed
        # The caller went to English: its first and last word labelled, a courtesy word between.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(
            brain, f"Well जी {ENGLISH[0]} today", ("en-IN", "Well"), ("hi-IN", "जी"), ("en-IN", "today"),
        )
        assert brain._conversation_language == "en-IN"

    async def test_a_labelled_part_of_a_turn_in_the_current_language_confirms_it(self):
        for finals in ((("hi-IN", "मुझे अपने"),), (("hi-IN", "है"),)):
            brain = make_brain(language="hi-IN", languages=LANGUAGES)
            await turn(brain, HINDI[0], *finals)
            assert brain._caller_language_confirmed and brain._language_follow.settled_turns == 1
        # Not when the rest of the turn is in another language.
        brain = make_brain(language="hi-IN", languages=LANGUAGES)
        await turn(brain, f"जी {ENGLISH[0]}", ("hi-IN", "जी"))
        assert not brain._caller_language_confirmed and brain._conversation_language == "hi-IN"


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
        alone = decision(language_request="Telugu", language_only=True)
        before = alone.model_dump()
        await language_follow.follow_request(brain, alone)
        assert alone.model_dump() == before          # the decision is the model's
        assert language_follow.pauses_workflow(brain, None)
        assert not language_follow.pauses_workflow(brain, "yes")       # an option was read from it
        # A turn that says more answers in its own words: the workflow reads them.
        await brain._maybe_switch_language(HINDI[0], "hi-IN")
        await language_follow.follow_request(brain, decision(language_request="Tamil"))
        assert not language_follow.pauses_workflow(brain, None)
        for answered in (
            {"signal": "affirm"}, {"option": "yes"}, {"needs_clarification": True},
            {"decision": "ambiguous"}, {"slots": {"planter": {"status": "provided", "value": "violet"}}},
            {"slots": {"planter": {"status": "refused"}}},
            {"tool_request": {"name": "lookup"}},
        ):
            await brain._maybe_switch_language(HINDI[0], "hi-IN")
            assert not brain._language_follow.request_alone            # each turn starts without it
            turn = parse_decision({
                "confidence": 0.9, "language_request": "Tamil", "language_only": True, **answered,
            })
            await language_follow.follow_request(brain, turn)
            assert not language_follow.pauses_workflow(brain, None), answered

    async def test_the_language_of_the_call_changes_nothing(self):
        brain = await settled()
        assert not await language_follow.follow_request(brain, decision(language_request="Hindi"))
        assert not events(brain, "language_detected")

    async def test_a_language_the_bot_does_not_speak_is_said_when_asked_and_not_endlessly(self):
        # Until 2026-12-23 the notice was spoken once per call: a caller who
        # asked again heard only the business question, in the language they
        # had just declined. It is now said again for a repeated request, up
        # to voice_unsupported_language_max_requests times (default 2).
        brain = await settled()
        said = []
        brain._speak_unsupported_language_notice = lambda language: _collect(said, language)
        for _ in range(4):
            assert not await language_follow.follow_request(brain, decision(language_request="Bengali"))
        assert brain._conversation_language == "hi-IN"
        assert said == ["bn", "bn"]
        assert events(brain, "language_request_unavailable") == [{"language": "bn"}] * 4

    async def test_with_the_bound_off_the_notice_is_said_once_per_call(self):
        brain = await settled()
        brain._unsupported_language_max_requests = 0
        said = []
        brain._speak_unsupported_language_notice = lambda language: _collect(said, language)
        for _ in range(3):
            assert not await language_follow.follow_request(brain, decision(language_request="Bengali"))
        assert said == ["bn"]

    async def test_an_unknown_language_name_is_answered_without_a_promise(self):
        brain = await settled()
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
        said = {"signal": "other", "confidence": 0.9}
        assert parse_decision({**said, "language_request": " Tamil "}).language_request == "Tamil"
        assert parse_decision({"signal": "other", "language_request": True}).language_request == ""
        assert "language_request" not in parse_decision({"signal": "other"}).model_dump()
        assert "language_only" not in parse_decision({"signal": "other", "language_only": "yes"}).model_dump()
        assert not parse_decision({"signal": "other", "language_only": True}).language_only
        # One word: a qualifier is not read as a language.
        for qualified in ("No Gujarati", "Not English", "Hindi Gujarati", "Indian English"):
            assert parse_decision({"signal": "other", "language_request": qualified}).language_request == ""
        for other_text in ("ta-blue-pot", "Talk about the blue pot", "x", "Tamil 2"):
            assert parse_decision({"signal": "other", "language_request": other_text}).language_request == ""
        # The request can be all the model returned.
        assert parse_decision({"language_request": "Gujarati", "confidence": 0.9}).language_request == "Gujarati"
        assert parse_decision({"language_request": "blue pot 2", "confidence": 0.9}) is None
        # Words that name no language of the platform are not a decision.
        assert parse_decision({"language_request": "blue pots", "confidence": 0.9}) is None
        for code in ("gu_IN", "ta-IN", "en_IN"):
            assert parse_decision({**said, "language_request": code}).language_request
            assert parse_decision({"language_request": code, "confidence": 0.9}) is not None

    def test_a_request_that_is_all_the_turn_says_states_nothing_else(self):
        alone = {"language_request": "Tamil", "language_only": True, "confidence": 0.9}

        def parsed(fields):
            return parse_decision(
                fields, allowed_intents={"planter_label"}, allowed_signals=("affirm", "wrong_person", "other"),
            )

        stated = parsed({**alone, "intent": "planter_label", "decision": "confirmed", "option": None})
        assert stated.language_only and stated.intent is None and stated.decision == "unrelated"
        for answer in (
            {"signal": "affirm"}, {"option": "yes"}, {"needs_clarification": True},
            {"decision": "ambiguous"}, {"slots": {"planter": "violet"}},
            {"slots": {"planter": {"status": "refused"}}}, {"tool_request": {"name": "lookup"}},
            {"confidence": 0.4}, {"language_request": "blue pots"},
        ):
            kept = parsed({**alone, "intent": "planter_label", **answer})
            assert not kept.language_only and kept.intent == "planter_label", answer
        # An identity verdict with nothing that answers is not an answer.
        assert parsed({**alone, "decision": "denied"}).decision == "unrelated"
        # A signal the model wrote where the intent goes is still the signal.
        wrong = parsed({**alone, "intent": "wrong_person", "decision": "denied"})
        assert (wrong.signal, wrong.decision, wrong.language_only) == ("wrong_person", "denied", False)
        # A turn rejected as an injection attempt changes no language.
        rejected = parsed({**alone, "scope": "injection_attempt"})
        assert (rejected.language_request, rejected.language_only) == ("", False)
        # A request counts only with a confidence the model really gave, whatever else is there.
        for confidence in (True, "NaN", "Infinity", None, 10 ** 310):
            assert parse_decision({"language_request": "Tamil", "language_only": True, "confidence": confidence}) is None
            for empty in ({"signal": None}, {"slots": {}}):
                kept = parsed({**alone, "confidence": confidence, **empty})
                assert kept is None or (kept.language_request, kept.language_only) == ("", False)
        assert parse_decision({"language_request": "Tamil", "confidence": "0.9"}) is not None

    def test_names_and_codes(self):
        names = ("Tamil", "hindi", "ta-IN", "en_IN", "Indian English", "No Tamil", "Klingon", "ta-blue-pot", "", None)
        assert [language_code(name) for name in names] == ["ta", "hi", "ta", "en", "", "", "", "", "", ""]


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

    async def test_one_asking_waits_for_one_rewrite(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain, result=None)             # the rewrite fails
        language_follow.prepare_call_language(brain, QUESTION)
        for _ in range(3):
            await asyncio.sleep(0)                           # it has failed before the question is asked
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert calls == [QUESTION]                           # no second one kept the question waiting
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert calls == [QUESTION, QUESTION]                 # the next asking tries again

    async def test_a_rewrite_that_failed_for_an_earlier_asking_is_made_again(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        results, calls = [None, "మీ ఆర్డర్ నంబర్ ఏమిటి?"], []

        async def adapt(script):
            calls.append(script)
            return results[len(calls) - 1]

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        assert language_follow.ready_in_call_language(brain, QUESTION) == QUESTION   # not waited for
        for _ in range(3):
            await asyncio.sleep(0)
        brain._turn_counter += 1
        assert await language_follow.in_call_language(brain, QUESTION) == results[1]
        assert len(calls) == 2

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
        exact = brain._pending_workflow_question = language_follow.asked(QUESTION, exact=True)
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION
        assert language_follow.ready_in_call_language(brain, QUESTION) == QUESTION
        assert calls == []
        # The rule is the step's: another step with the same words has its own,
        # and a turn taken back restores the question with the rule it had.
        brain._pending_workflow_question = language_follow.asked(QUESTION, exact=False)
        assert await language_follow.in_call_language(brain, QUESTION) != QUESTION
        brain._pending_workflow_question = exact
        assert await language_follow.in_call_language(brain, QUESTION) == QUESTION

    async def test_the_text_its_step_authored_for_the_language_comes_first(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = self.adapted(brain)
        telugu, hindi = "మీ ఆర్డర్ నంబర్ ఏమిటి?", "आपका ऑर्डर नंबर क्या है?"
        brain._conversation_language = "te-IN"
        brain._pending_workflow_question = language_follow.asked(
            telugu, exact=True, prompts={"text": {"": QUESTION, "te": telugu, "hi": hindi}},
        )
        assert language_follow.ready_in_call_language(brain, telugu) == telugu
        brain._conversation_language = "hi-IN"               # the call moved on
        assert language_follow.ready_in_call_language(brain, telugu) == hindi
        assert await language_follow.in_call_language(brain, telugu) == hindi
        brain._conversation_language = "en-IN"               # back in the bot's own language
        assert await language_follow.in_call_language(brain, telugu) == QUESTION
        assert calls == []                                   # no model was asked
        brain._conversation_language = "ta-IN"               # no text for it: the usual rule
        assert language_follow.ready_in_call_language(brain, telugu) == QUESTION
        assert calls == []                                   # exact: never rewritten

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
        brain._conversation_language = "te-IN"               # back: made again when needed
        release.clear()
        assert language_follow.ready_in_call_language(brain, QUESTION) == QUESTION
        release.set()
        await brain._language_follow.rewrites[("te-IN", QUESTION)]
        assert language_follow.ready_in_call_language(brain, QUESTION) == "மீ ఆర్డర్"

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
        assert await language_follow.in_call_language(brain, QUESTION) == ""       # nothing more is said
        assert not brain._language_follow.rewrites

    async def test_a_reply_waiting_for_a_rewrite_says_nothing_once_the_call_is_over(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)

        async def adapt(script):
            await asyncio.Event().wait()

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        waiting = asyncio.create_task(language_follow.in_call_language(brain, QUESTION))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        language_follow.close(brain)
        assert await waiting == ""

    async def test_a_prompt_that_does_not_wait_tries_a_failed_rewrite_again(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        calls = self.adapted(brain, result=None)
        for attempt in (1, 2):
            assert language_follow.ready_in_call_language(brain, QUESTION) == QUESTION
            await brain._language_follow.rewrites[("te-IN", QUESTION)]
            assert len(calls) == attempt
        # What a first asking spoke replaces a rewrite that failed.
        language_follow.remember(brain, QUESTION, "మీ ఆర్డర్ నంబర్ చెప్పండి.")
        assert language_follow.ready_in_call_language(brain, QUESTION) == "మీ ఆర్డర్ నంబర్ చెప్పండి."
        assert len(calls) == 2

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


GARDEN = {"": "Which planter would you like?", "hi": "आपको कौन सा गमला चाहिए?", "te": "మీకు ఏ కుండీ కావాలి?"}
FORMS = {"short": {}, "text": GARDEN}        # what the step has per language: nothing short, its texts


def garden(**config):
    """A workflow that waits on one free-text question, authored in three languages."""
    return {"id": "wf", "version": 1, "name": "garden", "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "planter", "kind": "ask", "config": {
            "question": GARDEN[""], "variable": "planter", "entityType": "text",
            "textByLanguage": {"hi": GARDEN["hi"], "te": GARDEN["te"]}, **config,
        }},
        {"id": "finish", "kind": "end", "config": {"text": "Done."}},
    ], "edges": [{"from": "start", "to": "planter"}, {"from": "planter", "to": "finish"}]}


class TestTheWaitingWorkflowStep:
    @pytest.fixture
    def engine(self, monkeypatch):
        from langgraph.checkpoint.memory import MemorySaver

        import shared.orchestration.workflow_engine as wfe

        self.definition = garden()
        monkeypatch.setattr(wfe, "load_workflow_definition", lambda *args: self.definition)
        engine = wfe.WorkflowEngine()
        engine._checkpointer = MemorySaver()
        return engine

    async def slots(self, engine, session):
        graph = await engine._get_definition_graph(self.definition)
        state = await graph.aget_state({"configurable": {"thread_id": f"{session}:garden"}})
        return state.values.get("awaiting"), state.values.get("slots")

    async def call(self, engine, *decisions):
        from tests.unit.test_agentic_orchestration import _AgenticLLMStub, make_agentic_brain

        llm = _AgenticLLMStub([{"confidence": 0.95, **fields} for fields in decisions])
        brain = make_agentic_brain(llm=llm, goal_policy={"role": "Garden desk"}, workflows=engine)
        brain._config.languages = ["hi-IN", "te-IN", "en-IN"]
        brain._active_workflow = "garden"
        brain._workflow_ever_routed = True
        return brain

    async def turn(self, brain, line):
        await brain._maybe_switch_language(line, None)
        await brain._handle_turn(line)

    def said(self, brain):
        from pipecat.frames.frames import TextFrame

        return [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]

    async def test_the_engine_gives_the_question_as_authored_for_each_language(self, engine):
        args = dict(tenant_id="t", bot_id="b", session_id="s", workflow_name="garden")
        first = await engine.handle_turn_detailed(**args, user_text="start", language="hi-IN")
        assert first["nodeResumePrompt"] == GARDEN["hi"]
        assert first["nodePromptByLanguage"] == FORMS and first["nodePromptExact"] is False
        paused = await engine.handle_turn_detailed(
            **args, user_text="a side remark", language="te-IN", pause_for_context=True,
        )
        assert paused["nodeResumePrompt"] == GARDEN["te"]
        assert paused["nodePromptByLanguage"] == FORMS

    @pytest.mark.parametrize("request_only", [
        {"next_action": "answer"}, {"next_action": "continue_workflow"},
        {"next_action": "answer", "signal": "other"},
    ])
    async def test_a_turn_that_only_asks_for_a_language_is_not_its_answer(self, engine, request_only):
        brain = await self.call(
            engine, {"next_action": "continue_workflow"},
            {"language_request": "Telugu", "language_only": True, **request_only},
            {"next_action": "continue_workflow"},
        )
        session = brain._recorder.session_id
        await self.turn(brain, "मुझे बगीचे के लिए एक गमला चाहिए")
        assert brain._pending_workflow_question == GARDEN["hi"]
        await self.turn(brain, "Please use Telugu for the garden tour")
        assert brain._conversation_language == "te-IN"
        assert await self.slots(engine, session) == ("planter", {})        # nothing was saved
        assert self.said(brain)[-1] == GARDEN["te"]                        # asked again, as authored
        assert not brain._language_follow.rewrites                         # no model rewrote it
        await self.turn(brain, "the violet one with the wide rim")
        assert await self.slots(engine, session) == (None, {"planter": "the violet one with the wide rim"})

    @pytest.mark.parametrize("also", [{}, {"signal": "affirm", "language_only": True}])
    async def test_an_answer_that_also_asks_for_a_language_is_still_an_answer(self, engine, also):
        brain = await self.call(
            engine, {"next_action": "continue_workflow"},
            {"next_action": "continue_workflow", "language_request": "Telugu", **also},
        )
        await self.turn(brain, "मुझे बगीचे के लिए एक गमला चाहिए")
        await self.turn(brain, "The violet one, and please use Telugu")
        awaiting, slots = await self.slots(engine, brain._recorder.session_id)
        assert awaiting is None and "planter" in slots
        assert brain._conversation_language == "te-IN"

    async def test_a_request_does_not_settle_an_answer_the_decision_left_unclear(self, engine):
        brain = await self.call(
            engine, {"next_action": "continue_workflow"},
            {"next_action": "clarify", "language_request": "Telugu", "language_only": True,
             "needs_clarification": True, "decision": "ambiguous"},
        )
        session = brain._recorder.session_id
        await self.turn(brain, "मुझे बगीचे के लिए एक गमला चाहिए")
        await self.turn(brain, "Maybe that one, in Telugu please")
        assert events(brain, "workflow_answer_needs_clarification")
        assert await self.slots(engine, session) == ("planter", {})
        assert self.said(brain)[-1] == GARDEN["te"]


WAITING_STEP_KEYS = (
    "nodePrompt", "nodeResumePrompt", "nodePromptExact", "nodePromptByLanguage", "awaitingKind",
    "awaitingAsk", "awaitingIdentifierConfirmation", "awaitingIdentifier", "awaitingSignals",
    "awaitingEdges", "awaitingOptions", "awaitingPlainYes", "awaitingExactAhead",
)


class TestAPausedStepIsTheSameStep:
    """A pause describes the waiting step as the turn that reached it did."""

    async def test_an_identifier_being_confirmed_stays_a_yes_or_no_question(self, monkeypatch):
        from tests.unit import test_identifier_confirmation as ids

        doc = ids.definition()
        doc["nodes"][1]["config"].update(
            textByLanguage={"te": "మీ ఐడి చెప్పండి."}, resumePromptByLanguage={"te": "ఈ ఐడి సరైనదేనా?"},
        )
        wf = ids.engine(monkeypatch, doc)
        await ids.turn(wf, "hello", reset=True)
        pending = await ids.turn(wf, "1132986A")
        assert pending["awaitingIdentifierConfirmation"]
        # The question is the confirmation: the step's texts for asking the ID are not its texts,
        # the short forms it is asked again in are.
        assert pending["nodeResumePrompt"] == pending["nodePrompt"]
        assert pending["nodePromptByLanguage"] == {
            "short": {"te": "ఈ ఐడి సరైనదేనా?"}, "text": {"": pending["nodePrompt"]},
        }
        paused = await wf.handle_turn_detailed(
            session_id="one", tenant_id="tenant", bot_id="bot", workflow_name="confirm",
            user_text="a remark", language="en-IN", pause_for_context=True,
        )
        assert {key: paused.get(key) for key in WAITING_STEP_KEYS} == {
            key: pending.get(key) for key in WAITING_STEP_KEYS
        }

    async def test_an_ordinary_step_too(self, monkeypatch):
        from langgraph.checkpoint.memory import MemorySaver

        import shared.orchestration.workflow_engine as wfe

        doc = garden(responseMode="exact")
        monkeypatch.setattr(wfe, "load_workflow_definition", lambda *args: doc)
        engine = wfe.WorkflowEngine()
        engine._checkpointer = MemorySaver()
        args = dict(tenant_id="t", bot_id="b", session_id="s", workflow_name="garden", language="hi-IN")
        first = await engine.handle_turn_detailed(**args, user_text="start")
        paused = await engine.handle_turn_detailed(**args, user_text="a remark", pause_for_context=True)
        assert first["nodePromptExact"] is True
        assert {key: paused.get(key) for key in WAITING_STEP_KEYS} == {
            key: first.get(key) for key in WAITING_STEP_KEYS
        }

    def test_the_forms_a_step_has_for_each_language(self):
        from shared.orchestration.workflow_engine import _prompt_by_language

        node = garden()["nodes"][1]
        assert _prompt_by_language(node, GARDEN["te"], "te-IN") == FORMS
        # Its general short form, and one for a language; a key the engine cannot reach is not listed.
        node["config"].update(
            resumePrompt="Which planter?", resumePromptByLanguage={"te": "ఏ కుండీ?", "hi-IN": "कौन सा?"},
        )
        forms = {"short": {"": "Which planter?", "te": "ఏ కుండీ?"}, "text": GARDEN}
        assert _prompt_by_language(node, "ఏ కుండీ?", "te-IN") == forms
        assert _prompt_by_language(node, "Which planter?", "hi-IN") == forms
        # Nothing when the question given is not the step's own for the language.
        assert _prompt_by_language(node, "Is that ID right?", "te-IN") == {}
        assert _prompt_by_language(node, GARDEN["te"], "te-IN") == {}
        # While a value is confirmed, that question stands for the step's texts.
        confirming = {"short": forms["short"], "text": {"": "Is that ID right?"}}
        assert _prompt_by_language(node, "ఏ కుండీ?", "te-IN", "Is that ID right?") == confirming
        assert _prompt_by_language(node, "Which planter?", "gu-IN", "Is that ID right?") == confirming
        del node["config"]["resumePrompt"]
        assert _prompt_by_language(node, "Is that ID right?", "gu-IN", "Is that ID right?") == {
            "short": {"te": "ఏ కుండీ?"}, "text": {"": "Is that ID right?"},
        }

    @pytest.mark.parametrize("language, short, expected", [
        # S general short form, e/g short forms for English and Telugu, E/G full texts.
        ("en-IN", {"": "S", "en": "e", "te": "g"}, "e"),
        ("en-IN", {"": "S", "te": "g"}, "S"),             # the bot's language: the short form, not E
        ("en-IN", {"te": "g"}, "E"),
        ("te-IN", {"": "S", "en": "e", "te": "g"}, "g"),
        ("te-IN", {"": "S", "en": "e"}, "G"),             # another language: its own text, not S put into it
        ("te-IN", {"": "G"}, "G"),                        # equal to the general form, still authored for it
    ])
    async def test_what_is_asked_again_depends_on_the_step_and_the_language_only(self, language, short, expected):
        for was in ("S", "e", "g", "E", "G"):             # whatever was asked before the language changed
            brain = make_brain(language="en-IN", languages=LANGUAGES)
            calls = TestAQuestionAskedAgain().adapted(brain)
            brain._conversation_language = language
            brain._pending_workflow_question = language_follow.asked(
                was, prompts={"short": short, "text": {"": "D", "en": "E", "te": "G"}},
            )
            assert await language_follow.in_call_language(brain, brain._pending_workflow_question) == expected
            assert calls == [], was

    async def test_a_confirmation_follows_the_call_back_to_the_bots_language(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = TestAQuestionAskedAgain().adapted(brain)
        brain._conversation_language = "te-IN"
        brain._pending_workflow_question = language_follow.asked(
            "c", prompts={"short": {"en": "C", "te": "c"}, "text": {"": "Is that ID right?"}},
        )
        assert await language_follow.in_call_language(brain, brain._pending_workflow_question) == "c"
        brain._conversation_language = "en-IN"               # no workflow visit in between
        assert await language_follow.in_call_language(brain, brain._pending_workflow_question) == "C"
        assert calls == []

    async def test_after_a_hearing_check_the_step_is_asked_in_the_language_of_the_call(self):
        from shared.orchestration.phrases import canned

        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls, said = TestAQuestionAskedAgain().adapted(brain), []
        brain._say = lambda text: _collect(said, text)
        brain._conversation_language = "te-IN"
        brain._pending_workflow_question = language_follow.asked(
            "c", prompts={"short": {"en": "C", "te": "c"}, "text": {"": "D"}},
        )
        brain._hearing_probe_pending = {"question": brain._pending_workflow_question, "nodes": ["n"]}
        brain._conversation_language = "en-IN"               # no workflow visit in between
        await brain._answer_hearing_probe("yes I can hear you", None)
        assert said == [f"{canned('ack', 'en-IN')} C"] and brain._reply_text == "C" and calls == []
        # A question that is not the step's is repeated as it was asked: a clarification, even
        # one worded as the step's short form, or the bot's last question.
        brain._hearing_probe_pending = {"question": "c", "nodes": []}
        await brain._answer_hearing_probe("yes I can hear you", None)
        assert said[-1] == f"{canned('ack', 'en-IN')} c"
        brain._hearing_probe_pending = {"question": QUESTION, "nodes": []}
        brain._conversation_language = "te-IN"
        await brain._answer_hearing_probe("yes I can hear you", None)
        assert said[-1] == f"{canned('ack', 'te-IN')} {QUESTION}" and calls == []

    async def test_a_text_authored_for_the_language_is_spoken_as_written(self):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = TestAQuestionAskedAgain().adapted(brain)
        romanized = "Meeku e kundi kavali?"                  # Telugu, written in Latin letters
        brain._conversation_language = "te-IN"
        brain._pending_workflow_question = language_follow.asked(
            GARDEN[""], prompts={"text": {"": GARDEN[""], "te": romanized}},
        )
        assert await language_follow.in_call_language(brain, GARDEN[""]) == romanized
        assert calls == []

    async def test_nothing_is_asked_again_once_the_call_is_ending(self):
        brain = make_brain(language="te-IN", languages=LANGUAGES)
        release = asyncio.Event()

        async def adapt(script):
            await release.wait()
            return "మీ ఆర్డర్ నంబర్ ఏమిటి?"

        brain._adapt_scripted_ask = adapt
        brain.create_task = lambda coroutine, name=None: asyncio.get_running_loop().create_task(coroutine)
        waiting = asyncio.create_task(language_follow.in_call_language(brain, QUESTION))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        brain._closing = True
        release.set()
        assert await waiting == ""


class TestTheGreetingQuestionAskedAgain:
    GREETING = "Hello {name}. Would you like the {size} inch planter?"

    def brain(self, language, **values):
        brain = make_brain(language="en-IN", languages=LANGUAGES)
        calls = TestAQuestionAskedAgain().adapted(brain, result="మీకు ఆ కుండీ కావాలా?")
        brain._config.greeting = self.GREETING
        brain._placeholder_values = lambda: {"name": "Dr. Fern", "size": "2.5", **values}
        brain._conversation_language = language
        return brain, calls

    async def test_after_a_request_for_a_language_it_is_asked_in_that_language(self):
        brain, calls = self.brain("te-IN")
        brain._language_follow.request_alone = True
        assert await language_follow.opening_again(brain) == "మీకు ఆ కుండీ కావాలా?"
        # The question is taken from the authored greeting first: a value does not end a sentence.
        assert calls == ["Would you like the 2.5 inch planter?"]

    async def test_after_words_that_were_not_understood_it_says_so_first(self):
        from shared.orchestration.phrases import canned

        brain, calls = self.brain("te-IN")
        assert await language_follow.opening_again(brain) == (
            canned("entry_retry_prefix", "te-IN") + "మీకు ఆ కుండీ కావాలా?"
        )

    @pytest.mark.parametrize("greeting", [GREETING, "Namaste. Tamne {size} inch nu kundu joie chhe?"])
    async def test_in_the_bots_own_language_it_is_what_it_always_was(self, greeting):
        from shared.orchestration.phrases import entry_question_retry

        brain, calls = self.brain("en-IN")
        brain._config.greeting = greeting
        assert await language_follow.opening_again(brain) == entry_question_retry(greeting, "en-IN")
        assert calls == []

    async def test_a_question_filled_in_from_a_dialer_value_is_asked_again(self):
        from shared.orchestration.phrases import canned

        brain, calls = self.brain("en-IN", contextLine="You asked about a planter, can we talk now?")
        brain._config.greeting = "Hello, this is Fern from the nursery. {contextLine}"
        assert await language_follow.opening_again(brain) == (
            canned("entry_retry_prefix", "en-IN") + "You asked about a planter, can we talk now?"
        )
        assert calls == []

    async def test_a_dialer_value_without_a_question_keeps_the_clarification(self):
        from shared.orchestration.phrases import canned

        brain, calls = self.brain("en-IN", contextLine="You were looking at planters")
        brain._config.greeting = "Hello, this is Fern from the nursery. {contextLine}"
        assert await language_follow.opening_again(brain) == canned("clarify", "en-IN")

    async def test_a_greeting_without_a_question(self):
        from shared.orchestration.phrases import entry_question_retry

        brain, calls = self.brain("te-IN")
        brain._config.greeting = "Hello and welcome."
        assert await language_follow.opening_again(brain) == entry_question_retry("Hello and welcome.", "te-IN")
