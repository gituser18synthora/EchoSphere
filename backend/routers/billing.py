"""Plans, subscriptions, invoices and the billing overview (Super Admin)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import Session

from backend.core.conversation_search import search_pattern
from backend.core.deps import require_super_admin
from backend.core.pagination import PageParams, page_params
from backend.core.recurring_revenue import monthly_recurring_revenue
from backend.core.responses import ok, paginated
from shared.db.mysql import get_db
from shared.models import Invoice, Plan, Subscription, Tenant, UsageRecord, User
from shared.reporting_day import reporting_today
from backend.serializers import serialize_invoice, serialize_plan, serialize_subscription

router = APIRouter(tags=["Billing"])


@router.get("/plans")
def list_plans(user: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    plans = db.scalars(select(Plan).order_by(Plan.price_monthly.asc())).all()
    return ok([serialize_plan(p) for p in plans])


@router.get("/subscriptions")
def list_subscriptions(
    params: PageParams = Depends(page_params),
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    today = reporting_today()
    stmt = (
        select(Subscription, Tenant.name, Plan.code)
        .join(Tenant, Tenant.id == Subscription.tenant_id)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.is_deleted.is_(False), Tenant.is_deleted.is_(False))
    )
    if params.search:
        stmt = stmt.where(Tenant.name.like(f"%{params.search}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(Subscription.created_at.asc()).offset(params.offset).limit(params.page_size)
    ).all()

    tenant_ids = [s.tenant_id for s, _, _ in rows]
    minutes = {}
    if tenant_ids:
        minutes = dict(
            db.execute(
                select(UsageRecord.tenant_id, func.coalesce(func.sum(UsageRecord.minutes), 0))
                .where(
                    UsageRecord.tenant_id.in_(tenant_ids),
                    UsageRecord.bot_id.is_(None),
                    extract("year", UsageRecord.date) == today.year,
                    extract("month", UsageRecord.date) == today.month,
                )
                .group_by(UsageRecord.tenant_id)
            ).all()
        )
    return paginated(
        [
            serialize_subscription(
                s, tenant_name=tname, plan_code=pcode,
                minutes_used=float(minutes.get(s.tenant_id, 0)),
            )
            for s, tname, pcode in rows
        ],
        page=params.page, page_size=params.page_size, total=total,
    )


@router.get("/invoices")
def list_invoices(
    params: PageParams = Depends(page_params),
    status: str | None = Query(None),
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Invoice, Tenant.name)
        .join(Tenant, Tenant.id == Invoice.tenant_id)
        # The export applies the same filters: the list and the file agree.
        .where(Invoice.is_deleted.is_(False), Tenant.is_deleted.is_(False))
    )
    if status:
        stmt = stmt.where(Invoice.status == status)
    if params.search:
        pattern = search_pattern(params.search)
        stmt = stmt.where(or_(*(
            column.like(pattern, escape="\\") for column in (Invoice.id, Tenant.name, Invoice.period)
        )))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(Invoice.issued_at.desc(), Invoice.id.asc()).offset(params.offset).limit(params.page_size)
    ).all()
    return paginated(
        [serialize_invoice(i, tenant_name=tname) for i, tname in rows],
        page=params.page, page_size=params.page_size, total=total,
    )


@router.get("/billing/summary")
def billing_summary(
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    """Recurring revenue, invoice totals and this month's usage per tenant.

    The usage comes from the daily totals the calls themselves are added to,
    so the page has real figures before any invoice exists.
    """
    today = reporting_today()
    first = today.replace(day=1)
    mrr, active_subscriptions = monthly_recurring_revenue(db)

    invoices = {status: {"count": 0, "amountUsd": 0.0} for status in ("paid", "open", "past_due", "void")}
    for status, count, amount in db.execute(
        select(Invoice.status, func.count(), func.sum(Invoice.amount))
        .join(Tenant, Tenant.id == Invoice.tenant_id)
        .where(Invoice.is_deleted.is_(False), Tenant.is_deleted.is_(False))
        .group_by(Invoice.status)
    ).all():
        invoices[status] = {"count": int(count), "amountUsd": float(amount or 0)}

    cost = (
        UsageRecord.cost_llm + UsageRecord.cost_tts + UsageRecord.cost_stt
        + UsageRecord.cost_embedding + UsageRecord.cost_telephony
    )
    usage = {
        row[0]: row[1:]
        for row in db.execute(
            select(
                UsageRecord.tenant_id, func.sum(UsageRecord.calls),
                func.sum(UsageRecord.minutes), func.sum(cost),
            )
            .where(
                UsageRecord.bot_id.is_(None),
                UsageRecord.date >= first,
                UsageRecord.date <= today,
            )
            .group_by(UsageRecord.tenant_id)
        ).all()
    }
    subscriptions = {
        row.tenant_id: row
        for row in db.execute(
            select(
                Subscription.tenant_id, Subscription.status, Subscription.mrr,
                Subscription.minutes_included, Plan.name.label("plan"),
            )
            .join(Plan, Plan.id == Subscription.plan_id)
            .where(Subscription.is_deleted.is_(False))
        ).all()
    }
    tenants = []
    for tenant_id, name in db.execute(
        select(Tenant.id, Tenant.name).where(Tenant.is_deleted.is_(False))
    ).all():
        used, plan = usage.get(tenant_id), subscriptions.get(tenant_id)
        if used is None:
            continue  # no usage this month; /subscriptions lists every plan
        calls, minutes, cost_usd = used
        tenants.append({
            "tenantId": tenant_id,
            "tenant": name,
            "plan": plan.plan if plan else None,
            "subscriptionStatus": plan.status if plan else None,
            "mrrUsd": float(plan.mrr) if plan else 0.0,
            "minutesIncluded": plan.minutes_included if plan else None,
            "calls": int(calls or 0),
            "minutes": float(minutes or 0),
            "costUsd": float(cost_usd or 0),
        })
    tenants.sort(key=lambda row: (-row["costUsd"], row["tenant"].lower()))
    return ok({
        "period": {"from": first.isoformat(), "to": today.isoformat()},
        "mrrUsd": mrr,
        "activeSubscriptions": active_subscriptions,
        "invoices": invoices,
        "tenants": tenants,
        "costUsd": round(sum(row["costUsd"] for row in tenants), 6),
    })
