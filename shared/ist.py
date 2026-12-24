"""India time: the platform's business and display time zone.

Every date and time a person reads, every calendar day a report or a filter
means, every schedule and every relative day a bot resolves ("today",
"tomorrow", "kal") is India time (``Asia/Kolkata``, UTC+05:30) unless a
tenant, policy or workflow names another zone. This holds on LOCAL, DEMO and
PRODUCTION alike: nothing here reads the server's, the process's or the
database's clock zone (``TZ``, ``time.localtime``, ``date.today``).

What does NOT change, and must not be routed through the formatters here:
instants are stored and exchanged as UTC (naive UTC in MySQL and Mongo, ISO
with an offset on the wire), and epoch values, durations, token expiries,
latency clocks and protocol timestamps stay what they are.

Rules for callers
-----------------
* Storage: write ``utc_now_naive()`` / ``to_naive_utc(value)``; never
  ``datetime.now()`` or ``date.today()``.
* A naive datetime read from storage is UTC: ``as_utc`` says so.
* A naive date-time a PERSON typed ("call me at 16:00") is India time:
  ``from_ist_wall_clock``.
* A calendar day is an India day: ``ist_today``, ``ist_day``,
  ``ist_day_bounds`` (``[start, end)``, the end is exclusive).
* Text for people: ``format_ist`` → ``24-12-2026 07:30:45 AM IST``.

The one exception inside the database is recorded in ``shared.db.types``:
columns MySQL fills with ``NOW()`` hold India wall-clock time.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

IST_NAME = "Asia/Kolkata"
IST = ZoneInfo(IST_NAME)
IST_LABEL = "IST"
#: India time has had no daylight saving since 1945: the offset is constant.
IST_OFFSET = timedelta(hours=5, minutes=30)
UTC = timezone.utc

#: ``DD-MM-YYYY`` and ``hh:mm:ss AM/PM``: the default forms shown to people.
DATE_FORMAT = "%d-%m-%Y"
TIME_FORMAT = "%I:%M:%S %p"
SHORT_TIME_FORMAT = "%I:%M %p"
#: The matching spreadsheet number formats (the header carries "IST").
EXCEL_DATETIME_FORMAT = "dd-mm-yyyy hh:mm:ss AM/PM"
EXCEL_DATE_FORMAT = "dd-mm-yyyy"


# ── now ──────────────────────────────────────────────────────────────────────

def utc_now() -> datetime:
    """The current instant, aware, in UTC."""
    return datetime.now(UTC)


def utc_now_naive() -> datetime:
    """The current instant as the naive-UTC value MySQL and Mongo store."""
    return datetime.now(UTC).replace(tzinfo=None)


def ist_now() -> datetime:
    """The current instant, aware, on India's wall clock."""
    return datetime.now(UTC).astimezone(IST)


def ist_today() -> date:
    """Today's calendar day in India (not the server's ``date.today()``)."""
    return ist_now().date()


# ── conversion ───────────────────────────────────────────────────────────────

def as_utc(value: datetime) -> datetime:
    """An aware UTC datetime; a naive value is UTC (the storage rule)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def to_naive_utc(value: datetime) -> datetime:
    """The value to store: naive UTC. An offset is converted, never dropped."""
    return as_utc(value).replace(tzinfo=None)


def to_ist(value: datetime) -> datetime:
    """The same instant on India's wall clock; a naive value is UTC."""
    return as_utc(value).astimezone(IST)


