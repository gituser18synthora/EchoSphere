"""India time is the platform's business and display zone (``shared.ist``).

Every test here is run under four server zones (the ``server_zone`` fixture:
UTC, Asia/Kolkata, America/New_York, Asia/Dubai). The expected values never
change with the zone: nothing in the product reads the server's clock zone.
The reference day of the requirement is used throughout:

    24 Dec 2026 IST = 2026-12-23T18:30:00Z up to, not including, 2026-12-24T18:30:00Z
"""

import logging
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock
from zoneinfo import ZoneInfo

import pytest

from shared import ist
from shared.ist import (
    IST, UTC, as_utc, epoch_seconds, format_ist, format_ist_date, format_ist_time, from_ist_wall_clock,
    iso_ist, iso_utc, ist_day, ist_day_bounds, ist_day_bounds_aware, ist_file_stamp, ist_now, ist_today,
    last_days, named_range, normalize_body_instant, parse_instant, schedule_instant, to_ist, to_naive_utc,
    utc_now, utc_now_naive, zone_or_ist,
)

SERVER_ZONES = ["UTC", "Asia/Kolkata", "America/New_York", "Asia/Dubai"]


@pytest.fixture(autouse=True, params=SERVER_ZONES)
def server_zone(request, monkeypatch):
    """The whole module runs once per zone the server could be set to."""
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


def at(*parts) -> datetime:
    return datetime(*parts, tzinfo=UTC)


class FrozenClock:
    """Freezes ``datetime.now`` inside ``shared.ist`` at one UTC instant."""

    def __init__(self, monkeypatch, instant: datetime):
        class _Datetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return instant.astimezone(tz) if tz else instant.astimezone().replace(tzinfo=None)

        monkeypatch.setattr(ist, "datetime", _Datetime)


# ── 1-4: now, today, conversion ──────────────────────────────────────────────

def test_01_the_server_zone_really_changes_under_this_module(server_zone):
    # Guards the tests themselves: local time follows the fixture.
    assert time.strftime("%z", time.localtime(0)) == {
        "UTC": "+0000", "Asia/Kolkata": "+0530", "America/New_York": "-0500", "Asia/Dubai": "+0400",
    }[server_zone]


def test_02_now_is_one_instant_in_two_clocks():
    now_utc, now_ist = utc_now(), ist_now()
    assert now_utc.utcoffset() == timedelta(0) and now_ist.utcoffset() == timedelta(hours=5, minutes=30)
    assert abs((now_ist - now_utc).total_seconds()) < 5
    assert utc_now_naive().tzinfo is None
    assert abs((utc_now_naive() - now_utc.replace(tzinfo=None)).total_seconds()) < 5


def test_03_today_is_the_india_day_not_the_servers(monkeypatch):
    FrozenClock(monkeypatch, at(2026, 12, 23, 19, 0))      # 24 Dec 00:30 IST; 23 Dec in UTC and New York
    assert ist_today() == date(2026, 12, 24)
    FrozenClock(monkeypatch, at(2026, 12, 23, 18, 29, 59))
    assert ist_today() == date(2026, 12, 23)


def test_04_utc_and_india_time_convert_both_ways_without_loss():
    stored = datetime(2026, 12, 24, 2, 0, 45)              # naive UTC, as MySQL holds it
    local = to_ist(stored)
    assert (local.year, local.month, local.day, local.hour, local.minute, local.second) == (2026, 12, 24, 7, 30, 45)
    assert local.utcoffset() == timedelta(hours=5, minutes=30)
    assert to_naive_utc(local) == stored
    assert as_utc(stored) == at(2026, 12, 24, 2, 0, 45)
    assert to_ist(at(2026, 12, 24, 2, 0, 45)) == local
    # No double conversion: a value already on India's clock is not shifted again.
    assert to_ist(local) == local and to_ist(to_ist(local)).hour == 7


# ── 5-8: parsing ─────────────────────────────────────────────────────────────

def test_05_aware_timestamps_keep_their_instant():
    expected = at(2026, 12, 24, 2, 0, 45)
    for text in ("2026-12-24T02:00:45Z", "2026-12-24T02:00:45+00:00", "2026-12-24T07:30:45+05:30",
                 "2026-12-23T21:00:45-05:00", "2026-12-24T06:00:45+04:00", "2026-12-24 07:30:45+05:30"):
        assert parse_instant(text) == expected, text
        assert parse_instant(text, naive="ist") == expected, text     # an offset always wins


