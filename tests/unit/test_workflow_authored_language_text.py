"""A step's own text for the caller's language is spoken as written.

A workflow step can author its text per language (``textByLanguage``). When
the engine speaks the entry of the language the call is in, that entry is the
author's wording for this caller, with the loan words and brand names the
author chose ("Airtel Broadband connection", "registered address"). The
delivery used to count the letters of the reply instead: a Tamil, Telugu,
Kannada, Malayalam or Gujarati line with enough Latin letters was taken for
another language and rewritten by a model call on every call (about 1.2 s),
which replaced the author's words and, once, changed what was asked.

Pinned here:
- the engine reports which parts of a reply its steps author for the
  caller's language, and nothing for a language a step has no entry for;
- those parts are spoken as written: no model call, no language check;
- a step with nothing for the language, or a reply that also holds text in
  another language, is put into the language as before;
- the step asked again is the same text, again without a model call.
"""

import asyncio

import pytest
from langgraph.checkpoint.memory import MemorySaver

import shared.orchestration.workflow_engine as we
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind
from tests.unit import test_parallel_extraction as streamed
from tests.unit.test_workflow_ask_adaptation import (
    _LLMStub, _WorkflowStub, awaiting_ask_result, make_brain,
)
from voice_runtime import language_follow
from voice_runtime.transcript_gate import script_supports_language

HI = "Device को आपके registered address, [locality], से लेना है। क्या ये address सही है?"
TA = "உங்க registered address, [locality], அங்கதான் device-ஐ கழட்டணும். அந்த address சரிதானா?"
TA_QUESTION = "அந்த address சரிதானா?"
TE = "మీ registered address, [locality], అక్కడే device ని తీసేయాలి. ఆ address సరైనదేనా?"
EN = "The device has to be collected from your registered address, [locality]. Is that address correct?"
LOCALITY = "Anna Nagar"
REWRITE_TA = "உங்கள் பதிவு செய்யப்பட்ட முகவரி [locality]தானா? அங்கிருந்து சாதனத்தை எடுக்க வேண்டுமா?"

DEFINITION = {"id": "wf_authored", "version": 1, "nodes": [
    {"id": "start", "kind": "start"},
    {"id": "confirm", "kind": "ask", "config": {
        "variable": "address_ok", "question": HI,
        "textByLanguage": {"hi": HI, "ta": TA, "en": EN},
    }},
    {"id": "end", "kind": "end", "config": {"text": "धन्यवाद।"}},
], "edges": [{"from": "start", "to": "confirm"}, {"from": "confirm", "to": "end"}]}


def test_the_lines_under_test_are_ones_the_letter_count_rejects():
    # The premise: correct Tamil and Telugu, written the way people say it.
    assert not script_supports_language(TA, "ta-IN")
    assert not script_supports_language(TE, "te-IN")


class TestTheEngineReportsWhatItsStepsAuthorForTheLanguage:
    def test_the_entry_of_the_language_and_its_question_asked_again(self):
        assert we._authored_for_language(DEFINITION, TA, "ta-IN") == {"ta": [TA, TA_QUESTION]}
        again = canned("wf_retry_prefix", "ta-IN") + TA_QUESTION
        assert we._authored_for_language(DEFINITION, again, "ta-IN") == {"ta": [TA_QUESTION]}

    @pytest.mark.parametrize("reply, language", [
        (HI, "te-IN"),          # the step has nothing for Telugu: its general text
        (TA, "te-IN"),          # another language's entry is not this language's
        ("", "ta-IN"),
        (TA, ""),
    ])
    def test_nothing_for_a_language_without_an_entry(self, reply, language):
        assert we._authored_for_language(DEFINITION, reply, language) == {}

    def test_short_and_unmatched_entries_count_and_other_text_does_not(self):
        definition = {"nodes": [{"id": "n", "kind": "ask", "config": {
            "question": HI,
            "resumePromptByLanguage": {"ta": TA_QUESTION},
            "unmatchedReplyByLanguage": {"ta": "address சரியா இல்லையா, சொல்லுங்க."},
        }}]}
        reply = "address சரியா இல்லையா, சொல்லுங்க. " + HI
        assert we._authored_for_language(definition, reply, "ta-IN") == {
            "ta": ["address சரியா இல்லையா, சொல்லுங்க."]}
        assert we._authored_for_language(definition, TA_QUESTION, "ta") == {"ta": [TA_QUESTION]}

    async def _engine(self, monkeypatch):
        monkeypatch.setattr(we, "load_workflow_definition", lambda *args: DEFINITION)
        engine, saver = we.WorkflowEngine(), MemorySaver()

        async def memory():
            return saver

        monkeypatch.setattr(engine, "_get_checkpointer", memory)
        return engine

    async def test_a_turn_of_the_real_engine(self, monkeypatch):
        engine = await self._engine(monkeypatch)
        args = dict(tenant_id="t", bot_id="b", workflow_name=DEFINITION["id"])
        tamil = await engine.handle_turn_detailed(
            **args, session_id="authored-ta", user_text="start", language="ta-IN")
        assert tamil["reply"] == TA                       # wording and placeholder as authored
        assert tamil["replyAuthoredByLanguage"] == {"ta": [TA, TA_QUESTION]}
        assert tamil["nodePromptByLanguage"]["text"]["ta"] == TA
        telugu = await engine.handle_turn_detailed(
            **args, session_id="authored-te", user_text="start", language="te-IN")
        assert telugu["reply"] == HI                      # nothing for Telugu: the general text
        assert telugu["replyAuthoredByLanguage"] == {}


