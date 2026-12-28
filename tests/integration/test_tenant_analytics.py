"""Tenant analytics calculations backed by isolated control-plane rows."""

from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend.core.security import create_access_token
from backend.main import app
from shared.reporting_day import reporting_today
from shared.db.mysql import get_sessionmaker
from shared.ids import new_id
from shared.models import ConversationSession, Role, Tenant, UsageRecord, User, VoiceBot


pytestmark = pytest.mark.integration

API = "/api/v1"


@pytest.fixture()
def analytics_tenant():
    suffix = uuid.uuid4().hex[:10]
    session = get_sessionmaker()()
    try:
        role = session.execute(select(Role).where(Role.code == "tenant_admin")).scalar_one()
        tenant = Tenant(
            id=new_id("tn"), name=f"Analytics Test {suffix}", code=f"analytics_{suffix}",
            domain=f"analytics-{suffix}.example.test", status="active",
        )
        session.add(tenant)
        session.flush()
        user = User(
            id=new_id("usr"), email=f"analytics.{suffix}@example.test",
            name="Analytics Admin", password_hash="x", role_id=role.id,
            tenant_id=tenant.id, status="active",
        )
        bot = VoiceBot(
            id=new_id("bot"), tenant_id=tenant.id, name="CSAT Test Bot",
            status="published", owner_user_id=user.id,
        )
        unrated_bot = VoiceBot(
            id=new_id("bot"), tenant_id=tenant.id, name="Unrated Bot",
            status="published", owner_user_id=user.id,
        )
        session.add_all([user, bot, unrated_bot])
        session.flush()

        today = reporting_today()
        yesterday = today - timedelta(days=1)
        session.add_all([
            UsageRecord(
                id=new_id("ur"), tenant_id=tenant.id, date=yesterday,
                calls=10, minutes=5.0, csat_avg=1.0,
            ),
            UsageRecord(
                id=new_id("ur"), tenant_id=tenant.id, date=today,
                calls=10, minutes=15.0, csat_avg=5.0,
            ),
        ])

        def conversation(*, bot_id: str, day: date, csat: int | None) -> ConversationSession:
            return ConversationSession(
                id=new_id("cv"), tenant_id=tenant.id, bot_id=bot_id,
                started_at=datetime.combine(day, time(hour=12)), csat=csat,
                sentiment="neutral", intents=[], contained=True, status="completed",
            )

        # A simple average of the two daily averages would be 3.0. The correct
        # rating-weighted average is (5 + 1 + 1 + 1) / 4 = 2.0.
        session.add(conversation(bot_id=bot.id, day=yesterday, csat=5))
        session.add_all([
            conversation(bot_id=bot.id, day=today, csat=1),
            conversation(bot_id=bot.id, day=today, csat=1),
            conversation(bot_id=bot.id, day=today, csat=1),
            conversation(bot_id=bot.id, day=today, csat=None),
            conversation(bot_id=unrated_bot.id, day=today, csat=None),
        ])
        session.commit()

        yield {
            "tenant_id": tenant.id,
            "bot_id": bot.id,
            "unrated_bot_id": unrated_bot.id,
            "headers": {
                "Authorization": f"Bearer {create_access_token(user_id=user.id, role='tenant_admin', tenant_id=tenant.id)}"
            },
        }
    finally:
        tenant_id = tenant.id
        session.rollback()
        session.execute(delete(ConversationSession).where(ConversationSession.tenant_id == tenant_id))
        session.execute(delete(UsageRecord).where(UsageRecord.tenant_id == tenant_id))
        session.execute(delete(VoiceBot).where(VoiceBot.tenant_id == tenant_id))
        session.execute(delete(User).where(User.tenant_id == tenant_id))
        session.execute(delete(Tenant).where(Tenant.id == tenant_id))
        session.commit()
        session.close()


def _kpi(payload: dict, label: str) -> dict:
    return next(kpi for kpi in payload["data"]["kpis"] if kpi["label"] == label)