def test_06_a_value_without_an_offset_means_what_the_caller_says_it_means():
    assert parse_instant("2026-12-24T02:00:45") == at(2026, 12, 24, 2, 0, 45)                 # a machine's: UTC
    assert parse_instant("2026-12-24T07:30:45", naive="ist") == at(2026, 12, 24, 2, 0, 45)    # a person's: India
    assert parse_instant("2026-12-24T02:00:45.123456+00:00Z") == at(2026, 12, 24, 2, 0, 45, 123456)
    with pytest.raises(ValueError):
        parse_instant("24-12-2026 07:30")
    with pytest.raises(ValueError):
        parse_instant("")


def test_07_a_body_date_time_is_converted_never_cut():
    """The driver writes digits and ignores the offset: 16:00+05:30 must
    reach a UTC column as 10:30, not as 16:00."""
    typed = datetime(2026, 12, 24, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert normalize_body_instant(typed) == datetime(2026, 12, 24, 10, 30)
    assert normalize_body_instant(datetime(2026, 12, 24, 16, 0, tzinfo=ZoneInfo("America/New_York"))) == \
        datetime(2026, 12, 24, 21, 0)
    assert normalize_body_instant(datetime(2026, 12, 24, 16, 0)) == datetime(2026, 12, 24, 16, 0)
    assert normalize_body_instant(datetime(2026, 12, 24, 16, 0), naive="ist") == datetime(2026, 12, 24, 10, 30)
    assert normalize_body_instant(None) is None


def test_08_epoch_values_are_never_shifted():
    moment = at(2026, 12, 24, 2, 0, 45)
    assert epoch_seconds(moment.timestamp()) == moment.timestamp()
    assert epoch_seconds(str(moment.timestamp())) == moment.timestamp()
    assert epoch_seconds("2026-12-24T02:00:45Z") == moment.timestamp()
    assert epoch_seconds("2026-12-24T07:30:45") == moment.timestamp()        # no offset: India time
    assert epoch_seconds(None) is None and epoch_seconds("soon") is None
    assert to_ist(moment).timestamp() == moment.timestamp()                  # an instant has one epoch value


# ── 9-12: text for people ────────────────────────────────────────────────────

def test_09_the_default_format():
    assert format_ist(datetime(2026, 12, 24, 2, 0, 45)) == "24-12-2026 07:30:45 AM IST"
    assert format_ist(at(2026, 12, 24, 2, 0, 45)) == "24-12-2026 07:30:45 AM IST"
    assert format_ist(datetime(2026, 12, 24, 7, 30, 45, tzinfo=IST)) == "24-12-2026 07:30:45 AM IST"
    assert format_ist_date(datetime(2026, 12, 24, 2, 0, 45)) == "24-12-2026"
    assert format_ist_time(datetime(2026, 12, 24, 2, 0, 45)) == "07:30:45 AM IST"


def test_10_the_shorter_forms_are_still_india_time():
    stored = datetime(2026, 12, 24, 12, 45, 9)
    assert format_ist(stored, seconds=False) == "24-12-2026 06:15 PM IST"
    assert format_ist(stored, label=False) == "24-12-2026 06:15:09 PM"
    assert format_ist_time(stored, seconds=False, label=False) == "06:15 PM"
    assert format_ist(None) == "" and format_ist(None, empty="—") == "—"
    assert format_ist_date(date(2026, 12, 24)) == "24-12-2026"      # a calendar day is printed as it is


def test_11_noon_and_midnight_on_the_twelve_hour_clock():
    assert format_ist_time(datetime(2026, 12, 23, 18, 30, 0)) == "12:00:00 AM IST"
    assert format_ist_time(datetime(2026, 12, 24, 6, 30, 0)) == "12:00:00 PM IST"
    assert format_ist_time(datetime(2026, 12, 24, 7, 30, 0)) == "01:00:00 PM IST"


def test_12_machine_readable_forms_carry_an_explicit_zone():
    stored = datetime(2026, 12, 24, 2, 0, 45)
    assert iso_utc(stored) == "2026-12-24T02:00:45Z"
    assert iso_utc(datetime(2026, 12, 24, 7, 30, 45, tzinfo=IST)) == "2026-12-24T02:00:45Z"
    assert iso_ist(stored) == "2026-12-24T07:30:45+05:30"
    assert iso_utc(None) is None and iso_ist(None) is None
    assert parse_instant(iso_utc(stored)) == parse_instant(iso_ist(stored))


# ── 13-18: calendar days ─────────────────────────────────────────────────────

def test_13_the_reference_day_of_the_requirement():
    start, end = ist_day_bounds(date(2026, 12, 24))
    assert (start, end) == (datetime(2026, 12, 23, 18, 30), datetime(2026, 12, 24, 18, 30))
    assert ist_day_bounds_aware(date(2026, 12, 24)) == (at(2026, 12, 23, 18, 30), at(2026, 12, 24, 18, 30))


def test_14_the_end_of_a_day_is_exclusive():
    start, end = ist_day_bounds(date(2026, 12, 24))
    inside = [datetime(2026, 12, 23, 18, 30, 0), datetime(2026, 12, 24, 18, 29, 59, 999999)]
    outside = [datetime(2026, 12, 23, 18, 29, 59, 999999), datetime(2026, 12, 24, 18, 30, 0)]
    assert all(start <= moment < end for moment in inside)
    assert not any(start <= moment < end for moment in outside)
    # Consecutive days share no instant and leave no gap.
    assert ist_day_bounds(date(2026, 12, 25))[0] == end


def test_15_an_instant_belongs_to_exactly_one_india_day():
    assert ist_day(datetime(2026, 12, 23, 18, 29, 59)) == date(2026, 12, 23)
    assert ist_day(datetime(2026, 12, 23, 18, 30, 0)) == date(2026, 12, 24)
    assert ist_day(at(2026, 12, 24, 18, 29, 59)) == date(2026, 12, 24)
    assert ist_day(datetime(2026, 12, 24, 23, 0, tzinfo=ZoneInfo("America/New_York"))) == date(2026, 12, 25)
    for hour in range(24):                                   # agrees with the bounds, all day long
        moment = datetime(2026, 12, 24, hour, 15)
        start, end = ist_day_bounds(ist_day(moment))
        assert start <= moment < end


def test_16_ranges_cover_whole_days_across_month_year_and_leap_day():
    assert ist_day_bounds(date(2026, 12, 31), date(2027, 1, 1)) == (
        datetime(2026, 12, 30, 18, 30), datetime(2027, 1, 1, 18, 30))
    assert ist_day_bounds(date(2028, 2, 28), date(2028, 2, 29)) == (
        datetime(2028, 2, 27, 18, 30), datetime(2028, 2, 29, 18, 30))
    start, end = ist_day_bounds(date(2026, 3, 1), date(2026, 3, 31))
    assert end - start == timedelta(days=31)                 # India has no daylight saving: every day is 24 h


def test_17_named_ranges_are_india_days():
    today = date(2026, 12, 24)                               # a Thursday
    assert named_range("today", today=today) == (today, today)
    assert named_range("yesterday", today=today) == (date(2026, 12, 23), date(2026, 12, 23))
    assert named_range("this_week", today=today) == (date(2026, 12, 21), today)           # from Monday
    assert named_range("last_7_days", today=today) == (date(2026, 12, 18), today)
    assert named_range("last_30_days", today=today) == (date(2026, 11, 25), today)
    assert named_range("this_month", today=today) == (date(2026, 12, 1), today)
    assert named_range("last_month", today=today) == (date(2026, 11, 1), date(2026, 11, 30))
    assert named_range("last_month", today=date(2027, 1, 5)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert named_range("this_week", today=date(2026, 12, 21)) == (date(2026, 12, 21), date(2026, 12, 21))
    assert last_days(1, today=today) == (today, today) and last_days(7, today=today) == (date(2026, 12, 18), today)
    with pytest.raises(ValueError):
        named_range("fortnight")


def test_18_named_ranges_read_todays_india_day_from_the_clock(monkeypatch):
    FrozenClock(monkeypatch, at(2026, 12, 31, 18, 45))       # 1 Jan 2027, 00:15 IST
    assert named_range("today") == (date(2027, 1, 1), date(2027, 1, 1))
    assert named_range("yesterday") == (date(2026, 12, 31), date(2026, 12, 31))
    assert named_range("this_month") == (date(2027, 1, 1), date(2027, 1, 1))
    assert last_days(30)[1] == date(2027, 1, 1)
    assert ist_file_stamp() == "2027-01-01"


# ── 19-21: schedules and typed times ─────────────────────────────────────────

def test_19_a_schedule_is_india_time_unless_it_names_a_zone():
    assert schedule_instant(date(2026, 12, 24), clock(10, 0)) == at(2026, 12, 24, 4, 30)
    assert schedule_instant(date(2026, 12, 24), clock(0, 15)) == at(2026, 12, 23, 18, 45)
    assert schedule_instant(date(2026, 12, 24), clock(10, 0), zone=ZoneInfo("Asia/Dubai")) == at(2026, 12, 24, 6, 0)


def test_20_a_time_a_person_typed_is_india_time():
    assert from_ist_wall_clock(datetime(2026, 12, 24, 16, 0)).astimezone(UTC) == at(2026, 12, 24, 10, 30)
    aware = datetime(2026, 12, 24, 16, 0, tzinfo=ZoneInfo("Asia/Dubai"))
    assert from_ist_wall_clock(aware) is aware


def test_21_an_unset_or_unknown_zone_is_india_time_and_a_chosen_one_is_kept():
    for name in (None, "", "   ", "Mars/Olympus", "../../etc/passwd", "UTC\x00"):
        assert zone_or_ist(name).key == "Asia/Kolkata", name
    assert zone_or_ist("America/New_York").key == "America/New_York"
    assert zone_or_ist("UTC").key == "UTC"
    assert ist.is_zone_name("Asia/Kolkata") and not ist.is_zone_name("Mars/Olympus") and not ist.is_zone_name("")


# ── 22-24: the bot's sense of today ──────────────────────────────────────────

def test_22_the_bots_clock_defaults_to_india_time():
    from shared.bot_config import ResolvedBotConfig
    from shared.orchestration.time_context import resolve_zone, time_context_section

    assert ResolvedBotConfig.__dataclass_fields__["timezone"].default == "Asia/Kolkata"
    assert resolve_zone(None).key == "Asia/Kolkata"
    section = time_context_section(None, now=at(2026, 12, 23, 19, 0))
    assert "Today's date is 2026-12-24." in section and "Thursday" in section and "12:30 AM" in section


def test_23_relative_days_on_a_call_are_counted_from_the_india_day():
    """"kal" said at 00:30 IST on the 24th is the 25th (the UTC date is still the 23rd)."""
    from shared.orchestration import visit_datetime
    from shared.post_call.dates import resolve_relative_date

    assert visit_datetime.DEFAULT_TIMEZONE == "Asia/Kolkata"
    spoken_at = to_ist(at(2026, 12, 23, 19, 0))
    assert resolve_relative_date("tomorrow", reference=spoken_at) == date(2026, 12, 25)
    assert resolve_relative_date("kal", reference=spoken_at) == date(2026, 12, 25)
    assert resolve_relative_date("parso", reference=spoken_at) == date(2026, 12, 26)
    assert resolve_relative_date("today", reference=spoken_at) == date(2026, 12, 24)
    assert visit_datetime.parse_day("kal", spoken_at.date()).value == date(2026, 12, 25)
    assert visit_datetime.parse_day("parso", spoken_at.date()).value == date(2026, 12, 26)
    assert visit_datetime.parse_day("aaj", spoken_at.date()).value == date(2026, 12, 24)


def test_24_post_call_analysis_dates_the_call_on_the_india_day():
    from shared.orchestration.goal_engine import BotGoalPolicy
    from shared.post_call.analyzer import _build_system, _local_reference

    policy = BotGoalPolicy()
    reference = _local_reference(policy, at(2026, 12, 23, 19, 0))
    assert reference.date() == date(2026, 12, 24) and reference.utcoffset() == timedelta(hours=5, minutes=30)
    assert _local_reference(policy, datetime(2026, 12, 23, 19, 0)).date() == date(2026, 12, 24)   # naive = UTC
    assert "The call happened on 2026-12-24 (Thursday)" in _build_system(policy, reference=at(2026, 12, 23, 19, 0))


# ── 25-27: overdue days, follow-ups, logs ────────────────────────────────────

def test_25_days_overdue_count_india_days(monkeypatch):
    from shared import runtime_context

    monkeypatch.setattr(runtime_context, "ist_today", lambda: date(2026, 12, 25))   # 25 Dec 01:00 IST
    assert runtime_context._days_overdue_from("2026-12-24") == 1       # the UTC date is still the 24th: was 0
    assert runtime_context._days_overdue_from("2026-12-25") == 0
    assert runtime_context._days_overdue_from("2026-12-20T00:00:00Z") == 5
    assert runtime_context._days_overdue_from("not a date") is None


def test_26_a_follow_up_is_at_ten_in_the_morning_in_india_and_overdue_by_india_days():
    from shared.post_call.nba import _commitment_follow_up
    from shared.post_call.schema import PostCallAnalysis

    analysis = PostCallAnalysis.model_validate({"customer_commitments": [
        {"description": "pay", "due_date": "2026-12-24", "status": "promised"}]})
    _, recommended, overdue = _commitment_follow_up(analysis, at(2026, 12, 23, 12, 0))
    assert recommended == at(2026, 12, 24, 4, 30) and not overdue             # 10:00 AM IST
    # 19:00 UTC on the 24th is the 25th in India: a promise for the 24th is overdue.
    _, _, overdue = _commitment_follow_up(analysis, at(2026, 12, 24, 19, 0))
    assert overdue
    _, _, overdue = _commitment_follow_up(analysis, at(2026, 12, 24, 18, 0))  # still the 24th in India
    assert not overdue


def test_27_log_lines_carry_india_time_and_the_epoch_is_untouched():
    ist.pin_log_clock_to_ist()
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "message", None, None)
    record.created = at(2026, 12, 24, 2, 0, 45).timestamp()
    record.msecs = 123
    line = logging.Formatter("%(asctime)s %(message)s").format(record)
    assert line == "2026-12-24 07:30:45,123 message"
    assert record.created == at(2026, 12, 24, 2, 0, 45).timestamp()           # tracing keeps the epoch value
    assert ist.ist_log_stamp(at(2026, 12, 23, 18, 30, 0, 250000)) == "2026-12-24 00:00:00.250"


# ── a tenant's zone: the old column default is not a choice ──────────────────

def test_the_old_default_zone_of_a_tenant_reads_as_india_time():
    from shared.ist import CHOSEN_UTC_ZONE, chosen_zone_name, tenant_zone_name

    # tenant_settings.timezone was created with the default "UTC".
    assert tenant_zone_name("UTC") == "Asia/Kolkata"
    assert tenant_zone_name(None) == tenant_zone_name("") == tenant_zone_name("  ") == "Asia/Kolkata"
    # A zone somebody chose is kept, UTC included.
    for chosen in ("Asia/Kolkata", "America/New_York", "Asia/Dubai", CHOSEN_UTC_ZONE):
        assert tenant_zone_name(chosen) == chosen
    # "UTC" asked for by name is stored under the name that is not the old default …
    assert chosen_zone_name("UTC") == CHOSEN_UTC_ZONE == "Etc/UTC"
    assert chosen_zone_name("Asia/Dubai") == "Asia/Dubai"
    # … and that name is the same clock.
    moment = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
    assert moment.astimezone(ZoneInfo(CHOSEN_UTC_ZONE)).utcoffset() == timedelta(0)


def test_a_bot_of_a_tenant_on_the_old_default_hears_the_india_date():
    from shared.ist import tenant_zone_name
    from shared.orchestration.time_context import time_context_section

    # 23 Dec 20:00 UTC is already 24 Dec 01:30 in India.
    late_evening_utc = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)
    section = time_context_section(tenant_zone_name("UTC"), now=late_evening_utc)
    assert "Today's date is 2026-12-24." in section and "Asia/Kolkata" in section
    chosen = time_context_section(tenant_zone_name("Etc/UTC"), now=late_evening_utc)
    assert "Today's date is 2026-12-23." in chosen
