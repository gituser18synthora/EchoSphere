"""Past LLM costs re-priced by the tier they ran on: events, calls and daily
totals together, once, and only where the tier was recorded."""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import delete, select

from backend.scripts import reprice_tiered_usage as tool
from shared.db.mysql import get_engine, get_sessionmaker
from shared.ids import new_id
from shared.models import ConversationSession, Tenant, UsageEvent, UsageRecord, VoiceBot
from shared.reporting_day import reporting_day

pytestmark = pytest.mark.integration

WHEN = datetime.utcnow().replace(microsecond=0) - timedelta(days=3)
BEFORE = datetime.utcnow() - timedelta(hours=2)


def _event(tenant, session, kind, cost_in, cost_out, *, requests=1, metadata=None, capability="llm"):
    def part(component, cost, rate):
        return {"priceId": f"ppr_{component}", "unit": "per_1m_tokens", "unitPrice": rate, "sellingPrice": None,
                "currency": "USD", "fxRate": None, "quantity": "1", "cost": cost, "charge": "0"}
    snapshot = {"input_tokens": part("input_tokens", cost_in, "0.10"),
                "output_tokens": part("output_tokens", cost_out, "0.50")}
    return UsageEvent(
        id=new_id("ue"), tenant_id=tenant, session_id=session, capability=capability, provider_code="openai",
        model_code="gpt-6-luna", request_id=f"{session}:{kind}", occurred_at=WHEN, requests=requests,
        usage_source="provider", pricing_status="priced", pricing_snapshot=snapshot, usage_metadata=metadata,
        cost_usd=(D(cost_in) + D(cost_out)).quantize(D("0.000001")), charge_usd=0)


@pytest.fixture()
def world():
    suffix = uuid.uuid4().hex[:10]
    session = get_sessionmaker()()
    tenant = Tenant(id=new_id("tn"), name=f"Reprice {suffix}", code=f"rp_{suffix}",
                    domain=f"rp-{suffix}.example.test", status="active")
    session.add(tenant)
    session.flush()
    bot = VoiceBot(id=new_id("bot"), tenant_id=tenant.id, name=f"Reprice {suffix}")
    session.add(bot)
    session.flush()
    fast, plain, mixed, odd = (f"vs_{name}_{suffix}" for name in ("fast", "plain", "mixed", "odd"))
    events = [
        _event(tenant.id, fast, "llm-decision", "0.00020045", "0.0000505", requests=3),   # 0.000251
        _event(tenant.id, fast, "llm", "0.001", "0.0002", requests=2),
        _event(tenant.id, fast, "llm:postcall", "0.0003", "0.0002"),
        _event(tenant.id, plain, "llm-decision", "0.0002", "0.0001"),
        _event(tenant.id, mixed, "llm-decision", "0.0002", "0.0001", requests=2),
        _event(tenant.id, odd, "llm-decision", "0.0002", "0.0001"),
    ]
    for event in events:
        event.bot_id = bot.id
    session.add_all(events)
    sums = {sid: sum((e.cost_usd for e in events if e.session_id == sid), D(0)) for sid in (fast, plain, mixed, odd)}
    sums[odd] += D("0.5")   # a total nobody can explain
    for sid, cost in sums.items():
        session.add(ConversationSession(id=new_id("cv"), tenant_id=tenant.id, bot_id=bot.id, session_id=sid, cost_usd=cost,
                                        started_at=WHEN))
    total = sum((e.cost_usd for e in events), D(0))
    for bot_id in (None, bot.id):
        session.add(UsageRecord(id=new_id("ur"), tenant_id=tenant.id, bot_id=bot_id, date=reporting_day(WHEN),
                                calls=4, cost_llm=total + D("0.00012"), cost_tts=D("7.5")))  # rounding / no events
    session.commit()
    traces = {
        fast: {"llm-decision": {"fast": 2}, "llm": {"priority": 2}},
        plain: {"llm-decision": {"default": 1}, "llm": {}},
        mixed: {"llm-decision": {"fast": 1, "default": 1}, "llm": {}},
        odd: {"llm-decision": {"fast": 1}, "llm": {}},
    }
    try:
        yield session, tenant.id, fast, plain, mixed, odd, traces
    finally:
        session.rollback()
        for model in (UsageEvent, ConversationSession, UsageRecord, VoiceBot):
            session.execute(delete(model).where(model.tenant_id == tenant.id))
        session.execute(delete(Tenant).where(Tenant.id == tenant.id))
        session.commit()
        session.close()