def test_avg_csat_uses_actual_ratings_and_rating_count(analytics_tenant):
    with TestClient(app) as client:
        response = client.get(
            f"{API}/analytics/tenant?days=30&botId={analytics_tenant['bot_id']}",
            headers=analytics_tenant["headers"],
        )

    assert response.status_code == 200, response.text
    csat = _kpi(response.json(), "Avg CSAT")
    assert csat["value"] == "2.0 / 5"
    assert csat["spark"][-2:] == [50, 10]


def test_avg_csat_ignores_unrated_conversations(analytics_tenant):
    with TestClient(app) as client:
        response = client.get(
            f"{API}/analytics/tenant?days=30&botId={analytics_tenant['unrated_bot_id']}",
            headers=analytics_tenant["headers"],
        )

    assert response.status_code == 200, response.text
    csat = _kpi(response.json(), "Avg CSAT")
    assert csat["value"] == "—"
    assert csat["spark"] == [0] * 14


def test_avg_call_duration_is_talk_minutes_over_calls_in_mm_ss(analytics_tenant):
    """20 talk minutes over 20 calls = 60 s, shown as mm:ss. The sparkline
    carries the per-day average in seconds (30 s yesterday, 90 s today), not
    an average of the two daily averages."""
    with TestClient(app) as client:
        response = client.get(
            f"{API}/analytics/tenant?days=30", headers=analytics_tenant["headers"],
        )

    assert response.status_code == 200, response.text
    duration = _kpi(response.json(), "Avg call duration")
    assert duration["value"] == "01:00"
    assert duration["spark"][-2:] == [30, 90]
    assert duration["intent"] == "neutral"
    assert "delta" not in duration  # no calls in the previous window


def test_avg_call_duration_is_a_dash_without_calls(analytics_tenant):
    """The bot filter selects per-bot rollups, and the fixture only has
    tenant-level rows: zero calls must not become 00:00."""
    with TestClient(app) as client:
        response = client.get(
            f"{API}/analytics/tenant?days=30&botId={analytics_tenant['bot_id']}",
            headers=analytics_tenant["headers"],
        )

    assert response.status_code == 200, response.text
    duration = _kpi(response.json(), "Avg call duration")
    assert duration["value"] == "—"
    assert duration["spark"] == [0] * 14


