"""Date-range query bound parsing shared by list endpoints and exports.

The contract these tests pin down: a bound arrives as a bare day or as an
instant and always comes back as naive UTC, which is how
`conversation_sessions.started_at` is stored, so a comparison can never mix an
aware and a naive datetime. A bare day is a calendar day in India (it was a
UTC day until 2026-12-24, which cut every day at 05:30 in the morning); the
range comes back as `[start, before)` with an exclusive end.
"""

from datetime import datetime

import pytest

from backend.core.date_filters import parse_date_range, parse_range_bound
from shared.errors import ApiError


@pytest.mark.parametrize("value", [None, "", "   "])
def test_unset_bounds_do_not_filter(value):
    assert parse_range_bound(value, field="dateFrom") is None


def test_bare_day_is_the_whole_india_day_with_an_exclusive_end():
    # 10 Aug in India starts at 18:30 UTC on the 9th and ends, exclusively,
    # at 18:30 UTC on the 10th.
    assert parse_range_bound("2026-08-10", field="dateFrom") == datetime(2026, 8, 9, 18, 30, 0)
    end = parse_range_bound("2026-08-10", field="dateTo", end_of_day=True)
    assert end == datetime(2026, 8, 10, 18, 30, 0)


def test_the_example_day_of_the_requirement():
    """24 Dec 2026 IST = 2026-12-23T18:30:00Z up to, not including, 2026-12-24T18:30:00Z."""
    start, before = parse_date_range("2026-12-24", "2026-12-24")
    assert (start, before) == (datetime(2026, 12, 23, 18, 30), datetime(2026, 12, 24, 18, 30))
    last_second = datetime(2026, 12, 24, 18, 29, 59)
    assert start <= datetime(2026, 12, 23, 18, 30) < before
    assert start <= last_second < before
    assert not (datetime(2026, 12, 23, 18, 29, 59) >= start)       # 23 Dec, 11:59:59 PM IST
    assert not (datetime(2026, 12, 24, 18, 30, 0) < before)        # 25 Dec, 12:00:00 AM IST


def test_days_across_a_month_and_a_year_end():
    assert parse_date_range("2026-12-31", "2027-01-01") == (
        datetime(2026, 12, 30, 18, 30), datetime(2027, 1, 1, 18, 30))
    assert parse_date_range("2028-02-29", "2028-03-01") == (
        datetime(2028, 2, 28, 18, 30), datetime(2028, 3, 1, 18, 30))


def test_instants_are_normalised_to_naive_utc():
    # The UI sends the viewer's local midnight as an instant; IST is +05:30, so
    # the stored-UTC bound is the previous evening — not 00:00 UTC.
    ist_midnight = parse_range_bound("2026-08-10T00:00:00+05:30", field="dateFrom")
    assert ist_midnight == datetime(2026, 8, 9, 18, 30, 0)
    assert ist_midnight.tzinfo is None
    assert parse_range_bound("2026-08-10T04:30:00Z", field="dateFrom") == datetime(2026, 8, 10, 4, 30)
    assert parse_range_bound("2026-08-10T04:30:00", field="dateFrom") == datetime(2026, 8, 10, 4, 30)


def test_an_instant_given_as_the_upper_bound_is_still_included():
    """An explicit instant is used as given: only bare days are expanded.
    The end is exclusive, so it lies one microsecond after the instant."""
    assert parse_range_bound(
        "2026-08-10T23:59:59.999000+00:00", field="dateTo", end_of_day=True
    ) == datetime(2026, 8, 10, 23, 59, 59, 999001)
    start, before = parse_date_range("2026-08-10T04:30:00Z", "2026-08-10T04:30:00Z")
    assert start == datetime(2026, 8, 10, 4, 30) < before     # one instant is a valid range


@pytest.mark.parametrize("value", ["yesterday", "10-08-2026", "2026-13-01", "2026-08-10T99:00:00"])
def test_unparseable_values_are_rejected_with_the_field(value):
    with pytest.raises(ApiError) as excinfo:
        parse_range_bound(value, field="dateFrom")
    assert excinfo.value.status_code == 422
    assert excinfo.value.errors[0]["field"] == "dateFrom"


def test_single_day_range_is_valid_and_covers_the_day():
    start, before = parse_date_range("2026-08-10", "2026-08-10")
    assert start == datetime(2026, 8, 9, 18, 30, 0)
    assert before == datetime(2026, 8, 10, 18, 30, 0)
    assert start < before


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata", "America/New_York", "Asia/Dubai"])
def test_the_server_zone_does_not_move_a_day(zone, monkeypatch):
    import time

    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        assert parse_date_range("2026-12-24", "2026-12-24") == (
            datetime(2026, 12, 23, 18, 30), datetime(2026, 12, 24, 18, 30))
    finally:
        monkeypatch.undo()
        time.tzset()


def test_inverted_range_is_rejected():
    with pytest.raises(ApiError) as excinfo:
        parse_date_range("2026-08-11", "2026-08-10")
    assert excinfo.value.status_code == 422
    assert excinfo.value.errors[0]["field"] == "dateFrom"


def test_open_ended_ranges_are_allowed():
    assert parse_date_range("2026-08-10", None)[1] is None
    assert parse_date_range(None, "2026-08-10")[0] is None
    assert parse_date_range(None, None) == (None, None)
