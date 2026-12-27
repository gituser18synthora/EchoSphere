"""The post-call summary of a long call, on a model that thinks before it answers.

Production, 2026-12-24: 79 of 5,896 calls ended the day with no AI summary
and 120 more needed a second or third attempt. Every failed attempt was the
same: the model returned an empty answer. The provider's limit counts the
model's thinking as well as its answer, and at the limit of 900 tokens a long
call's thinking used all of it. The longer the call, the worse: 0.5% of calls
under 30 seconds failed, 21% of calls of 60-90 seconds, 40% of 90-120 seconds.
A call that failed once mostly failed three times, because the same request
was sent again.

The figures below are the ones measured on a 24-turn call the same day: an
answer of up to 890 tokens after up to 1,090 tokens of thinking.
"""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import shared.bot_config
from shared.orchestration.goal_engine import compile_goal_policy
from shared.post_call import analyzer, processor
from shared.providers.factory import clear_provider_cache

THINKING_TOKENS = 1090
ANSWER_TOKENS = 890
OLD_LIMIT = 900

ANSWER = {
    "summary": "Caller asked about treatment for his father and wants a call back in the evening.",
    "call_outcome": "callback_requested",
    "follow_up_required": True,
}
EVIDENCE_FIELDS = [{
    "name": "callback_asked", "label": "Callback Asked", "type": "yes_no",
    "evidenceRequired": True,
}]
EVIDENCE_ANSWER = {
    "structured_fields": {"callback_asked": "Yes"},
    "structured_field_evidence": {"callback_asked": {"turn": 2, "quote": "shaam ko call karna"}},
}
TURNS = [
    {"role": "bot", "text": "Kya main abhi call connect kar doon?"},
    {"role": "user", "text": "Abhi nahi, shaam ko call karna."},
]


class ThinkingModel:
    """A chat model whose limit covers its thinking and its answer together.

    It thinks first (not at all at effort ``none``), then writes the answer in
    whatever room is left; with no room left the answer is empty and the
    finish reason is ``length`` - what the provider returned in production.
    """

    def __init__(self, answers, *, thinking=THINKING_TOKENS, answer_tokens=ANSWER_TOKENS):
        self.answers = answers            # {marker in the system prompt: answer}
        self.thinking = thinking
        self.answer_tokens = answer_tokens
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        limit = kwargs["max_completion_tokens"]
        thinking = 0 if kwargs.get("reasoning_effort") == "none" else min(self.thinking, limit)
        room = limit - thinking
        system = kwargs["messages"][0]["content"]
        answer = json.dumps(next(
            value for marker, value in self.answers.items() if marker in system
        ))
        if room >= self.answer_tokens:
            content, finish, written = answer, "stop", self.answer_tokens
        else:
            content, finish, written = answer[: len(answer) * room // self.answer_tokens], "length", room
        return SimpleNamespace(
            service_tier="default", model=kwargs["model"],
            choices=[SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=None), finish_reason=finish,
            )],
            usage=SimpleNamespace(
                prompt_tokens=1475, completion_tokens=thinking + written,
                prompt_tokens_details=SimpleNamespace(cached_tokens=0),
                completion_tokens_details=SimpleNamespace(reasoning_tokens=thinking),
            ),
        )


def _config(fields=None):
    return SimpleNamespace(
        goal_policy={"summaryFields": fields} if fields else {},
        bot_name="Support", system_prompt="", intents=[],
        llm={
            "provider": "openai", "model": "gpt-6-luna",
            "api_key_reference": "env:OPENAI_UNIT_TEST_KEY",
            "extra": {"prompt_cache_key": "bot_1"},
            # The platform's own decision engine is not the analysis engine.
            "orchestration": {"provider": "openai", "model": "gpt-6-luna", "source": "platform",
                              "extra": {"service_tier": "fast", "reasoning_effort": "lowest"}},
        },
    )


def _policy(fields=None):
    return compile_goal_policy({"summaryFields": fields} if fields else {}, bot_name="Support")


@pytest.fixture
def model(monkeypatch):
    """The real OpenAI adapter, as the analysis builds it, on the model above."""
    monkeypatch.setenv("OPENAI_UNIT_TEST_KEY", "sk-unit-test-not-real")
    clear_provider_cache()
    fake = ThinkingModel({
        "structured_field_evidence": EVIDENCE_ANSWER,   # the focused evidence request
        "": ANSWER,                                     # the narrative request
    })
    real_build = analyzer.build_analysis_llm

    def build(config, **options):
        llm = real_build(config, **options)
        llm._client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
        return llm

    monkeypatch.setattr(analyzer, "build_analysis_llm", build)
    monkeypatch.setattr(processor, "build_analysis_llm", build)
    yield fake
    clear_provider_cache()


async def _analyze(llm, policy=None):
    from shared.ist import utc_now

    return await analyzer.analyze_call(
        llm, policy=policy or _policy(), turns=TURNS, events=[],
        final_state={"language": "hi-IN", "duration_sec": 95}, reference=utc_now(),
    )