def test_character_rates_use_ratio_of_sums_over_call_minutes(analytics_tenant):
    """STT/TTS characters ÷ total call minutes (never an average of per-call
    ratios). Deleted sessions and events with no matching session must be
    excluded from BOTH sides of the ratio, and the KPIs must be present for
    every tenant user (usage, not cost visibility)."""
    from shared.models import UsageEvent

    session = get_sessionmaker()()
    tenant_id = analytics_tenant["tenant_id"]
    bot_id = analytics_tenant["bot_id"]
    suffix = uuid.uuid4().hex[:8]
    now = datetime.combine(reporting_today(), time(hour=12))
    try:
        def voice_session(*, vs: str, duration: int, channel: str = "voice",
                          deleted: bool = False) -> ConversationSession:
            return ConversationSession(
                id=new_id("cv"), session_id=vs, tenant_id=tenant_id,
                bot_id=bot_id, started_at=now, duration_sec=duration,
                channel=channel, sentiment="neutral", intents=[],
                contained=True, status="completed", is_deleted=deleted,
            )

        def event(*, vs: str, capability: str, characters: int) -> UsageEvent:
            return UsageEvent(
                id=new_id("ue"), tenant_id=tenant_id, bot_id=bot_id,
                session_id=vs, capability=capability, provider_code="sarvam",
                occurred_at=now, characters=characters,
            )

        session.add_all([
            voice_session(vs=f"vs_{suffix}_a", duration=60),
            voice_session(vs=f"vs_{suffix}_b", duration=120, channel="web"),
            voice_session(vs=f"vs_{suffix}_del", duration=600, deleted=True),
        ])
        session.add_all([
            event(vs=f"vs_{suffix}_a", capability="stt", characters=300),
            event(vs=f"vs_{suffix}_b", capability="stt", characters=150),
            event(vs=f"vs_{suffix}_a", capability="tts", characters=600),
            event(vs=f"vs_{suffix}_b", capability="tts", characters=300),
            # Excluded: the deleted session's events, and an event whose
            # session row does not exist (e.g. a preview outside any call).
            event(vs=f"vs_{suffix}_del", capability="stt", characters=9999),
            event(vs=f"vs_{suffix}_orphan", capability="tts", characters=5000),
        ])
        session.commit()

        with TestClient(app) as client:
            response = client.get(
                f"{API}/analytics/tenant?days=30&botId={bot_id}",
                headers=analytics_tenant["headers"],
            )

        assert response.status_code == 200, response.text
        payload = response.json()
        # 450 STT chars / 3 min; 900 TTS chars / 3 min.
        assert _kpi(payload, "Avg STT Input Characters / Min")["value"] == "150.0"
        assert _kpi(payload, "Avg TTS Output Characters / Min")["value"] == "300.0"
        assert payload["data"]["characterUsage"] == {
            "sttInputCharactersPerMin": 150.0,
            "ttsOutputCharactersPerMin": 300.0,
            "sttInputCharacters": 450,
            "ttsOutputCharacters": 900,
            "relevantCallMinutes": 3.0,
        }
    finally:
        session.rollback()
        session.execute(delete(UsageEvent).where(UsageEvent.tenant_id == tenant_id))
        session.commit()
        session.close()


def test_character_rates_at_the_edge_of_the_day_and_without_chats(analytics_tenant):
    """A call that starts in the first second of the day is counted with its
    characters although the event is stamped a second earlier; calls of the days
    around it and written chats are not."""
    from shared.models import UsageEvent
    from shared.reporting_day import reporting_day_bounds

    tenant_id, bot_id = analytics_tenant["tenant_id"], analytics_tenant["bot_id"]
    day = reporting_today() - timedelta(days=3)
    first, after = reporting_day_bounds(day, day)
    second = timedelta(seconds=1)
    session = get_sessionmaker()()
    try:
        for at, stamped, channel, characters in (
            (first, first - second, "voice", 100),
            (after - second, after - second, "web", 20),
            (first - second, first - second, "voice", 7000),
            (after, after - second, "voice", 9000),
            (first, first, "whatsapp", 50_000),
        ):
            vs = f"vs_{uuid.uuid4().hex}"
            session.add(ConversationSession(
                id=new_id("cv"), session_id=vs, tenant_id=tenant_id, bot_id=bot_id, started_at=at,
                duration_sec=60, channel=channel, sentiment="neutral", intents=[], contained=True,
                status="completed",
            ))
            session.add_all([
                UsageEvent(
                    id=new_id("ue"), tenant_id=tenant_id, bot_id=bot_id, session_id=vs, capability=capability,
                    provider_code="sarvam", occurred_at=stamped, characters=characters * times,
                ) for capability, times in (("stt", 1), ("tts", 2), ("llm", 1))
            ])
        session.commit()
        for query in ("", f"&botId={bot_id}"):
            response = _get(f"/analytics/tenant?dateFrom={day}&dateTo={day}{query}", analytics_tenant)
            assert response.json()["data"]["characterUsage"] == {
                "sttInputCharactersPerMin": 60.0, "ttsOutputCharactersPerMin": 120.0,
                "sttInputCharacters": 120, "ttsOutputCharacters": 240, "relevantCallMinutes": 2.0,
            }
        other = _get(f"/analytics/tenant?dateFrom={day}&dateTo={day}"
                     f"&botId={analytics_tenant['unrated_bot_id']}", analytics_tenant)
        assert other.json()["data"]["characterUsage"]["ttsOutputCharacters"] == 0
    finally:
        session.rollback()
        session.execute(delete(UsageEvent).where(UsageEvent.tenant_id == tenant_id))
        session.commit()
        session.close()