def from_ist_wall_clock(value: datetime) -> datetime:
    """A wall-clock time a person gave, as an aware instant.

    A naive value is India time (people here say "4 pm" and mean 4 pm in
    India); a value that carries its own offset keeps its meaning.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value


def ist_day(value: datetime) -> date:
    """The India calendar day an instant falls on; a naive value is UTC."""
    return to_ist(value).date()


# ── parsing ──────────────────────────────────────────────────────────────────

def parse_instant(text: str, *, naive: str = "utc") -> datetime:
    """An ISO-8601 date-time as an aware UTC instant.

    ``naive`` says what a value without an offset means: ``"utc"`` for a
    machine's timestamp (the API's and storage's rule), ``"ist"`` for a time
    a person typed. Raises ``ValueError`` for anything that is not a
    date-time.
    """
    if naive not in ("utc", "ist"):
        raise ValueError("naive must be 'utc' or 'ist'")
    raw = (text or "").strip()
    # Python learned to read a trailing Z in 3.11; two endpoints used to
    # write "+00:00Z". Both are read as what they meant.
    if raw[-1:] in ("Z", "z"):
        raw = raw[:-1] if _has_offset(raw[:-1]) else raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST if naive == "ist" else UTC)
    return parsed.astimezone(UTC)


def epoch_seconds(value) -> float | None:
    """A moment given as epoch seconds or as ISO-8601 → epoch seconds.

    For values a tool or an integration hands over (an expiry, a deadline).
    An ISO value without an offset is India time; before 2026-12-24 it was
    the server's own zone, which was India time on every server and nowhere
    promised. ``None`` and anything unreadable give ``None``.
    """
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return parse_instant(str(value), naive="ist").timestamp()
    except ValueError:
        return None


def _has_offset(text: str) -> bool:
    tail = text[-6:]
    return len(tail) == 6 and tail[0] in "+-" and tail[3] == ":" and (tail[1:3] + tail[4:]).isdigit()


def normalize_body_instant(value: datetime | None, *, naive: str = "utc") -> datetime | None:
    """A date-time from a request body as the naive-UTC value to store.

    The driver writes a datetime's digits and ignores its offset, so a value
    such as ``16:00+05:30`` must be converted before it reaches a column that
    everything reads as UTC.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST if naive == "ist" else UTC)
    return value.astimezone(UTC).replace(tzinfo=None)


# ── calendar days ────────────────────────────────────────────────────────────

def ist_day_start(day: date) -> datetime:
    """The first instant of an India day, aware, in UTC."""
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


def ist_day_bounds(first: date, last: date | None = None) -> tuple[datetime, datetime]:
    """Naive-UTC ``[start, end)`` covering India days ``first``..``last``.

    Both days are included; ``end`` is the first instant of the day after
    ``last`` and is EXCLUSIVE: 24 Dec 2026 is ``2026-12-23 18:30:00`` up to,
    not including, ``2026-12-24 18:30:00``.
    """
    last = first if last is None else last
    start = ist_day_start(first).replace(tzinfo=None)
    end = ist_day_start(last + timedelta(days=1)).replace(tzinfo=None)
    return start, end


def ist_day_bounds_aware(first: date, last: date | None = None) -> tuple[datetime, datetime]:
    """The same ``[start, end)`` as aware UTC instants (for timestamptz)."""
    start, end = ist_day_bounds(first, last)
    return start.replace(tzinfo=UTC), end.replace(tzinfo=UTC)


RANGE_NAMES = ("today", "yesterday", "this_week", "last_7_days", "this_month", "last_30_days", "last_month")


def named_range(name: str, *, today: date | None = None) -> tuple[date, date]:
    """Inclusive India days ``(first, last)`` for a named range.

    The week starts on Monday. ``today`` exists for tests.
    """
    today = today or ist_today()
    if name == "today":
        return today, today
    if name == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if name == "this_week":
        return today - timedelta(days=today.weekday()), today
    if name == "last_7_days":
        return today - timedelta(days=6), today
    if name == "last_30_days":
        return today - timedelta(days=29), today
    if name == "this_month":
        return today.replace(day=1), today
    if name == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    raise ValueError(f"unknown range {name!r}; use one of {', '.join(RANGE_NAMES)}")


def last_days(days: int, *, today: date | None = None) -> tuple[date, date]:
    """Inclusive India days for "the last N days including today"."""
    today = today or ist_today()
    return today - timedelta(days=max(1, days) - 1), today


# ── schedules ────────────────────────────────────────────────────────────────

def schedule_instant(day: date, clock: time, *, zone: ZoneInfo | None = None) -> datetime:
    """The UTC instant of a wall-clock time on a day, India time by default.

    ``schedule_instant(date(2026, 12, 24), time(10, 0))`` is 04:30 UTC.
    """
    return datetime.combine(day, clock.replace(tzinfo=None), tzinfo=zone or IST).astimezone(UTC)


def zone_or_ist(name: str | None) -> ZoneInfo:
    """A named IANA zone; India time when unset or unknown.

    A typo in a tenant's or a policy's zone must not stop a call, and must
    not silently move its clock to UTC either.
    """
    if not name or not str(name).strip():
        return IST
    try:
        return ZoneInfo(str(name).strip())
    except Exception:  # noqa: BLE001 — ZoneInfoNotFoundError, ValueError, OSError
        return IST


