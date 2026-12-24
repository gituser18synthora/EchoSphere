"""Shared date-range query filtering for list endpoints and exports.

Timestamps are stored as naive UTC (see ``backend.serializers.iso``, which
labels them ``Z``). A range bound arrives in one of two forms:

* a bare ``YYYY-MM-DD``: that whole calendar day **in India time** (see
  ``shared.ist``), the same day every dashboard, report and export counts in.
  ``dateFrom=2026-12-24&dateTo=2026-12-24`` is every call from
  ``2026-12-23T18:30:00Z`` up to, not including, ``2026-12-24T18:30:00Z``.
  The product's own pages send this form.
* an ISO-8601 instant, for integrations that need an exact time. An offset is
  honoured; a value without one is UTC. An upper bound given as an instant
  includes that instant, as it always has.

``parse_date_range`` returns ``(start, before)``: ``start`` is inclusive and
``before`` is EXCLUSIVE, so a caller writes ``column >= start`` and
``column < before`` and a day never loses its last second or borrows the next
day's first.
"""

from datetime import date, datetime, timedelta, timezone

from shared.errors import ApiError
from shared.ist import ist_day_bounds
from shared.reporting_day import reporting_today

_HINT = "Use YYYY-MM-DD or an ISO-8601 timestamp."

# Longest day window the analytics and report endpoints aggregate at once.
MAX_WINDOW_DAYS = 90


def resolve_day_window(
    days: int, date_from: date | None, date_to: date | None
) -> tuple[date, date]:
    """Inclusive ``(start, end)`` calendar days for analytics and reports.

    ``dateFrom``/``dateTo`` select exact days (the same day twice is that one
    day) and win over ``days``, which means "the last N days including today".
    Days are reporting days (India time, see ``shared.reporting_day``).
    """
    if date_from is None and date_to is None:
        end = reporting_today()
        return end - timedelta(days=days - 1), end
    if date_from is None or date_to is None:
        missing = "dateFrom" if date_from is None else "dateTo"
        raise ApiError(
            "A date range needs both a start and an end.",
            422,
            errors=[{"field": missing, "message": "Send dateFrom and dateTo together."}],
        )
    if date_from > date_to:
        raise ApiError(
            "The start of the date range is after its end.",
            422,
            errors=[{"field": "dateFrom", "message": "Must be on or before dateTo."}],
        )
    if (date_to - date_from).days + 1 > MAX_WINDOW_DAYS:
        raise ApiError(
            f"Choose a date range of up to {MAX_WINDOW_DAYS} days.",
            422,
            errors=[{"field": "dateTo", "message": f"At most {MAX_WINDOW_DAYS} days."}],
        )
    return date_from, date_to


def parse_range_bound(
    value: str | None, *, field: str, end_of_day: bool = False
) -> datetime | None:
    """One range bound as a naive-UTC datetime, or None when unset.

    A date-only value is an India day: its first instant, or with
    ``end_of_day`` the first instant of the NEXT day, which is the exclusive
    end of the range. An instant given as an upper bound is included, so its
    exclusive end is one microsecond later.
    """
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None

    try:
        parsed_date = date.fromisoformat(raw) if len(raw) == 10 else None
    except ValueError:
        parsed_date = None
    if parsed_date is not None:
        try:
            start, before = ist_day_bounds(parsed_date)
        except OverflowError:
            raise ApiError(
                f"'{value}' is not a valid date.", 422, errors=[{"field": field, "message": _HINT}]
            ) from None
        return before if end_of_day else start

    try:
        # `fromisoformat` only learned to read a trailing Z in 3.11; normalising
        # keeps this working on either interpreter.
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00").replace("z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed + timedelta(microseconds=1) if end_of_day else parsed
    except (ValueError, OverflowError):
        raise ApiError(
            f"'{value}' is not a valid date.",
            422,
            errors=[{"field": field, "message": _HINT}],
        ) from None


def parse_date_range(
    date_from: str | None,
    date_to: str | None,
    *,
    from_field: str = "dateFrom",
    to_field: str = "dateTo",
) -> tuple[datetime | None, datetime | None]:
    """Validated ``(start, before)`` bounds, naive UTC.

    ``start`` is inclusive, ``before`` is exclusive. Bare dates are India
    days and both named days are covered completely.
    """
    start = parse_range_bound(date_from, field=from_field)
    before = parse_range_bound(date_to, field=to_field, end_of_day=True)
    if start is not None and before is not None and start >= before:
        raise ApiError(
            "The start of the date range is after its end.",
            422,
            errors=[{"field": from_field, "message": f"Must be on or before {to_field}."}],
        )
    return start, before