@pytest.mark.parametrize("days", [1, 30])
@pytest.mark.parametrize("busiest", [True, False])
def test_the_character_query_never_looks_calls_up_event_by_event(days, busiest):
    """MySQL's own plan took 14 s for a month of production calls, and the hint
    without every other index named was slower still for a smaller tenant."""
    from sqlalchemy.dialects import mysql

    from backend.routers.analytics import _voice_characters

    session = get_sessionmaker()()
    try:
        connection = session.connection()
        tenant_id = connection.exec_driver_sql(
            "SELECT tenant_id FROM conversation_sessions GROUP BY tenant_id ORDER BY COUNT(*) DESC LIMIT 1"
        ).scalar() if busiest else "tn_x"
        end = datetime.combine(reporting_today(), time())
        statement = _voice_characters(tenant_id or "tn_x", end - timedelta(days=days), end, "bot_x").compile(
            dialect=mysql.dialect(), compile_kwargs={"literal_binds": True})
        plan = connection.exec_driver_sql(f"EXPLAIN {statement}").mappings().all()
        notes = connection.exec_driver_sql("SHOW WARNINGS").all()
        indexes = {row[0] for row in connection.exec_driver_sql(
            "SELECT DISTINCT index_name FROM information_schema.statistics"
            " WHERE table_schema = DATABASE() AND table_name = 'conversation_sessions'")}
    finally:
        session.close()
    assert [row["table"] for row in plan] == ["usage_events", "conversation_sessions"]
    assert plan[1]["type"] in ("ALL", "range") and "hash join" in plan[1]["Extra"]
    # MySQL only warns about a hint it cannot use, and drops it.
    assert [level for level, *_ in notes] == ["Note"], notes
    # No index may exist that the hint does not know about.
    assert indexes - {"PRIMARY", "ix_conversations_tenant_started"} == {
        name for name in indexes if name in str(statement).split("*/")[0]}


def _get(path: str, tenant: dict):
    with TestClient(app) as client:
        return client.get(f"{API}{path}", headers=tenant["headers"])


def test_date_range_selects_exactly_those_days(analytics_tenant):
    today = reporting_today()
    yesterday = today - timedelta(days=1)

    one_day = _get(f"/analytics/tenant?dateFrom={today}&dateTo={today}", analytics_tenant)
    assert one_day.status_code == 200, one_day.text
    payload = one_day.json()
    calls = _kpi(payload, "Total calls")
    assert calls["value"] == "10"
    assert calls["delta"] == 0.0  # compared with the day before (also 10 calls)
    assert _kpi(payload, "Avg call duration")["value"] == "01:30"
    assert [p["calls"] for p in payload["data"]["callsSeries"]] == [10]

    both = _get(f"/analytics/tenant?dateFrom={yesterday}&dateTo={today}", analytics_tenant)
    assert _kpi(both.json(), "Total calls")["value"] == "20"
    assert len(both.json()["data"]["callsSeries"]) == 2

    # A past day must not leak today's calls, and a day without calls is empty.
    past = _get(f"/analytics/tenant?dateFrom={yesterday}&dateTo={yesterday}", analytics_tenant)
    assert _kpi(past.json(), "Avg call duration")["value"] == "00:30"
    empty_day = today - timedelta(days=20)
    empty = _get(f"/analytics/tenant?dateFrom={empty_day}&dateTo={empty_day}", analytics_tenant)
    assert _kpi(empty.json(), "Total calls")["value"] == "0"
    assert empty.json()["data"]["languageMix"] == []


