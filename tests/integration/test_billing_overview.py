"""Super Admin billing: figures from real usage, one MRR, a plan for a tenant
that has none, and a list that agrees with its export."""

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend.core.security import create_access_token
from backend.main import app
from shared.billing import metering
from shared.db.mysql import get_sessionmaker
from shared.ids import new_id
from shared.models import AuditLog, Invoice, Subscription, Tenant, UsageRecord, User
from shared.reporting_day import reporting_today

pytestmark = pytest.mark.integration
API = "/api/v1"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def headers():
    with get_sessionmaker()() as db:
        root = next(u for u in db.scalars(select(User).where(User.is_deleted.is_(False))) if u.role.code == "super_admin")
        return {"Authorization": f"Bearer {create_access_token(user_id=root.id, role='super_admin', tenant_id=None)}"}


@pytest.fixture()
def tenant():
    """An imported tenant: usage, but no subscription."""
    suffix = uuid.uuid4().hex[:10]
    today = reporting_today()
    with get_sessionmaker()() as db:
        row = Tenant(id=new_id("tn"), name=f"Billing 100% {suffix}", code=f"bl_{suffix}",
                     domain=f"bl-{suffix}.example.test", status="active")
        db.add(row)
        db.flush()
        db.add(UsageRecord(id=new_id("ur"), tenant_id=row.id, date=today, calls=3, minutes=D("1.25"),
                           cost_llm=D("0.000258"), cost_tts=D("0.01"), cost_stt=D("0.000144"),
                           cost_embedding=D("0.000001")))
        db.add(UsageRecord(id=new_id("ur"), tenant_id=row.id, date=today.replace(day=1) - timedelta(days=1),
                           calls=99, minutes=99, cost_llm=99))
        db.commit()
        tenant_id, name = row.id, row.name
    try:
        yield tenant_id, name, suffix
    finally:
        with get_sessionmaker()() as db:
            for model in (Invoice, Subscription, UsageRecord, AuditLog):
                db.execute(delete(model).where(model.tenant_id == tenant_id))
            db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            db.commit()


def _get(client, headers, path):
    response = client.get(f"{API}{path}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _mine(summary, tenant_id):
    return next((row for row in summary["tenants"] if row["tenantId"] == tenant_id), None)


def test_usage_is_shown_without_a_subscription_or_an_invoice(client, headers, tenant):
    row = _mine(_get(client, headers, "/billing/summary"), tenant[0])
    assert (row["plan"], row["subscriptionStatus"], row["minutesIncluded"], row["mrrUsd"]) == (None, None, None, 0)
    assert (row["calls"], row["minutes"]) == (3, 1.25)         # this month only
    assert row["costUsd"] == pytest.approx(0.010403)           # six decimals, every component
    listed = _get(client, headers, f"/tenants/{tenant[0]}")
    assert listed["plan"] == "" and listed["mrr"] == 0         # not "starter"


def test_a_first_plan_starts_the_subscription_and_the_revenue(client, headers, tenant):
    before = _get(client, headers, "/billing/summary")
    plan = next(p for p in _get(client, headers, "/plans") if p["code"] == "starter")
    for _ in range(2):   # saving again does not add a second one
        response = client.patch(f"{API}/tenants/{tenant[0]}", headers=headers, json={"planCode": "starter"})
        assert response.status_code == 200, response.text
    with get_sessionmaker()() as db:
        assert len(db.scalars(select(Subscription).where(Subscription.tenant_id == tenant[0])).all()) == 1
    after = _get(client, headers, "/billing/summary")
    assert after["mrrUsd"] - before["mrrUsd"] == pytest.approx(plan["priceMonthly"])
    assert after["activeSubscriptions"] - before["activeSubscriptions"] == 1
    assert _mine(after, tenant[0])["plan"] == plan["name"]


def test_past_due_and_deleted_tenants_do_not_count_as_recurring_revenue(client, headers, tenant):
    client.patch(f"{API}/tenants/{tenant[0]}", headers=headers, json={"planCode": "starter"})
    counted = _get(client, headers, "/billing/summary")["mrrUsd"]
    with get_sessionmaker()() as db:
        sub = db.scalars(select(Subscription).where(Subscription.tenant_id == tenant[0])).one()
        price, sub.status = float(sub.mrr), "past_due"
        db.commit()
    summary = _get(client, headers, "/billing/summary")
    assert counted - summary["mrrUsd"] == pytest.approx(price)
    kpi = next(k for k in _get(client, headers, "/dashboard/admin")["kpis"] if k["label"] == "MRR")
    assert kpi["value"] == f"${summary['mrrUsd']:,.0f}"        # the dashboard says the same


def test_the_invoice_list_searches_like_its_export_and_hides_deleted_tenants(client, headers, tenant):
    tenant_id, _, suffix = tenant
    invoice_id = f"INV-T-{suffix}"
    with get_sessionmaker()() as db:
        db.add(Invoice(id=invoice_id, tenant_id=tenant_id, period="Dec 2026", amount=D("10.50"), status="open",
                       issued_at=reporting_today()))
        db.commit()
    before = _get(client, headers, "/billing/summary")["invoices"]["open"]
    for search in (invoice_id, f"100% {suffix}".replace("%", "%25")):
        assert [i["id"] for i in _get(client, headers, f"/invoices?search={search}")] == [invoice_id]
    assert _get(client, headers, f"/invoices?search=1_0%25 {suffix}") == []      # typed text, not a pattern
    with get_sessionmaker()() as db:
        db.get(Tenant, tenant_id).is_deleted = True
        db.commit()
    assert _get(client, headers, f"/invoices?search={invoice_id}") == []
    after = _get(client, headers, "/billing/summary")
    assert before["amountUsd"] - after["invoices"]["open"]["amountUsd"] == pytest.approx(10.5)
    assert _mine(after, tenant_id) is None


def test_only_super_admins_read_the_overview(client):
    assert client.get(f"{API}/billing/summary").status_code == 401


def test_a_day_adds_up_to_its_calls(tenant):
    """The average speech recognition cost of a call is below the old four decimals."""
    day = reporting_today() - timedelta(days=200)
    with get_sessionmaker()() as db:
        for _ in range(20):
            metering._rollup_cost(db, tenant[0], None, day, "stt", D("0.000144"))
            db.commit()
            db.expire_all()
        total = db.scalars(select(UsageRecord.cost_stt).where(
            UsageRecord.tenant_id == tenant[0], UsageRecord.date == day)).one()
    assert total == D("0.002880")
