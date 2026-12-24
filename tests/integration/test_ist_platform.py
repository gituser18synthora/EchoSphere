"""India time against the real local database and API.

What only a real MySQL can show: the session clock is pinned, the rows MySQL
stamps itself (``created_at`` / ``updated_at``) reach the API as the right
instant, and a day filter on such a column selects the India day.

Rows are uniquely suffixed and deleted in teardown; existing data is never
changed.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy import text as sa_text

from backend.core.security import create_access_token
from backend.main import app
from shared.db.mysql import get_engine, get_sessionmaker
from shared.ist import ist_day_bounds, ist_today, to_ist
from shared.models import PlatformAlert, User

pytestmark = pytest.mark.integration

API = "/api/v1"
_SUFFIX = uuid.uuid4().hex[:8]
NOW_ROW = f"al_ist_{_SUFFIX}_now"
# created_at is written as India wall clock (what NOW() writes); occurred_at is NULL,
# so the alert is placed in time by created_at.
EDGE_ROWS = {
    f"al_ist_{_SUFFIX}_before": "2026-06-09 23:59:59",     # 09 Jun 11:59:59 PM IST
    f"al_ist_{_SUFFIX}_open": "2026-06-10 00:00:00",       # 10 Jun 12:00:00 AM IST
    f"al_ist_{_SUFFIX}_close": "2026-06-10 23:59:59",      # 10 Jun 11:59:59 PM IST
    f"al_ist_{_SUFFIX}_next": "2026-06-11 00:00:00",       # 11 Jun 12:00:00 AM IST
}


def _bearer(email: str) -> dict:
    session = get_sessionmaker()()
    try:
        user = session.execute(select(User).where(User.email == email)).scalar_one()
        token = create_access_token(user_id=user.id, role=user.role.code, tenant_id=user.tenant_id)
        return {"Authorization": f"Bearer {token}"}
    finally:
        session.close()


@pytest.fixture(scope="module")
def client():
    insert = (
        "INSERT INTO platform_alerts (id, severity, title, source, scope, status, is_deleted, created_at, updated_at) "
        "VALUES (:id, 'info', :title, 'ist-test', 'platform', 'open', 0, {at}, {at})"
    )
    with get_engine().begin() as conn:
        conn.execute(sa_text(insert.format(at="NOW()")), {"id": NOW_ROW, "title": f"ist {_SUFFIX} now"})
        for row_id, wall_clock in EDGE_ROWS.items():
            conn.execute(sa_text(insert.format(at=":at")),
                         {"id": row_id, "title": f"ist {_SUFFIX} edge", "at": wall_clock})
    with TestClient(app) as test_client:
        yield test_client
    with get_engine().begin() as conn:
        conn.execute(sa_text("DELETE FROM platform_alerts WHERE id LIKE :pattern"),
                     {"pattern": f"al_ist_{_SUFFIX}_%"})


@pytest.fixture(scope="module")
def super_admin():
    return _bearer("alex.rivera@aurexion.com")


def _alerts(client, super_admin, **params) -> dict:
    response = client.get(f"{API}/alerts", headers=super_admin,
                          params={"paginated": "true", "pageSize": 200, "search": f"ist {_SUFFIX}", **params})
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()["data"]}


def test_the_session_clock_is_india_time_whatever_the_server_is_set_to(client):
    with get_engine().connect() as conn:
        zone, db_now, db_utc = conn.execute(sa_text("SELECT @@session.time_zone, NOW(), UTC_TIMESTAMP()")).one()
    assert zone == "+05:30"
    assert abs((db_now - db_utc) - timedelta(hours=5, minutes=30)) < timedelta(seconds=2)


def test_a_row_mysql_stamped_now_is_read_as_now(client):
    """Stored: India wall clock. Python: UTC, within seconds of this moment."""
    with get_engine().connect() as conn:
        raw = conn.execute(sa_text("SELECT created_at FROM platform_alerts WHERE id = :i"), {"i": NOW_ROW}).scalar_one()
    session = get_sessionmaker()()
    try:
        row = session.get(PlatformAlert, NOW_ROW)
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        assert abs((row.created_at - now_utc).total_seconds()) < 120
        assert raw - row.created_at == timedelta(hours=5, minutes=30)          # the stored value is untouched
        assert to_ist(row.created_at).replace(tzinfo=None) == raw              # and it IS India's wall clock
    finally:
        session.close()


def test_the_api_sends_the_right_instant_for_a_mysql_stamped_time(client, super_admin):
    """It was sent five and a half hours in the future: India digits labelled "Z"."""
    row = _alerts(client, super_admin)[NOW_ROW]
    for field in ("createdAt", "updatedAt", "time"):
        assert row[field].endswith("Z"), row[field]
        sent = datetime.fromisoformat(row[field].replace("Z", "+00:00"))
        assert abs((sent - datetime.now(timezone.utc)).total_seconds()) < 120, (field, row[field])


def test_a_day_filter_on_a_mysql_stamped_column_selects_the_india_day(client, super_admin):
    tenth = _alerts(client, super_admin, dateFrom="2026-06-10", dateTo="2026-06-10")
    assert set(tenth) == {f"al_ist_{_SUFFIX}_open", f"al_ist_{_SUFFIX}_close"}
    assert tenth[f"al_ist_{_SUFFIX}_open"]["time"] == "2026-06-09T18:30:00Z"
    assert tenth[f"al_ist_{_SUFFIX}_close"]["time"] == "2026-06-10T18:29:59Z"
    assert set(_alerts(client, super_admin, dateFrom="2026-06-11", dateTo="2026-06-11")) == {
        f"al_ist_{_SUFFIX}_next"}
    assert set(_alerts(client, super_admin, dateTo="2026-06-09")) == {f"al_ist_{_SUFFIX}_before"}
    today = ist_today().isoformat()
    assert NOW_ROW in _alerts(client, super_admin, dateFrom=today, dateTo=today)


def test_alerts_are_ordered_by_the_instant_they_happened(client, super_admin):
    ids = [row_id for row_id in _alerts(client, super_admin) if row_id in EDGE_ROWS]
    assert ids == [f"al_ist_{_SUFFIX}_{name}" for name in ("next", "close", "open", "before")]


def test_usage_windows_are_whole_india_days(client, super_admin):
    response = client.get(f"{API}/usage/platform?days=1", headers=super_admin)
    assert response.status_code == 200, response.text
    period = response.json()["data"]["period"]
    start, before = ist_day_bounds(ist_today())
    assert period["start"] == start.isoformat() + "Z"
    assert period["before"] == before.isoformat() + "Z"
    assert period["end"] == (before - timedelta(seconds=1)).isoformat() + "Z"
    assert period["timeZone"] == "Asia/Kolkata" and period["days"] == 1
    week = client.get(f"{API}/usage/platform?days=7", headers=super_admin).json()["data"]["period"]
    assert week["before"] == period["before"]
    assert week["start"] == (start - timedelta(days=6)).isoformat() + "Z"


def test_an_unknown_tenant_time_zone_is_refused(client):
    tenant_admin = _bearer("priya.sharma@meridianhealth.com")
    before = client.get(f"{API}/tenant/settings", headers=tenant_admin).json()["data"]["timezone"]
    response = client.put(f"{API}/tenant/settings", headers=tenant_admin, json={"timezone": "Mars/Olympus_Mons"})
    assert response.status_code == 422, response.text
    assert client.get(f"{API}/tenant/settings", headers=tenant_admin).json()["data"]["timezone"] == before


def test_the_old_default_zone_reads_as_india_time_and_a_chosen_utc_is_kept(client):
    from shared.models import TenantSetting

    tenant_admin = _bearer("priya.sharma@meridianhealth.com")
    read = lambda: client.get(f"{API}/tenant/settings", headers=tenant_admin).json()["data"]["timezone"]  # noqa: E731
    session = get_sessionmaker()()
    try:
        tenant_id = session.execute(
            select(User.tenant_id).where(User.email == "priya.sharma@meridianhealth.com")).scalar_one()
        row = session.execute(select(TenantSetting).where(TenantSetting.tenant_id == tenant_id)).scalar_one()
        stored_before = row.timezone
        try:
            # What every tenant created before this change holds.
            row.timezone = "UTC"
            session.commit()
            assert read() == "Asia/Kolkata"
            # Asked for by name, UTC is a choice and stays one.
            response = client.put(f"{API}/tenant/settings", headers=tenant_admin, json={"timezone": "UTC"})
            assert response.status_code == 200, response.text
            assert read() == "Etc/UTC"
            session.refresh(row)
            assert row.timezone == "Etc/UTC"
        finally:
            session.refresh(row)
            row.timezone = stored_before
            session.commit()
    finally:
        session.close()


def test_audit_history_reads_a_bare_date_as_an_india_day(client, super_admin):
    response = client.get(f"{API}/audit", headers=super_admin,
                          params={"dateFrom": "2026-06-10", "dateTo": "2026-06-10", "pageSize": 1})
    assert response.status_code == 200, response.text
    assert client.get(f"{API}/audit", headers=super_admin, params={"dateFrom": "10-06-2026"}).status_code == 422