@pytest.mark.parametrize("path", [
    "/analytics/tenant?", "/usage/summary?", "/reports/usage/export?format=csv&",
])
def test_invalid_date_ranges_are_rejected(analytics_tenant, path):
    today = reporting_today()
    for query in (
        f"dateFrom={today}",
        f"dateTo={today}",
        f"dateFrom={today}&dateTo={today - timedelta(days=1)}",
        f"dateFrom={today - timedelta(days=90)}&dateTo={today}",
        "dateFrom=nonsense&dateTo=nonsense",
    ):
        response = _get(path + query, analytics_tenant)
        assert response.status_code == 422, (query, response.text)
    longest = _get(f"{path}dateFrom={today - timedelta(days=89)}&dateTo={today}", analytics_tenant)
    assert longest.status_code == 200, longest.text


def test_usage_summary_and_export_cover_the_same_days(analytics_tenant):
    from shared.models import UsageEvent

    today = reporting_today()
    yesterday = today - timedelta(days=1)
    tenant_id = analytics_tenant["tenant_id"]
    session = get_sessionmaker()()
    try:
        session.add_all([
            UsageEvent(
                id=new_id("ue"), tenant_id=tenant_id, bot_id=analytics_tenant["bot_id"],
                capability="tts", provider_code="sarvam", occurred_at=at, characters=chars,
            )
            for at, chars in (
                # Stored UTC; India's midnight is 18:30 UTC of the day before.
                (datetime.combine(yesterday, time(18, 29, 59)), 100),
                (datetime.combine(yesterday, time(18, 30, 0)), 20),
                (datetime.combine(today, time(18, 29, 59)), 3),
                (datetime.combine(today, time(18, 30, 0)), 4000),
            )
        ])
        session.commit()

        summary = _get(f"/usage/summary?dateFrom={today}&dateTo={today}", analytics_tenant).json()["data"]
        assert summary["capabilities"]["tts"]["characters"] == 23
        assert summary["period"]["days"] == 1

        export = _get(
            f"/reports/usage/export?format=csv&dateFrom={yesterday}&dateTo={yesterday}", analytics_tenant,
        )
        assert export.status_code == 200, export.text
        assert f"{yesterday}-to-{yesterday}" in export.headers["content-disposition"]
        rows = export.text.strip().splitlines()
        # The one day asked for, printed as DD-MM-YYYY like every date in a download.
        assert len(rows) == 2 and rows[1].startswith(f"{yesterday:%d-%m-%Y},")
    finally:
        session.rollback()
        session.execute(delete(UsageEvent).where(UsageEvent.tenant_id == tenant_id))
        session.commit()
        session.close()


def test_a_night_call_counts_on_its_day_in_india(analytics_tenant):
    """00:30 in India is 19:00 UTC of the day before. The rollup writer, the
    per-conversation figures and the bot list must all put it on the Indian day."""
    from shared.billing.metering import record_usage_event
    from shared.models import UsageEvent
    from voice_runtime.recording import SessionRecorder

    day = reporting_today() - timedelta(days=5)
    night_utc = datetime.combine(day - timedelta(days=1), time(19, 0))
    tenant_id, bot_id = analytics_tenant["tenant_id"], analytics_tenant["bot_id"]
    session = get_sessionmaker()()
    try:
        # A seeded price, so the cost rollup is written too.
        record_usage_event(
            session, tenant_id=tenant_id, bot_id=bot_id, capability="llm",
            provider_code="openai", model_code="gpt-4o-mini", input_tokens=10_000, occurred_at=night_utc,
        )
        session.commit()
        # The row the voice runtime writes when a call ends.
        call = SimpleNamespace(
            control_plane_id=new_id("cv"), session_id=f"vs_{uuid.uuid4().hex}", call_id=None,
            config=SimpleNamespace(tenant_id=tenant_id, bot_id=bot_id, prompt_id=None, prompt_version=None),
            channel="telephony", caller=None, language="hi-IN", disposition=None, events=[],
            started_at=night_utc.replace(tzinfo=timezone.utc).timestamp(),
            _record_usage_events=lambda *_: 0,
        )
        SessionRecorder._write_control_plane_row(call, 90, "caller_hangup")

        rollups = session.execute(select(UsageRecord.date, UsageRecord.calls, UsageRecord.cost_llm).where(
            UsageRecord.tenant_id == tenant_id, UsageRecord.bot_id == bot_id)).all()
        assert [(d, calls, float(cost)) for d, calls, cost in rollups] == [(day, 1, 0.0015)]

        on_day = _get(f"/analytics/tenant?dateFrom={day}&dateTo={day}&botId={bot_id}", analytics_tenant)
        assert on_day.json()["data"]["languageMix"] == [{"label": "Hindi", "value": 100}]
        assert _kpi(on_day.json(), "Total calls")["value"] == "1"
        assert _kpi(on_day.json(), "Avg call duration")["value"] == "01:30"
        before = day - timedelta(days=1)
        previous = _get(f"/analytics/tenant?dateFrom={before}&dateTo={before}&botId={bot_id}", analytics_tenant)
        assert _kpi(previous.json(), "Total calls")["value"] == "0"
        assert previous.json()["data"]["languageMix"] == []
    finally:
        session.rollback()
        session.execute(delete(UsageEvent).where(UsageEvent.tenant_id == tenant_id))
        session.commit()
        session.close()


