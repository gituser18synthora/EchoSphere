"""Usage and analytics count calendar days in India, whatever the server clock says."""

from datetime import date, datetime, timedelta, timezone

from shared.reporting_day import reporting_day, reporting_day_bounds, reporting_today


def test_the_day_changes_at_midnight_in_india():
    # 18:30 UTC is 00:00 in India. Naive datetimes are UTC, as stored.
    assert reporting_day(datetime(2026, 12, 21, 18, 29, 59)) == date(2026, 12, 21)
    assert reporting_day(datetime(2026, 12, 21, 18, 30)) == date(2026, 12, 22)
    assert reporting_day(datetime(2026, 12, 21, 18, 30, tzinfo=timezone.utc)) == date(2026, 12, 22)


def test_bounds_cover_whole_days_and_agree_with_reporting_day():
    start, before = reporting_day_bounds(date(2026, 12, 21), date(2026, 12, 22))
    assert start == datetime(2026, 12, 20, 18, 30)
    assert before == datetime(2026, 12, 22, 18, 30)
    assert reporting_day(start) == date(2026, 12, 21)
    assert reporting_day(before - timedelta(seconds=1)) == date(2026, 12, 22)
    assert reporting_day(before) == date(2026, 12, 23)


def test_today_does_not_follow_the_server_timezone(monkeypatch):
    import time

    for zone in ("UTC", "America/New_York", "Asia/Kolkata"):
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        assert reporting_today() == (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    monkeypatch.undo()
    time.tzset()
