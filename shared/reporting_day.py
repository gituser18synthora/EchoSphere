"""The calendar day usage and analytics are counted in: India time.

Timestamps are stored as naive UTC, but "today's calls" has to mean midnight to
midnight in India. The daily rollups (``usage_records.date``) are written under
this day and every dashboard, report and billing total reads the same one, so
the result never depends on the timezone of the server's clock.

The rules themselves live in ``shared.ist`` (the platform's one place for
India time); these names are kept for the code that already reads them.
"""

from datetime import date, datetime

from shared.ist import IST, ist_day, ist_day_bounds, ist_today

REPORTING_ZONE = IST


def reporting_day(instant: datetime) -> date:
    """The reporting day an instant falls on; a naive datetime is UTC."""
    return ist_day(instant)


def reporting_today() -> date:
    return ist_today()


def reporting_day_bounds(first: date, last: date) -> tuple[datetime, datetime]:
    """Naive-UTC ``[start, end)`` instants covering both days completely."""
    return ist_day_bounds(first, last)