# ── the request itself ───────────────────────────────────────────────────────


async def test_a_long_call_is_summarised_by_a_model_that_thinks_first(model):
    analysis, usage = await _analyze(analyzer.build_analysis_llm(_config()))
    assert analysis is not None and analysis.summary == ANSWER["summary"]
    assert usage[:2] == (1475, THINKING_TOKENS + ANSWER_TOKENS)
    sent = model.calls[-1]
    assert sent["max_completion_tokens"] >= 2 * (THINKING_TOKENS + ANSWER_TOKENS)
    # The first attempt asks the way it always did: the model's own effort.
    assert "reasoning_effort" not in sent and "service_tier" not in sent


async def test_the_earlier_limit_left_this_call_without_a_summary(model, monkeypatch, caplog):
    monkeypatch.setattr(analyzer, "_MAX_TOKENS", OLD_LIMIT)
    with caplog.at_level(logging.WARNING, logger="shared.post_call.analyzer"):
        analysis, usage = await _analyze(analyzer.build_analysis_llm(_config()))
    assert analysis is None and usage[:2] == (1475, OLD_LIMIT)
    # The log says what happened, not only that the answer was empty.
    assert "post-call analysis ran out of room: 900 output tokens (900 of them thinking) at a limit of 900" in caplog.text
    assert "post-call analysis returned no JSON: ''" in caplog.text


async def test_an_answer_that_ended_by_itself_is_not_reported_as_cut_off(model, caplog):
    with caplog.at_level(logging.WARNING, logger="shared.post_call.analyzer"):
        analysis, _ = await _analyze(analyzer.build_analysis_llm(_config()))
    assert analysis is not None and "ran out of room" not in caplog.text


@pytest.mark.parametrize("reason, cut_off", [
    ("length", True), ("max_tokens", True), ("MAX_TOKENS", True), ("FinishReason.MAX_TOKENS", True),
    ("stop", False), ("end_turn", False), ("STOP", False), (None, False), ("", False),
])
def test_every_provider_wording_of_a_cut_off_answer_is_recognised(reason, cut_off):
    result = SimpleNamespace(finish_reason=reason, output_tokens=40, reasoning_tokens=30)
    note = analyzer._cut_off_note(result, 40)
    assert (note is not None) is cut_off
    if cut_off:
        assert note == "40 output tokens (30 of them thinking) at a limit of 40"


def test_a_result_without_a_finish_reason_is_not_cut_off():
    assert analyzer._cut_off_note(SimpleNamespace(text="{}"), 4000) is None


async def test_the_direct_form_answers_where_thinking_takes_all_the_room(model):
    model.thinking = 1_000_000                      # thinking that never ends
    analysis, _ = await _analyze(analyzer.build_analysis_llm(_config()))
    assert analysis is None
    analysis, usage = await _analyze(analyzer.build_analysis_llm(_config(), direct=True))
    assert analysis is not None and analysis.summary == ANSWER["summary"]
    assert usage[:2] == (1475, ANSWER_TOKENS)           # no thinking paid for
    sent = model.calls[-1]
    assert sent["reasoning_effort"] == "none" and sent["temperature"] == 0.0
    assert "service_tier" not in sent


async def test_the_direct_form_needs_more_than_the_earlier_limit_too(model):
    # Measured: the answer alone ran to 1,000 tokens on a long call.
    model.answer_tokens = 1000
    analysis, _ = await _analyze(analyzer.build_analysis_llm(_config(), direct=True))
    assert analysis is not None


def test_the_direct_form_is_harmless_for_a_model_that_does_not_think(monkeypatch):
    monkeypatch.setenv("OPENAI_UNIT_TEST_KEY", "sk-unit-test-not-real")
    clear_provider_cache()
    config = _config()
    config.llm["model"] = "gpt-4o-mini"
    llm = analyzer.build_analysis_llm(config, direct=True)
    assert "reasoning_effort" not in llm.request_options()
    clear_provider_cache()


def test_a_bot_chosen_engine_keeps_its_own_options(monkeypatch):
    import shared.providers.factory as factory

    seen = []
    monkeypatch.setattr(factory, "get_llm_provider", lambda conf: seen.append(conf) or conf)
    config = _config()
    config.llm["orchestration"] = {
        "provider": "openai", "model": "gpt-6-luna", "source": "bot",
        "extra": {"service_tier": "fast", "reasoning_effort": "medium", "prompt_cache_key": "bot_1"},
    }
    analyzer.build_analysis_llm(config)
    assert seen[-1].extra == {"reasoning_effort": "medium", "prompt_cache_key": "bot_1"}
    analyzer.build_analysis_llm(config, direct=True)
    assert seen[-1].extra == {"reasoning_effort": "lowest", "prompt_cache_key": "bot_1"}