# ``tenant_settings.timezone`` was created with the default ``"UTC"``; no
# tenant chose it. That exact stored value therefore means "the platform's
# zone". A tenant that does want UTC is stored as ``Etc/UTC`` (the same clock
# under its other IANA name), which is what the settings API writes when a
# request asks for UTC.
LEGACY_DEFAULT_ZONE = "UTC"
CHOSEN_UTC_ZONE = "Etc/UTC"


def tenant_zone_name(stored: str | None) -> str:
    """The zone a tenant works in, from what its settings row holds."""
    cleaned = str(stored or "").strip()
    if not cleaned or cleaned == LEGACY_DEFAULT_ZONE:
        return IST_NAME
    return cleaned


def chosen_zone_name(requested: str) -> str:
    """The value to store for a zone a person asked for by name."""
    cleaned = str(requested or "").strip()
    return CHOSEN_UTC_ZONE if cleaned == LEGACY_DEFAULT_ZONE else cleaned


def is_zone_name(name: str | None) -> bool:
    """Whether ``name`` is a time zone this system knows."""
    if not name or not str(name).strip():
        return False
    try:
        ZoneInfo(str(name).strip())
    except Exception:  # noqa: BLE001
        return False
    return True


# ── text for people ──────────────────────────────────────────────────────────

def format_ist(
    value: datetime | None,
    *,
    seconds: bool = True,
    label: bool = True,
    empty: str = "",
) -> str:
    """``24-12-2026 07:30:45 AM IST``; a naive value is UTC.

    ``seconds=False`` and ``label=False`` give the shorter forms for places
    with no room; both are still India time.
    """
    if value is None:
        return empty
    local = to_ist(value)
    text = local.strftime(f"{DATE_FORMAT} {TIME_FORMAT if seconds else SHORT_TIME_FORMAT}")
    return f"{text} {IST_LABEL}" if label else text


def format_ist_date(value: datetime | date | None, *, empty: str = "") -> str:
    """``24-12-2026``. A datetime gives its India day; a date is printed as it is."""
    if value is None:
        return empty
    if isinstance(value, datetime):
        value = ist_day(value)
    return value.strftime(DATE_FORMAT)


def format_ist_time(value: datetime | None, *, seconds: bool = True, label: bool = True, empty: str = "") -> str:
    """``07:30:45 AM IST``; a naive value is UTC."""
    if value is None:
        return empty
    text = to_ist(value).strftime(TIME_FORMAT if seconds else SHORT_TIME_FORMAT)
    return f"{text} {IST_LABEL}" if label else text


def ist_file_stamp(value: datetime | None = None) -> str:
    """The India day for a file name: ``2026-12-24`` (sorts by name)."""
    return ist_day(value or utc_now()).isoformat()


def iso_utc(value: datetime | None) -> str | None:
    """A machine-readable instant with an explicit zone: ``…Z``."""
    if value is None:
        return None
    return to_naive_utc(value).isoformat() + "Z"


def iso_ist(value: datetime | None) -> str | None:
    """A machine-readable instant on India's clock: ``…+05:30``."""
    if value is None:
        return None
    return to_ist(value).isoformat()


# ── logs ─────────────────────────────────────────────────────────────────────

def ist_log_time(seconds: float | None = None):
    """``logging.Formatter.converter``: log lines carry India's wall clock.

    Only the human-readable ``asctime`` changes; ``created`` (epoch) and any
    structured field stay what they are.
    """
    import time as _time

    at = datetime.fromtimestamp(_time.time() if seconds is None else seconds, UTC).astimezone(IST)
    return at.timetuple()


def pin_log_clock_to_ist() -> None:
    """Every log line of this process carries India's wall clock.

    The shape of the lines does not change (tools that read the journal keep
    working); what changes is that the clock no longer follows the server's
    own zone. Standard logging: every formatter. Loguru (pipecat's logger)
    is pinned where its sink is installed, see ``shared.logging_utils``.
    """
    import logging

    logging.Formatter.converter = staticmethod(ist_log_time)


def ist_log_stamp(value: datetime, *, pattern: str = "%Y-%m-%d %H:%M:%S") -> str:
    """A log-line time on India's clock, milliseconds included."""
    local = to_ist(value)
    return f"{local.strftime(pattern)}.{local.microsecond // 1000:03d}"