@pytest.fixture()
def transcripts():
    from pymongo import MongoClient

    from shared.config import get_settings

    settings = get_settings()
    client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=4000)
    collection = client[settings.mongodb_database]["conversation_transcripts"]
    tenants: set[str] = set()

    def add(tenant_id: str, bot_id: str, started_at: datetime, **fields) -> None:
        tenants.add(tenant_id)
        collection.insert_one({
            "session_id": f"vs_{uuid.uuid4().hex}", "tenant_id": tenant_id, "bot_id": bot_id,
            "started_at": started_at, "channel": "freeswitch", "end_reason": "caller_hangup",
            "events": [], **fields,
        })

    yield add
    collection.delete_many({"tenant_id": {"$in": list(tenants)}})
    client.close()


def test_transferred_calls_count_only_calls_sent_to_the_telephony_side(analytics_tenant, transcripts):
    tid, bot = analytics_tenant["tenant_id"], analytics_tenant["bot_id"]
    day = reporting_today() - timedelta(days=3)
    noon = datetime.combine(day, time(6, 30))  # stored UTC, 12:00 in India
    handoff = [{"kind": "handoff"}]
    transcripts(tid, bot, noon, end_reason="transferred", events=handoff)
    transcripts(tid, analytics_tenant["unrated_bot_id"], noon, end_reason="transferred", events=handoff)
    transcripts(tid, bot, noon, channel="vaani", end_reason="completed", events=handoff)
    # 00:30 in India on ``day`` is still the evening before in UTC.
    transcripts(tid, bot, datetime.combine(day - timedelta(days=1), time(19, 0)), end_reason="transferred")
    transcripts(tid, bot, noon - timedelta(days=1), end_reason="transferred")
    # Not transferred: a browser handoff, a withdrawn transfer, a plain call, another tenant.
    transcripts(tid, bot, noon, channel="browser", events=handoff)
    transcripts(tid, bot, noon, events=[*handoff, {"kind": "transfer_not_taken_up"}])
    transcripts(tid, bot, noon)
    transcripts(f"tn_other_{uuid.uuid4().hex[:8]}", bot, noon, end_reason="transferred")

    query = f"/analytics/tenant?dateFrom={day}&dateTo={day}"
    kpi = _kpi(_get(query, analytics_tenant).json(), "Transfer requests")
    assert (kpi["value"], kpi["spark"], kpi["delta"]) == ("4", [4], 300.0)  # one the day before
    assert _kpi(_get(f"{query}&botId={bot}", analytics_tenant).json(), "Transfer requests")["value"] == "3"

    week = _get("/analytics/tenant?days=7", analytics_tenant).json()
    assert _kpi(week, "Transfer requests")["value"] == "5"
    assert _kpi(week, "Transfer requests")["spark"] == [0, 0, 1, 4, 0, 0, 0]
    labels = [k["label"] for k in week["data"]["kpis"]]
    assert labels.index("Transfer requests") == labels.index("Escalations") + 1
    assert labels.index("Agent connected") == labels.index("Transfer requests") + 1
    # None of these calls says how its transfer ended: unknown, not zero.
    assert _kpi(week, "Agent connected")["value"] == "—"