async def test_the_evidence_request_has_the_same_room(model, monkeypatch, caplog):
    policy = _policy(EVIDENCE_FIELDS)
    assert analyzer.evidence_field_specs(policy), "the policy must use the evidence request"
    from shared.ist import utc_now

    llm = analyzer.build_analysis_llm(_config(EVIDENCE_FIELDS))
    proposed, evidence, usage = await analyzer.extract_evidence_fields(
        llm, policy=policy, turns=TURNS, reference=utc_now(),
    )
    assert proposed == {"callback_asked": "Yes"} and evidence == {"callback_asked": "shaam ko call karna"}
    assert usage[:2] == (1475, THINKING_TOKENS + ANSWER_TOKENS)

    monkeypatch.setattr(analyzer, "_EVIDENCE_MAX_TOKENS", 800)      # the earlier limit
    with caplog.at_level(logging.WARNING, logger="shared.post_call.analyzer"):
        proposed, evidence, usage = await analyzer.extract_evidence_fields(
            llm, policy=policy, turns=TURNS, reference=utc_now(),
        )
    assert proposed is None and evidence is None
    assert "post-call evidence extraction ran out of room: 800 output tokens (800 of them thinking) at a limit of 800" in caplog.text


# ── the worker: a repeated attempt is asked differently ──────────────────────


class _Row(SimpleNamespace):
    pass


def _worker(monkeypatch, *, attempts, fields=None):
    """One claimed summary job, with the database replaced by one row."""
    config = _config(fields)
    row = _Row(conversation_id="cv_test", attempts=attempts, max_attempts=3,
               status="processing", error=None)
    monkeypatch.setattr(shared.bot_config, "resolve_bot_config", AsyncMock(return_value=config))
    monkeypatch.setattr(processor, "_load_row_sync", lambda _: {
        "conversation_id": "cv_test", "bot_id": "bot_1", "session_id": "s_test",
        "tenant_id": "tn_1", "language": "hi-IN", "attempts": row.attempts,
        "final_state": {"started_at": "2026-12-24T11:21:59+05:30"},
    })
    monkeypatch.setattr(processor, "_load_transcript_doc", AsyncMock(return_value={"turns": TURNS}))
    db = SimpleNamespace(
        get=lambda model, _: row if model is processor.ConversationMemory else None,
        commit=lambda: None, rollback=lambda: None, close=lambda: None,
    )
    monkeypatch.setattr(processor, "get_sessionmaker", lambda: lambda: db)
    return row


async def test_the_first_attempt_is_asked_the_usual_way(model, monkeypatch):
    row = _worker(monkeypatch, attempts=1)
    assert await processor.process_memory_row("mem_1") is True
    assert row.status == "completed" and row.summary == ANSWER["summary"]
    assert len(model.calls) == 1 and "reasoning_effort" not in model.calls[0]


async def test_a_repeated_attempt_asks_for_the_answer_directly(model, monkeypatch):
    row = _worker(monkeypatch, attempts=2)
    assert await processor.process_memory_row("mem_1") is True
    assert row.status == "completed" and row.summary == ANSWER["summary"]
    assert [call["reasoning_effort"] for call in model.calls] == ["none"]


async def test_a_call_whose_thinking_takes_all_the_room_is_summarised_on_the_second_attempt(
    model, monkeypatch, caplog,
):
    model.thinking = 1_000_000
    row = _worker(monkeypatch, attempts=1)
    with caplog.at_level(logging.WARNING, logger="shared.post_call.processor"):
        assert await processor.process_memory_row("mem_1") is False
    assert row.status == "queued" and row.error == "RuntimeError: analysis_unavailable"
    assert '"attempt": 1' in caplog.text and '"verdict": "requeued"' in caplog.text

    row.attempts, row.status = 2, "processing"      # what the next claim does
    assert await processor.process_memory_row("mem_1") is True
    assert row.status == "completed" and row.error is None
    assert row.summary == ANSWER["summary"]
    assert [call.get("reasoning_effort") for call in model.calls] == [None, "none"]


async def test_both_requests_of_a_repeated_attempt_are_direct(model, monkeypatch):
    model.thinking = 1_000_000
    row = _worker(monkeypatch, attempts=3, fields=EVIDENCE_FIELDS)
    assert await processor.process_memory_row("mem_1") is True
    assert row.status == "completed"
    assert [call["reasoning_effort"] for call in model.calls] == ["none", "none"]


async def test_a_job_loaded_without_an_attempt_count_is_a_first_attempt(model, monkeypatch):
    _worker(monkeypatch, attempts=1)
    monkeypatch.setattr(processor, "_load_row_sync", lambda _: {
        "conversation_id": "cv_test", "bot_id": "bot_1", "session_id": "s_test",
        "language": "hi-IN", "final_state": {},
    })
    assert await processor.process_memory_row("mem_1") is True
    assert "reasoning_effort" not in model.calls[0]
