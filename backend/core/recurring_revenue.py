"""Monthly recurring revenue: one definition for every page that shows it."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shared.models import Plan, Subscription, Tenant

# A subscription earns recurring revenue while it is active, for a tenant and
# a plan that still exist. Trials and past-due subscriptions do not count.
EARNING = (
    Subscription.is_deleted.is_(False),
    Subscription.status == "active",
    Tenant.is_deleted.is_(False),
    Plan.is_deleted.is_(False),
)


def monthly_recurring_revenue(db: Session) -> tuple[float, int]:
    """(USD per month, number of subscriptions it comes from)."""
    total, count = db.execute(
        select(func.coalesce(func.sum(Subscription.mrr), 0), func.count(Subscription.id))
        .join(Tenant, Tenant.id == Subscription.tenant_id)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(*EARNING)
    ).one()
    return float(total), int(count)