def _tamil_call(result, llm):
    brain = make_brain(_WorkflowStub(result), llm)
    brain._config.language = "hi-IN"
    brain._config.languages = ["hi-IN", "en-IN", "ta-IN", "te-IN"]
    brain._conversation_language = "ta-IN"
    brain._recorder.language = "ta-IN"
    brain._call_context = {"locality": LOCALITY}
    return brain


def _authored_result(reply=TA, parts=(TA, TA_QUESTION), **extra):
    result = awaiting_ask_result(reply=reply, node_prompt=TA)
    result["replyAuthoredByLanguage"] = {"ta": list(parts)} if parts else {}
    result["nodePromptByLanguage"] = {"short": {}, "text": {"hi": HI, "ta": TA, "en": EN, "": HI}}
    return {**result, **extra}


async def _deliver(brain):
    await brain._handle_workflow(
        RouteDecision(kind=RouteKind.WORKFLOW, action=brain._active_workflow), "சரி", 0)


def _kinds(brain):
    return brain._recorder.event_kinds()


def _spoken(text):
    # The value of the call is filled in where the step names it.
    return text.replace("[locality]", LOCALITY)


class TestTheBrainSpeaksItAsWritten:
    async def test_no_model_call_and_the_authors_words(self):
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(), llm)

        await _deliver(brain)

        assert llm.generate_calls == [] and llm.stream_systems == []
        assert brain._history[-1]["content"] == _spoken(TA)
        assert "workflow_reply_language_adapted" not in _kinds(brain)
        assert "workflow_ask_adaptation_fallback" not in _kinds(brain)

    async def test_before_the_report_the_same_line_was_rewritten(self):
        # The engine of a release that reports nothing: the reply is read by
        # its letters, as it always was.
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(parts=()), llm)

        await _deliver(brain)

        assert len(llm.generate_calls) == 1
        assert brain._history[-1]["content"] == _spoken(REWRITE_TA)

    async def test_a_step_with_nothing_for_the_language_is_still_put_into_it(self):
        llm = _LLMStub(generate_reply=REWRITE_TA)
        result = awaiting_ask_result(reply=HI, node_prompt=HI)
        result["replyAuthoredByLanguage"] = {}
        brain = _tamil_call(result, llm)

        await _deliver(brain)

        assert len(llm.generate_calls) == 1
        assert llm.generate_calls[0]["messages"] == [{"role": "user", "content": HI}]
        assert "Tamil" in llm.generate_calls[0]["system"]
        assert brain._history[-1]["content"] == _spoken(REWRITE_TA)
        assert "workflow_reply_language_adapted" in _kinds(brain)

    async def test_text_of_another_language_beside_it_is_still_put_into_it(self):
        # One step of the reply has no Tamil entry: the reply as a whole is
        # not yet in the language of the call.
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(reply=f"आपका request दर्ज हो गया है। {TA}"), llm)

        await _deliver(brain)

        assert len(llm.generate_calls) == 1

    async def test_an_engine_phrase_of_the_language_beside_it_changes_nothing(self):
        again = canned("wf_retry_prefix", "ta-IN") + TA_QUESTION
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(reply=again, parts=(TA_QUESTION,)), llm)

        await _deliver(brain)

        assert llm.generate_calls == []
        assert brain._history[-1]["content"] == again

    async def test_an_entry_of_another_language_is_not_this_calls(self):
        llm = _LLMStub(generate_reply=REWRITE_TA)
        result = _authored_result(reply=HI, parts=())
        result["replyAuthoredByLanguage"] = {"hi": [HI]}
        brain = _tamil_call(result, llm)

        await _deliver(brain)

        assert len(llm.generate_calls) == 1

    async def test_a_step_spoken_exactly_is_untouched(self):
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(reply=HI, parts=(), responseMode="exact"), llm)

        await _deliver(brain)

        assert llm.generate_calls == [] and llm.stream_systems == []
        assert brain._history[-1]["content"] == _spoken(HI)

    async def test_asked_again_it_is_the_same_text_without_a_model_call(self):
        llm = _LLMStub(generate_reply=REWRITE_TA)
        brain = _tamil_call(_authored_result(), llm)
        await _deliver(brain)

        again = await language_follow.in_call_language(brain, brain._pending_workflow_question)

        assert again == TA
        assert language_follow.ready_in_call_language(brain, brain._pending_workflow_question) == TA
        assert language_follow.authored_for_call(brain, TA)
        assert llm.generate_calls == []


class TestTheGroundedQuestionSpokenAfterAFailedRewrite:
    async def test_the_steps_own_tamil_question_is_not_rewritten(self):
        first = "உங்க ticket-ல 400 ரூபாய் பிடித்தம் இருக்கு. "
        llm = streamed._DecisionLLM(chunks=[first, "நான் இப்போ பார்க்கிறேன்."])
        result = streamed._result(
            f"{first}{TA}", responseMode="llm_grounded",
            responseDirectives=["Read the ticket facts."], responseMustInclude=[],
        )
        result["nodePrompt"] = TA
        result["nodePromptByLanguage"] = {"short": {}, "text": {"ta": TA, "": HI}}
        brain = streamed._brain(llm, streamed._Workflows(result))
        brain._config.languages = ["hi-IN", "en-IN", "ta-IN"]
        brain._conversation_language = "ta-IN"
        brain._call_context = {"locality": LOCALITY}

        await streamed.speak(brain, "हाँ बोलो")

        assert streamed._events(brain, "workflow_grounded_fallback")[-1]["reason"] == (
            "validation_after_release")
        assert brain._history[-1]["content"].endswith(_spoken(TA))
        assert llm.generate_calls == 1                          # the decision only
