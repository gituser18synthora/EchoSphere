"""The calendar day usage and analytics are counted in: India time.

Timestamps are stored as naive UTC, but "today's calls" has to mean midnight to
midnight in India. The daily rollups (``usage_records.date``) are written under
this day and every dashboard, report and billing total reads the same one, so
the result never depends on the timezone of the server's clock.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

REPORTING_ZONE = ZoneInfo("Asia/Kolkata")


def reporting_day(instant: datetime) -> date:
    """The reporting day an instant falls on; a naive datetime is UTC."""
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(REPORTING_ZONE).date()


def reporting_today() -> date:
    return reporting_day(datetime.now(timezone.utc))


def reporting_day_bounds(first: date, last: date) -> tuple[datetime, datetime]:
    """Naive-UTC ``[start, end)`` instants covering both days completely."""
    def midnight(day: date) -> datetime:
        local = datetime.combine(day, time.min, tzinfo=REPORTING_ZONE)
        return local.astimezone(timezone.utc).replace(tzinfo=None)

    return midnight(first), midnight(last + timedelta(days=1))
