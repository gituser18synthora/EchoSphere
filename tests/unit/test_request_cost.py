"""What a model request costs beyond its standard rates: the service tier it
ran on, prompt tokens written to the cache, the call-start warm-up, requests
the provider never answered, and post-call attempts that failed.

The token figures are the ones OpenAI reported for gpt-6-luna on 2026-12-27
(a warm-up and a decision of bot_d207e4421a55's prompt, on LOCAL)."""

import asyncio
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from shared.billing import metering, pricing
from shared.billing.conversation_cost import _lines_from_snapshot
from shared.billing.request_rates import tier_ratio
from shared.orchestration.goal_engine import BotGoalPolicy, GoalEngine
from shared.post_call import processor
from shared.post_call.analyzer import TokenUsage
from shared.providers.base import LLMStreamUsage
from shared.providers.llm.openai_llm import _response_meta
from tests.unit.test_agentic_orchestration import _AgenticLLMStub, make_agentic_brain
from tests.unit.test_costing_capture import make_config
from voice_runtime import llm_usage
from voice_runtime.brain import ConversationBrain
from voice_runtime.recording import SessionRecorder

LUNA = {"input_tokens": "0.10", "cached_input_tokens": "0.01", "output_tokens": "0.50"}


def _rows(rates, selling=None):
    return {component: SimpleNamespace(id=f"ppr_{component}", unit="per_1m_tokens", unit_price=D(rate),
                                       selling_price=selling, currency_code="USD")
            for component, rate in rates.items()}


@pytest.fixture
def rates(monkeypatch):
    held = {"rows": _rows(LUNA)}
    monkeypatch.setattr(pricing, "_active_prices", lambda *a, **k: held["rows"])
    return held


class _Db:
    def __init__(self):
        self.added = []

    def add(self, row):
        self.added.append(row)

    def execute(self, *a, **k):
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    def flush(self):
        pass


def record(monkeypatch, *, model="gpt-6-luna", capability="llm", **kwargs):
    monkeypatch.setattr(metering, "_rollup_cost", lambda *a, **k: None)
    return metering.record_usage_event(
        _Db(), tenant_id="tn-x", capability=capability, provider_code="openai", model_code=model,
        commit=False, **kwargs)


# ── rates ──────────────────────────────────────────────────────────────────

def test_a_cold_fast_request_pays_the_write_rate_and_the_tier(monkeypatch, rates):
    event = record(monkeypatch, input_tokens=4495, cache_write_tokens=4492, output_tokens=16, service_tier="fast")
    # 3 x 0.20 + 4492 x 0.25 + 16 x 1.00 per 1M
    assert event.cost_usd == D("0.001140")
    assert event.pricing_snapshot["cache_write_tokens"]["unitPrice"] == "0.2500000000"
    assert event.pricing_snapshot["cache_write_tokens"]["basePrice"] == "0.10"
    assert event.usage_metadata == {"serviceTier": "fast", "cacheWriteTokens": 4492}


def test_a_warm_fast_request_costs_twice_the_standard_one(monkeypatch, rates):
    tokens = dict(input_tokens=1_000_000, cached_tokens=900_000, output_tokens=20_000)
    standard = record(monkeypatch, **tokens, service_tier="default")
    assert record(monkeypatch, **tokens, service_tier="fast").cost_usd == 2 * standard.cost_usd == D("0.058")
    assert standard.usage_metadata is None and "basePrice" not in standard.pricing_snapshot["input_tokens"]


@pytest.mark.parametrize("tier", [None, "", "default", "auto", "unreported"])
def test_standard_tiers_keep_the_configured_rates(tier):
    """OpenAI bills a fast request it downgraded ("default") at standard rates."""
    assert tier_ratio("openai", "gpt-6-luna", tier) == (1, 1)


@pytest.mark.parametrize("model, standard, fast", [
    ("gpt-6-luna", "0.10", "0.20"), ("gpt-5.1", "1.25", "2.50"), ("gpt-4.1", "2.00", "3.50"),
    ("gpt-4.1-mini", "0.40", "0.70"), ("gpt-4o", "2.50", "4.25"), ("gpt-4o-mini", "0.15", "0.25"),
])
def test_the_fast_rate_is_the_published_one(monkeypatch, rates, model, standard, fast):
    rates["rows"] = _rows({"input_tokens": standard})
    for tier in ("fast", "priority"):      # the same tier: older models answer "priority"
        event = record(monkeypatch, model=model, input_tokens=1_000_000, service_tier=tier)
        assert event.cost_usd == D(fast)


