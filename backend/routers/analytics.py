"""Analytics & dashboards — computed from usage_records + conversation_sessions."""

import logging
from collections import Counter
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pymongo.errors import PyMongoError
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.core.deps import (
    can_view_costs,
    get_current_user,
    require_super_admin,
    resolve_tenant_id,
)
from backend.core.date_filters import resolve_day_window
from backend.core.recurring_revenue import monthly_recurring_revenue
from backend.core.responses import ok
from shared import transfer_outcomes
from shared.db.mongo import Mongo
from shared.db.mysql import get_db
from shared.models import (
    ApiConnection,
    ChannelConfig,
    ConversationSession,
    Intent,
    KnowledgeSource,
    Plan,
    Subscription,
    Tenant,
    UsageRecord,
    UsageEvent,
    User,
    VoiceBot,
)
from shared.reporting_day import (
    REPORTING_ZONE,
    reporting_day,
    reporting_day_bounds,
    reporting_today,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Analytics"])


def _label(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def _window(days: int) -> tuple[date, date]:
    end = reporting_today()
    start = end - timedelta(days=days - 1)
    return start, end


def _daily_usage(db: Session, tenant_id: str | None, start: date, end: date,
                 bot_id: str | None = None) -> dict[date, dict]:
    stmt = (
        select(
            UsageRecord.date,
            func.coalesce(func.sum(UsageRecord.calls), 0),
            func.coalesce(func.sum(UsageRecord.contained_calls), 0),
            func.coalesce(func.sum(UsageRecord.escalations), 0),
            func.coalesce(func.sum(UsageRecord.minutes), 0),
            func.avg(UsageRecord.csat_avg),
            func.coalesce(func.sum(UsageRecord.cost_llm), 0),
            func.coalesce(func.sum(UsageRecord.cost_tts), 0),
            func.coalesce(func.sum(UsageRecord.cost_stt), 0),
            func.coalesce(func.sum(UsageRecord.cost_telephony), 0),
            func.coalesce(func.sum(UsageRecord.cost_embedding), 0),
        )
        .join(Tenant, Tenant.id == UsageRecord.tenant_id)
        .where(UsageRecord.date >= start, UsageRecord.date <= end)
        .where(Tenant.is_deleted.is_(False))
        .group_by(UsageRecord.date)
    )
    if tenant_id is not None:
        stmt = stmt.where(UsageRecord.tenant_id == tenant_id)
    if bot_id is not None:
        stmt = stmt.where(UsageRecord.bot_id == bot_id)
    else:
        stmt = stmt.where(UsageRecord.bot_id.is_(None))
    out = {}
    for row in db.execute(stmt).all():
        out[row[0]] = {
            "calls": int(row[1]), "contained": int(row[2]), "escalations": int(row[3]),
            "minutes": float(row[4]), "csat": float(row[5]) if row[5] is not None else None,
            "llm": float(row[6]), "tts": float(row[7]), "stt": float(row[8]),
            "telephony": float(row[9]), "embedding": float(row[10]),
        }
    return out


def _ai_cost_sum(daily: dict[date, dict]) -> float:
    """AI provider spend (LLM + TTS + STT + embeddings), excluding telephony."""
    return (
        _sum(daily, "llm") + _sum(daily, "tts") + _sum(daily, "stt")
        + _sum(daily, "embedding")
    )


def _sum(daily: dict[date, dict], key: str) -> float:
    return sum(d[key] for d in daily.values())


def _delta(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _kpi(label: str, value: str, delta: float | None, spark: list, intent: str) -> dict:
    out = {"label": label, "value": value, "spark": spark, "intent": intent}
    if delta is not None:
        out["delta"] = delta
    return out


def _transfer_kpis(transfers: dict[date, dict[str, int]] | None, dates: list[date]) -> list[dict]:
    """Two numbers that are not each other: transfers asked for, and
    transfers in which an agent answered. The second is only known for calls
    whose telephony side reported an outcome; with none in the window it is
    a dash, never a zero."""
    if transfers is None:
        return [
            _kpi("Transfer requests", "—", None, [], "neutral"),
            _kpi("Agent connected", "—", None, [], "neutral"),
        ]

    def series(key: str) -> list[int]:
        return [transfers.get(d, {}).get(key, 0) for d in dates]

    def before(key: str) -> int:
        return sum(day.get(key, 0) for day in transfers.values()) - sum(series(key))

    requested, connected, known = series("requested"), series("connected"), series("known")
    kpis = [_kpi("Transfer requests", f"{sum(requested):,}", _delta(sum(requested), before("requested")),
                 requested[-14:], "neutral")]
    if sum(known):
        kpis.append(_kpi("Agent connected", f"{sum(connected):,}",
                         _delta(sum(connected), before("connected")) if before("known") else None,
                         connected[-14:], "up-good"))
    else:
        kpis.append(_kpi("Agent connected", "—", None, [], "neutral"))
    return kpis


def _avg_call_sec(minutes: float, calls: int) -> int | None:
    """Average call length in whole seconds, or None when nothing was answered."""
    if calls <= 0:
        return None
    return int(round(minutes * 60 / calls))


def _mmss(seconds: int | float | None) -> str:
    """Zero-padded mm:ss (h:mm:ss past an hour); an em dash when there is no call."""
    if seconds is None:
        return "—"
    total = max(0, int(round(seconds)))
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes:02d}:{secs:02d}"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


async def _transfers_by_day(
    days: int = Query(30, ge=7, le=90),
    date_from: date | None = Query(None, alias="dateFrom"),
    date_to: date | None = Query(None, alias="dateTo"),
    tenant_id: str | None = Query(None, alias="tenantId"),
    bot_id: str | None = Query(None, alias="botId"),
    user: User = Depends(get_current_user),
) -> dict[date, dict[str, int]] | None:
    """Calls sent on to a person, per day, for the window and the one before it:
    ``requested`` (a transfer went out), ``known`` (the telephony side said how
    it ended) and ``connected`` (an agent answered).

    An escalation is any handover the bot decided on, including browser and
    WhatsApp chats that have no call to move. A transferred call is one whose
    transfer request went out to the telephony side: FreeSWITCH calls end as
    ``transferred`` (a transfer the switch did not take up is withdrawn and does
    not), Vaani calls carry the handoff event. Whether the agent then answered
    is the transcript's ``transfer.outcome`` (voice_runtime.freeswitch); calls
    without one are requests with an outcome that is not known. None when the
    transcripts cannot be read.
    """
    tid = resolve_tenant_id(user, tenant_id)
    start, end = resolve_day_window(days, date_from, date_to)
    since, before = reporting_day_bounds(start - (end - start) - timedelta(days=1), end)
    calls = {"tenant_id": tid, "started_at": {"$gte": since, "$lt": before}}
    if bot_id:
        calls["bot_id"] = bot_id
    # Each half names the whole period, so each one reads its own index
    # (shared.db.mongo.create_indexes) and not every call of the tenant.
    match = {"$or": [
        {**calls, "end_reason": "transferred"},
        {**calls, "channel": "vaani", "events.kind": "handoff"},
    ]}
    day = {"$dateToString": {
        "date": "$started_at", "format": "%Y-%m-%d", "timezone": REPORTING_ZONE.key,
    }}
    try:
        rows = await Mongo.transcripts().aggregate(
            [{"$match": match},
             {"$group": {"_id": {"day": day, "outcome": {"$ifNull": ["$transfer.outcome", ""]}},
                         "calls": {"$sum": 1}}}],
            maxTimeMS=5000,
        ).to_list(None)
    except (PyMongoError, RuntimeError):
        logger.exception("transferred-call count unavailable for tenant %s", tid)
        return None
    by_day: dict[date, dict[str, int]] = {}
    for row in rows:
        key = row["_id"]
        # A row grouped by day alone is the shape before outcomes were kept.
        when, outcome = (key.get("day"), key.get("outcome") or "") if isinstance(key, dict) else (key, "")
        bucket = by_day.setdefault(date.fromisoformat(when), {"requested": 0, "known": 0, "connected": 0})
        bucket["requested"] += row["calls"]
        if outcome == transfer_outcomes.CONNECTED:
            bucket["connected"] += row["calls"]
            bucket["known"] += row["calls"]
        elif outcome in transfer_outcomes.NOT_CONNECTED:
            bucket["known"] += row["calls"]
    return by_day


# Browser voice sessions are stored as channel="web" while telephony calls use
# channel="voice". Both produce STT/TTS usage events and therefore belong in
# the character rates, in the characters as in the minutes.
_VOICE_CHANNELS = ("voice", "web")


def _voice_characters(
    tenant_id: str, started_from: datetime, started_before: datetime, bot_id: str | None,
):
    """(STT, TTS) characters of the voice calls that started in the period.

    The characters join back to the sessions with the SAME filters as the talk
    time (channel, deletion, session start) so both sides of the rate cover
    exactly the same calls. ``usage_events.session_id`` holds the voice-runtime
    id (``conversation_sessions.session_id``, vs_…), not the control-plane id.

    Left alone MySQL looks the events up call by call, which took 3 to 14 s for
    a month of PRODUCTION calls (2026-12-28). The hint makes it read each side
    once and match them in memory; the event time, written with the call's start
    (give or take a second), keeps other days out. Two things keep that join:

    - the calls are read by period or as a whole, never through another index:
      reading them by tenant once PER EVENT is far slower than the old plan;
    - two plain sums, no GROUP BY: MySQL drops the join when an index offers
      the group order.
    """
    def characters(capability: str):
        return func.coalesce(
            func.sum(case((UsageEvent.capability == capability, UsageEvent.characters), else_=0)), 0)

    other_indexes = sorted(
        index.name for index in ConversationSession.__table__.indexes
        if index.name != "ix_conversations_tenant_started"
    )
    stmt = select(characters("stt"), characters("tts")).join(
        ConversationSession,
        ConversationSession.session_id == UsageEvent.session_id,
    ).where(
        UsageEvent.tenant_id == tenant_id,
        UsageEvent.capability.in_(("stt", "tts")),
        UsageEvent.occurred_at >= started_from - timedelta(hours=1),
        UsageEvent.occurred_at < started_before + timedelta(hours=1),
        ConversationSession.tenant_id == tenant_id,
        ConversationSession.channel.in_(_VOICE_CHANNELS),
        ConversationSession.is_deleted.is_(False),
        ConversationSession.started_at >= started_from,
        ConversationSession.started_at < started_before,
    ).prefix_with(
        "/*+ JOIN_ORDER(usage_events, conversation_sessions) BNL(conversation_sessions)"
        f" NO_INDEX(conversation_sessions {', '.join(other_indexes)}) */",
        dialect="mysql",
    )
    return stmt.where(UsageEvent.bot_id == bot_id) if bot_id else stmt


@router.get("/analytics/tenant")
def tenant_analytics(
    days: int = Query(30, ge=7, le=90),
    date_from: date | None = Query(None, alias="dateFrom"),
    date_to: date | None = Query(None, alias="dateTo"),
    tenant_id: str | None = Query(None, alias="tenantId"),
    bot_id: str | None = Query(None, alias="botId"),
    transfers: dict[date, dict[str, int]] | None = Depends(_transfers_by_day),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tid = resolve_tenant_id(user, tenant_id)
    start, end = resolve_day_window(days, date_from, date_to)
    started_from, started_before = reporting_day_bounds(start, end)
    days = (end - start).days + 1
    prev_start, prev_end = start - timedelta(days=days), start - timedelta(days=1)
    daily = _daily_usage(db, tid, start, end, bot_id)
    prev = _daily_usage(db, tid, prev_start, prev_end, bot_id)

    dates = [start + timedelta(days=i) for i in range(days)]
    calls_series = [daily.get(d, {}).get("calls", 0) for d in dates]
    contained_series = [daily.get(d, {}).get("contained", 0) for d in dates]
    rate_series = [
        round(c / t * 100, 1) if t else 0
        for c, t in zip(contained_series, calls_series)
    ]

    total_calls = int(_sum(daily, "calls"))
    total_contained = int(_sum(daily, "contained"))
    total_escalations = int(_sum(daily, "escalations"))
    containment = round(total_contained / total_calls * 100, 1) if total_calls else 0.0
    # Average call length = talk minutes ÷ answered calls over the whole
    # window (ratio of sums), from the same daily rollups as "Total calls".
    avg_call_sec = _avg_call_sec(_sum(daily, "minutes"), total_calls)
    avg_call_series = [
        _avg_call_sec(daily.get(d, {}).get("minutes", 0), daily.get(d, {}).get("calls", 0)) or 0
        for d in dates
    ]
    ai_cost = _ai_cost_sum(daily)
    total_cost = ai_cost + _sum(daily, "telephony")
    cost_per_call = round(total_cost / total_calls, 3) if total_calls else 0.0

    prev_calls = int(_sum(prev, "calls"))
    prev_contained = int(_sum(prev, "contained"))
    prev_containment = (prev_contained / prev_calls * 100) if prev_calls else 0
    prev_ai_cost = _ai_cost_sum(prev)
    prev_escalations = int(_sum(prev, "escalations"))
    prev_avg_call_sec = _avg_call_sec(_sum(prev, "minutes"), prev_calls)

    # Sentiment / language / intents / talk time from conversation metadata in the window.
    conv_stmt = select(
        ConversationSession.started_at,
        ConversationSession.sentiment, ConversationSession.language,
        ConversationSession.intents, ConversationSession.csat,
        ConversationSession.channel, ConversationSession.duration_sec,
    ).where(
        ConversationSession.tenant_id == tid,
        ConversationSession.is_deleted.is_(False),
        ConversationSession.started_at >= started_from,
        ConversationSession.started_at < started_before,
    )
    if bot_id:
        conv_stmt = conv_stmt.where(ConversationSession.bot_id == bot_id)
    voice_seconds = 0
    sentiments: Counter = Counter()
    languages: Counter = Counter()
    intent_counts: Counter = Counter()
    csat_sum_by_day: dict[date, int] = {}
    csat_count_by_day: dict[date, int] = {}
    csat_sum = 0
    csat_count = 0
    for started_at, sentiment, language, intents, csat, channel, seconds in db.execute(conv_stmt).all():
        if channel in _VOICE_CHANNELS:
            voice_seconds += seconds or 0
        sentiments[sentiment] += 1
        if language:
            languages[language] += 1
        for name in intents or []:
            intent_counts[name] += 1
        if csat is not None:
            csat_sum += csat
            csat_count += 1
            csat_day = reporting_day(started_at)
            csat_sum_by_day[csat_day] = csat_sum_by_day.get(csat_day, 0) + csat
            csat_count_by_day[csat_day] = csat_count_by_day.get(csat_day, 0) + 1
    # Character rates use ratio-of-sums (not an average of per-call ratios).
    # Numeric usage counters are sufficient; transcript text is never read.
    relevant_minutes = voice_seconds / 60
    stt_chars, tts_chars = db.execute(
        _voice_characters(tid, started_from, started_before, bot_id)
    ).one()
    stt_chars_per_min = round(int(stt_chars) / relevant_minutes, 1) if relevant_minutes else 0.0
    tts_chars_per_min = round(int(tts_chars) / relevant_minutes, 1) if relevant_minutes else 0.0

    total_conv = sum(sentiments.values())
    avg_csat = round(csat_sum / csat_count, 1) if csat_count else 0.0
    daily_csat = {
        day: total / csat_count_by_day[day] for day, total in csat_sum_by_day.items()
    }

    def pct(n: int) -> int:
        return round(n / total_conv * 100) if total_conv else 0

    lang_names = {
        "en-US": "English (US)", "es-US": "Spanish (US)", "es-MX": "Spanish (MX)",
        "en-GB": "English (UK)", "hi-IN": "Hindi", "vi-VN": "Vietnamese", "fr-FR": "French",
    }

    knowledge = db.scalars(
        select(KnowledgeSource)
        .where(
            KnowledgeSource.is_deleted.is_(False),
            (KnowledgeSource.tenant_id == tid) | (KnowledgeSource.scope == "global"),
        )
        .order_by(KnowledgeSource.usage_30d.desc())
        .limit(5)
    ).all()

    recommendations = _tenant_recommendations(db, tid)

    # Financial KPIs and the cost series are only served to roles holding
    # costs.view — the API response is the boundary, not hidden UI cards.
    include_costs = can_view_costs(user)
    kpis = [
        _kpi("Total calls", f"{total_calls:,}", _delta(total_calls, prev_calls),
             calls_series[-14:], "up-good"),
        _kpi("Containment rate", f"{containment}%",
             _delta(containment, prev_containment), rate_series[-14:], "up-good"),
        _kpi("Escalations", f"{total_escalations:,}",
             _delta(total_escalations, prev_escalations),
             [daily.get(d, {}).get("escalations", 0) for d in dates][-14:], "down-good"),
        *_transfer_kpis(transfers, dates),
        _kpi("Avg call duration", _mmss(avg_call_sec),
             _delta(avg_call_sec or 0, prev_avg_call_sec or 0),
             avg_call_series[-14:], "neutral"),
        _kpi("Avg CSAT", f"{avg_csat} / 5" if avg_csat else "—", None,
             [round(daily_csat.get(d, 0) * 10) for d in dates][-14:], "up-good"),
        _kpi("Avg STT Input Characters / Min", f"{stt_chars_per_min:,.1f}", None,
             [], "neutral"),
        _kpi("Avg TTS Output Characters / Min", f"{tts_chars_per_min:,.1f}", None,
             [], "neutral"),
    ]
    if include_costs:
        kpis += [
            _kpi("AI cost", f"${ai_cost:,.0f}", _delta(ai_cost, prev_ai_cost),
                 [round(daily.get(d, {}).get("llm", 0)) for d in dates][-14:], "down-good"),
            _kpi("Avg cost / call", f"${cost_per_call:.3f}", None,
                 calls_series[-14:], "down-good"),
        ]

    return ok({
        "kpis": kpis,
        "callsSeries": [
            {"t": _label(d), "calls": calls_series[i], "contained": contained_series[i]}
            for i, d in enumerate(dates)
        ],
        "containmentSeries": [
            {"t": _label(d), "rate": rate_series[i]} for i, d in enumerate(dates)
        ],
        "sentimentSplit": [
            {"label": "Positive", "value": pct(sentiments.get("positive", 0))},
            {"label": "Neutral", "value": pct(sentiments.get("neutral", 0))},
            {"label": "Negative", "value": pct(sentiments.get("negative", 0))},
        ],
        "languageMix": [
            {"label": lang_names.get(code, code), "value": pct(n)}
            for code, n in languages.most_common(5)
        ],
        "topIntents": [
            {"label": name, "value": n, "trend": 0}
            for name, n in intent_counts.most_common(6)
        ],
        "knowledgeUsage": [
            {"label": k.name, "value": k.usage_30d} for k in knowledge
        ],
        "costSeries": [
            {
                "t": _label(d),
                "llm": round(daily.get(d, {}).get("llm", 0), 2),
                "tts": round(daily.get(d, {}).get("tts", 0), 2),
                "stt": round(daily.get(d, {}).get("stt", 0), 2),
                "telephony": round(daily.get(d, {}).get("telephony", 0), 2),
            }
            for d in dates
        ] if include_costs else [],
        "recommendations": recommendations,
        "characterUsage": {
            "sttInputCharactersPerMin": stt_chars_per_min,
            "ttsOutputCharactersPerMin": tts_chars_per_min,
            "sttInputCharacters": int(stt_chars),
            "ttsOutputCharacters": int(tts_chars),
            "relevantCallMinutes": round(relevant_minutes, 2),
        },
    })


def _tenant_recommendations(db: Session, tenant_id: str) -> list[dict]:
    """Data-driven recommendations — replaces the old hardcoded list."""
    recs: list[dict] = []
    stale = db.scalars(
        select(KnowledgeSource).where(
            KnowledgeSource.tenant_id == tenant_id,
            KnowledgeSource.status == "stale",
            KnowledgeSource.is_deleted.is_(False),
        ).limit(2)
    ).all()
    for k in stale:
        recs.append({
            "id": f"rc-stale-{k.id}",
            "title": f"Re-sync stale knowledge: {k.name}",
            "detail": "This source is stale; answers based on it may be outdated. Re-syncing restores retrieval quality.",
            "impact": "high",
            "link": f"/t/bots/{k.bot_id}/knowledge" if k.bot_id else "/t/knowledge",
        })
    weak_intents = db.scalars(
        select(Intent).where(
            Intent.tenant_id == tenant_id,
            Intent.status == "needs_samples",
            Intent.is_deleted.is_(False),
        ).limit(2)
    ).all()
    for i in weak_intents:
        recs.append({
            "id": f"rc-intent-{i.id}",
            "title": f"Add samples to {i.name} intent",
            "detail": f"Average confidence {i.avg_confidence_30d:.2f} is below its {i.confidence_threshold:.2f} threshold.",
            "impact": "high",
            "link": f"/t/bots/{i.bot_id}/intents",
        })
    failing_apis = db.scalars(
        select(ApiConnection).where(
            ApiConnection.tenant_id == tenant_id,
            ApiConnection.status == "failing",
            ApiConnection.is_deleted.is_(False),
        ).limit(2)
    ).all()
    for a in failing_apis:
        recs.append({
            "id": f"rc-api-{a.id}",
            "title": f"Fix failing API: {a.name}",
            "detail": "This endpoint is failing, forcing escalations on flows that depend on it.",
            "impact": "high",
            "link": f"/t/bots/{a.bot_id}/apis" if a.bot_id else "/t/integrations",
        })
    unconfigured = db.execute(
        select(ChannelConfig.bot_id, VoiceBot.name)
        .join(VoiceBot, VoiceBot.id == ChannelConfig.bot_id)
        .where(
            ChannelConfig.tenant_id == tenant_id,
            ChannelConfig.type == "web",
            ChannelConfig.status == "not_configured",
            ChannelConfig.is_deleted.is_(False),
        ).limit(1)
    ).first()
    if unconfigured:
        recs.append({
            "id": f"rc-web-{unconfigured[0]}",
            "title": f"Enable web channel for {unconfigured[1]}",
            "detail": "A web widget deflects calls at lower cost for users already on your portal.",
            "impact": "medium",
            "link": f"/t/bots/{unconfigured[0]}/channels",
        })
    return recs[:4]


@router.get("/analytics/platform")
def platform_analytics(
    days: int = Query(30, ge=7, le=90),
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    start, end = _window(days)
    daily = _daily_usage(db, None, start, end)
    dates = [start + timedelta(days=i) for i in range(days)]
    labels = [_label(d) for d in dates]
    call_vol = [daily.get(d, {}).get("calls", 0) for d in dates]
    ai_cost = [
        round(
            daily.get(d, {}).get("llm", 0)
            + daily.get(d, {}).get("tts", 0)
            + daily.get(d, {}).get("stt", 0)
            + daily.get(d, {}).get("embedding", 0),
            2,
        )
        for d in dates
    ]

    total_mrr, _ = monthly_recurring_revenue(db)
    daily_revenue = round(total_mrr / 30, 2)

    plan_counts = dict(
        db.execute(
            select(Plan.code, func.count())
            .join(Subscription, Subscription.plan_id == Plan.id)
            .join(Tenant, Tenant.id == Subscription.tenant_id)
            .where(
                Subscription.is_deleted.is_(False),
                Subscription.status == "active",
                Tenant.is_deleted.is_(False),
                Plan.is_deleted.is_(False),
            )
            .group_by(Plan.code)
        ).all()
    )
    mrr_by_plan = db.execute(
        select(
            Plan.name,
            func.coalesce(func.sum(Subscription.mrr), 0),
        )
        .join(Subscription, Subscription.plan_id == Plan.id)
        .join(Tenant, Tenant.id == Subscription.tenant_id)
        .where(
            Subscription.is_deleted.is_(False),
            Subscription.status == "active",
            Tenant.is_deleted.is_(False),
            Plan.is_deleted.is_(False),
        )
        .group_by(Plan.id, Plan.name, Plan.sort_order)
        .order_by(Plan.sort_order.asc(), Plan.name.asc())
    ).all()

    top_tenants = db.execute(
        select(
            Tenant.name,
            func.coalesce(func.sum(UsageRecord.calls), 0).label("calls"),
            func.coalesce(func.sum(UsageRecord.minutes), 0).label("minutes"),
        )
        .join(UsageRecord, UsageRecord.tenant_id == Tenant.id)
        .where(
            UsageRecord.date >= start,
            UsageRecord.date <= end,
            UsageRecord.bot_id.is_(None),
            Tenant.is_deleted.is_(False),
        )
        .group_by(Tenant.id, Tenant.name)
        .order_by(func.sum(UsageRecord.calls).desc())
        .limit(6)
    ).all()

    cost_llm = _sum(daily, "llm")
    cost_tts = _sum(daily, "tts")
    cost_stt = _sum(daily, "stt")

    return ok({
        "labels": labels,
        "callVol": call_vol,
        "revenue": [daily_revenue] * days,
        "aiCost": ai_cost,
        "callsSeries": [{"t": labels[i], "calls": call_vol[i]} for i in range(days)],
        "revVsCost": [
            {"t": labels[i], "revenue": daily_revenue, "aiCost": ai_cost[i]}
            for i in range(days)
        ],
        "planMix": [
            {"label": "Enterprise", "value": plan_counts.get("enterprise", 0)},
            {"label": "Growth", "value": plan_counts.get("growth", 0)},
            {"label": "Starter", "value": plan_counts.get("starter", 0)},
        ],
        "mrrByPlan": [
            {"label": name, "value": float(mrr)}
            for name, mrr in mrr_by_plan
        ],
        "topTenantsByCalls": [
            {
                "label": name,
                "value": int(calls),
                "avgDurationSec": _avg_call_sec(float(minutes), int(calls)),
                "avgDuration": _mmss(_avg_call_sec(float(minutes), int(calls))),
            }
            for name, calls, minutes in top_tenants if calls
        ],
        "aiCostByProvider": [
            {"label": "LLM", "value": round(cost_llm)},
            {"label": "STT", "value": round(cost_stt)},
            {"label": "TTS", "value": round(cost_tts)},
            {"label": "Telephony", "value": round(_sum(daily, "telephony"))},
        ],
    })


@router.get("/dashboard/admin")
def admin_dashboard(
    user: User = Depends(require_super_admin), db: Session = Depends(get_db)
):
    """Platform KPI cards — real counts, not hardcoded values."""
    start, end = _window(30)
    prev_start = start - timedelta(days=30)
    daily = _daily_usage(db, None, start, end)
    prev = _daily_usage(db, None, prev_start, start - timedelta(days=1))
    dates = [start + timedelta(days=i) for i in range(30)]

    active_tenants = db.scalar(
        select(func.count()).select_from(Tenant).where(
            Tenant.is_deleted.is_(False), Tenant.status.in_(["active", "trial"])
        )
    ) or 0
    live_bots = db.scalar(
        select(func.count()).select_from(VoiceBot).where(
            VoiceBot.is_deleted.is_(False), VoiceBot.status == "published"
        )
    ) or 0
    total_mrr, _ = monthly_recurring_revenue(db)
    calls_30d = int(_sum(daily, "calls"))
    prev_calls = int(_sum(prev, "calls"))
    ai_cost = _ai_cost_sum(daily)
    prev_ai = _ai_cost_sum(prev)
    calls_spark = [daily.get(d, {}).get("calls", 0) for d in dates][-14:]

    return ok({
        "kpis": [
            _kpi("Active tenants", str(active_tenants), None, [], "up-good"),
            _kpi("Live VoiceBots", str(live_bots), None, [], "up-good"),
            _kpi("Calls (30d)", f"{calls_30d:,}", _delta(calls_30d, prev_calls),
                 calls_spark, "up-good"),
            _kpi("MRR", f"${total_mrr:,.0f}", None, [], "up-good"),
            _kpi("AI cost (30d)", f"${ai_cost:,.0f}", _delta(ai_cost, prev_ai),
                 [round(daily.get(d, {}).get("llm", 0)) for d in dates][-14:], "down-good"),
        ],
        "activeTenants": active_tenants,
        "liveBots": live_bots,
    })