def test_the_transfer_count_reads_only_transferred_calls(analytics_tenant, transcripts, monkeypatch):
    """The indexes of the transcripts serve the query the page really sends."""
    from pymongo import MongoClient

    from backend.routers import analytics
    from shared.config import get_settings

    sent = []

    class Recorded:
        def aggregate(self, pipeline, **kwargs):
            sent.append(pipeline)
            raise RuntimeError("only the query is wanted")

    noon = datetime.combine(reporting_today(), time(hour=6, minute=30))
    tid, bot = analytics_tenant["tenant_id"], analytics_tenant["bot_id"]
    transcripts(tid, bot, noon, end_reason="transferred")
    transcripts(tid, bot, noon, channel="vaani", events=[{"kind": "handoff"}])
    for _ in range(20):
        transcripts(tid, bot, noon)
    with TestClient(app) as client:  # the start-up creates the indexes
        monkeypatch.setattr(analytics.Mongo, "transcripts", lambda: Recorded())
        assert client.get(f"{API}/analytics/tenant?days=30", headers=analytics_tenant["headers"]).status_code == 200
    settings = get_settings()
    mongo = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=4000)
    try:
        found = mongo[settings.mongodb_database]["conversation_transcripts"].find(sent[0][0]["$match"])
        stats = found.explain()["executionStats"]
    finally:
        mongo.close()
    assert stats["nReturned"] == 2
    assert stats["totalDocsExamined"] < 10  # of 22 calls: the other 20 are not read


def test_agent_connected_counts_only_transfers_an_agent_answered(analytics_tenant, transcripts):
    tid, bot = analytics_tenant["tenant_id"], analytics_tenant["bot_id"]
    day = reporting_today() - timedelta(days=2)
    noon = datetime.combine(day, time(6, 30))
    for outcome in ("connected", "connected", "agent_busy", "agent_rejected", "no_answer",
                    "ended_before_answer", "caller_hung_up", "failed", "unconfirmed", "pending"):
        transcripts(tid, bot, noon, end_reason="transferred", transfer={"state": "x", "outcome": outcome})
    transcripts(tid, bot, noon, end_reason="transferred")                      # recorded before outcomes were kept
    transcripts(tid, bot, noon - timedelta(days=1), end_reason="transferred",
                transfer={"state": "completed", "outcome": "connected"})

    kpis = _get(f"/analytics/tenant?dateFrom={day}&dateTo={day}", analytics_tenant).json()
    requested, connected = _kpi(kpis, "Transfer requests"), _kpi(kpis, "Agent connected")
    assert (requested["value"], requested["spark"]) == ("11", [11])
    assert (connected["value"], connected["spark"], connected["delta"]) == ("2", [2], 100.0)


def test_analytics_still_load_when_transcripts_are_unavailable(analytics_tenant, monkeypatch):
    from pymongo.errors import ServerSelectionTimeoutError

    from shared.db.mongo import Mongo

    def unavailable():
        raise ServerSelectionTimeoutError("down")

    monkeypatch.setattr(Mongo, "transcripts", unavailable)
    response = _get("/analytics/tenant?days=7", analytics_tenant)
    assert response.status_code == 200, response.text
    assert _kpi(response.json(), "Transfer requests")["value"] == "—"
    assert _kpi(response.json(), "Total calls")["value"] == "20"