def _state(session, tenant):
    session.expire_all()
    session.rollback()
    return (
        {e.request_id.split(":", 1)[1] + "@" + e.session_id.split("_")[1]: e for e in session.scalars(
            select(UsageEvent).where(UsageEvent.tenant_id == tenant))},
        {c.session_id: c.cost_usd for c in session.scalars(
            select(ConversationSession).where(ConversationSession.tenant_id == tenant))},
        session.scalars(select(UsageRecord).where(UsageRecord.tenant_id == tenant)).all(),
    )


def test_a_dry_run_writes_nothing_and_an_apply_corrects_once(world, tmp_path):
    session, tenant, fast, plain, mixed, odd, traces = world

    def run(apply, name=None):
        return tool.run(get_engine(), before=BEFORE, apply=apply, tenant_id=tenant, traces=traces,
                        backup=str(tmp_path / name) if name else None)

    before = {k: e.cost_usd for k, e in _state(session, tenant)[0].items()}
    dry = run(False)
    assert {k: e.cost_usd for k, e in _state(session, tenant)[0].items()} == before
    assert (dry["events"], dry["added_usd"]) == (3, D("0.001751"))      # 0.000251 + 0.0012 + 0.0003

    done = run(True, "old.jsonl")
    assert (done["report"], done["added_usd"]) == (dry["report"], dry["added_usd"])
    events, calls, days = _state(session, tenant)
    changed = {k for k in events if events[k].cost_usd != before[k]}
    assert changed == {"llm-decision@fast", "llm@fast", "llm-decision@odd"}
    assert all(events[k].cost_usd == 2 * before[k] for k in changed)
    corrected = events["llm-decision@fast"]
    assert corrected.usage_metadata["serviceTier"] == "fast"
    assert corrected.usage_metadata["repriced"]["previousCostUsd"] == "0.000251"
    part = corrected.pricing_snapshot["input_tokens"]
    assert (D(part["unitPrice"]), D(part["basePrice"]), D(part["cost"])) == (D("0.2"), D("0.1"), D("0.0004009"))
    assert corrected.charge_usd == 0
    by_call = {sid: sum(e.cost_usd for e in events.values() if e.session_id == sid) for sid in calls}
    assert all(calls[sid] == by_call[sid] for sid in (fast, plain, mixed))
    assert calls[odd] == D("0.5003")                                  # reported, not changed
    assert len(days) == 2                                             # the tenant's day and the bot's
    assert {day.cost_llm for day in days} == {sum(e.cost_usd for e in events.values())}   # rounding gone too
    assert {day.cost_tts for day in days} == {D("7.5")}               # no events explain it: left alone
    assert len((tmp_path / "old.jsonl").read_text().splitlines()) == 3

    again = run(True, "again.jsonl")
    assert (again["events"], again["added_usd"]) == (0, 0)
    assert again["report"]["events corrected"] == again["report"]["daily totals corrected"] == 0
    assert _state(session, tenant)[1] == calls


def test_calls_that_may_still_settle_are_refused(world):
    with pytest.raises(SystemExit):
        tool.run(get_engine(), before=datetime.utcnow(), apply=False, tenant_id=world[1], traces={})


def test_replies_need_every_request_accounted_for():
    assert tool.single_tier("llm", 3, {"llm": {"fast": 2}}) is None
    assert tool.single_tier("llm", 2, {"llm": {"fast": 1, "priority": 1}}) == "fast"
    assert tool.single_tier("llm-decision", 1, {"llm-decision": {"": 1}}) is None
    assert tool.single_tier("llm-decision", 1, None) is None