def test_a_tier_without_a_published_rate_is_said_not_guessed(monkeypatch, rates):
    event = record(monkeypatch, model="gpt-5-mini", input_tokens=1_000_000, service_tier="fast")
    assert event.cost_usd == D("0.10")
    assert event.usage_metadata == {"serviceTier": "fast", "tierPriced": False}


def test_a_model_without_a_write_charge_bills_written_tokens_as_input(monkeypatch, rates):
    event = record(monkeypatch, model="gpt-4o-mini", input_tokens=2000, cache_write_tokens=1500)
    assert set(event.pricing_snapshot) == {"input_tokens"}
    assert event.pricing_snapshot["input_tokens"]["quantity"] == "2000"


def test_a_configured_write_price_wins_over_the_ratio(monkeypatch, rates):
    rates["rows"] = _rows({**LUNA, "cache_write_tokens": "0.40"})
    assert record(monkeypatch, input_tokens=1_000_000, cache_write_tokens=1_000_000).cost_usd == D("0.40")


def test_the_tenants_selling_price_does_not_follow_the_tier(monkeypatch, rates):
    rates["rows"] = _rows(LUNA, selling=D("1"))
    event = record(monkeypatch, input_tokens=1_000_000, service_tier="fast")
    assert (event.cost_usd, event.charge_usd) == (D("0.20"), D("1"))


def test_a_calls_cost_lines_name_the_tier_and_add_up(monkeypatch, rates):
    event = record(monkeypatch, input_tokens=4495, cache_write_tokens=4492, output_tokens=16, service_tier="fast")
    lines = _lines_from_snapshot(event)
    assert sum(line.cost_usd for line in lines) == event.cost_usd
    assert {line.note for line in lines} == {"fast tier"}
    assert "Cache write tokens" in {line.as_dict()["componentLabel"] for line in lines}


# ── the provider's report ──────────────────────────────────────────────────

def test_openai_cache_writes_are_read_where_reported():
    def meta(**details):
        return _response_meta(SimpleNamespace(service_tier="fast", model="gpt-6-luna", usage=SimpleNamespace(
            prompt_tokens_details=SimpleNamespace(**details))), "gpt-6-luna")
    assert meta(cached_tokens=0, cache_write_tokens=4492)["cache_write_tokens"] == 4492
    assert "cache_write_tokens" not in meta(cached_tokens=64)


# ── one call ───────────────────────────────────────────────────────────────

def _events(recorder):
    captured = []
    recorder._record_usage_events(object(), lambda db, **kw: captured.append(kw), 60)
    return {e["request_id"].split(":", 1)[1]: e for e in captured if e["capability"] == "llm"}


def _recorder():
    return SessionRecorder("vs_test", make_config(llm={
        "provider": "openai", "model": "gpt-4o-mini",
        "orchestration": {"provider": "openai", "model": "gpt-6-luna", "source": "platform"}}))


def test_each_tier_becomes_its_own_event_and_no_token_is_lost_or_doubled():
    recorder = _recorder()
    fast = {"service_tier": "fast", "cached_tokens": 4492}
    llm_usage.note_decision(recorder, (4495, 16), {"service_tier": "fast", "cache_write_tokens": 4492})
    llm_usage.note_decision(recorder, (4512, 75), fast)
    llm_usage.note_decision(recorder, (4600, 70), {"service_tier": "default", "cached_tokens": 4000})   # downgraded
    llm_usage.note_unreported_decision(recorder)
    events = _events(recorder)
    assert set(events) == {"llm-decision", "llm-decision:fast"}
    standard, fast = events["llm-decision"], events["llm-decision:fast"]
    assert (standard["service_tier"], standard["requests"], standard["input_tokens"]) == (None, 1, 4600)
    assert (fast["service_tier"], fast["requests"], fast["input_tokens"], fast["output_tokens"]) == ("fast", 2, 9007, 91)
    assert (fast["cached_tokens"], fast["cache_write_tokens"]) == (4492, 4492)
    assert standard["usage_metadata"] == {"unreportedRequests": 1} and "usage_metadata" not in fast
    assert {e["model_code"] for e in events.values()} == {"gpt-6-luna"}


def test_a_streamed_reply_on_the_fast_tier_is_counted_once_and_under_its_tier():
    recorder = _recorder()
    llm = SimpleNamespace(
        last_stream_usage=LLMStreamUsage(1200, 50, cached_tokens=1000, cache_write_tokens=150),
        last_response_meta={"service_tier": "fast"})
    brain = SimpleNamespace(_recorder=recorder, _llm=llm)
    brain._note_llm_call = lambda **kw: ConversationBrain._note_llm_call(brain, **kw)
    ConversationBrain._record_llm_usage(brain, "Ji")
    events = _events(recorder)
    assert set(events) == {"llm:fast"} and recorder.llm_service_tiers == {"fast": 1}
    assert [events["llm:fast"][k] for k in ("requests", "input_tokens", "output_tokens", "cached_tokens",
                                            "cache_write_tokens")] == [1, 1200, 50, 1000, 150]


def test_a_call_that_ran_only_on_the_fast_tier_has_no_empty_standard_event():
    recorder = _recorder()
    llm_usage.note_decision(recorder, (4512, 75), {"service_tier": "fast"})
    assert set(_events(recorder)) == {"llm-decision:fast"}


def test_readers_known_only_as_a_sum_are_shared_out_by_tier():
    recorder = _recorder()
    recorder.usage.update(llm_requests=4, llm_input_tokens=4001, llm_output_tokens=40)
    llm_usage.note_mixed_tiers(recorder, llm_usage.REPLY, {"fast": 3, "default": 1},
                               {"input_tokens": 4001, "output_tokens": 40})
    events = _events(recorder)
    assert (events["llm:fast"]["requests"], events["llm:fast"]["input_tokens"]) == (3, 3000)
    assert (events["llm"]["requests"], events["llm"]["input_tokens"]) == (1, 1001)


INTENTS = [{"name": "pay_now", "description": "wants to pay", "samples": ["payment karna hai"]}]


async def test_the_warm_up_is_counted_with_the_call():
    brain = make_agentic_brain(llm=_AgenticLLMStub([]), intents=INTENTS)

    async def _say(text, **kwargs):
        pass

    brain._say = _say
    await brain._open_session()
    for _ in range(5):
        await asyncio.sleep(0)
    usage = brain._recorder.usage
    assert usage["decision_llm_requests"] == 1
    assert usage["decision_llm_input_tokens"] == brain._goal_engine.warmup_usage[0][0] > 0


async def test_requests_that_never_answered_are_counted_without_a_cost():
    class _Slow:
        async def generate(self, messages, **kwargs):
            await asyncio.sleep(5)

    engine, lost = GoalEngine(llm=_Slow(), policy=BotGoalPolicy()), []
    engine.on_unreported_request = lambda: lost.append(1)
    engine._timeout = 0.01
    assert await engine.decide("haan", []) is None and engine.last_usage is None      # time budget
    assert await engine.choose_option("q?", "haan", "a = yes", timeout=0.01) == (False, None)
    engine._timeout = 5
    for request in (engine.decide("haan", []), engine.warm_up()):                      # prefetch, call over
        task = asyncio.create_task(request)
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert len(lost) == 4


# ── after the call ─────────────────────────────────────────────────────────

def test_token_usage_adds_up():
    assert TokenUsage(1, 2, 3, 4).plus((10, 20)) == (11, 22, 3, 4)
    assert TokenUsage.of(SimpleNamespace(input_tokens=5, output_tokens=None, cached_tokens=2)) == (5, 0, 2, 0)


def test_a_failed_summary_attempt_is_billed_once_per_attempt(monkeypatch):
    row = SimpleNamespace(tenant_id="tn-x", bot_id="b", session_id="vs_1", conversation_id="cv_1")
    conversation, seen = SimpleNamespace(cost_usd=D("0.01")), []

    class _Session:
        def get(self, model, key):
            return conversation if key == "cv_1" else row

        def commit(self):
            pass

        rollback = close = commit

    monkeypatch.setattr(processor, "get_sessionmaker", lambda: _Session)
    monkeypatch.setattr(metering, "record_usage_event",
                        lambda db, **kw: seen.append(kw) or SimpleNamespace(cost_usd=D("0.002")))
    engine = {"provider": "openai", "model": "gpt-6-luna"}
    processor._bill_failed_attempt_sync("cm_1", TokenUsage(1475, 900, 0, 1400), engine, attempt=1, requests=1)
    processor._bill_failed_attempt_sync("cm_1", None, engine, attempt=2, requests=1)    # no answer, no tokens
    assert [e["request_id"] for e in seen] == ["vs_1:llm:postcall:failed1"]
    assert (seen[0]["input_tokens"], seen[0]["output_tokens"], seen[0]["cache_write_tokens"]) == (1475, 900, 1400)
    assert conversation.cost_usd == D("0.012")
