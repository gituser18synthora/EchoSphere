"""``created_at`` / ``updated_at`` are filled by MySQL's own clock.

Read on LOCAL, DEMO and PRODUCTION on 2026-12-24: that clock is India time on
all three (``created_at`` runs 330 minutes ahead of the Python-written,
UTC ``started_at`` of the same row). The API labelled those values "Z", so
every created/updated time was shown five and a half hours late. The stored
values are not touched; the column type states what they mean.
"""

import time
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import mysql, sqlite
from sqlalchemy.orm import Session

from backend.serializers import iso
from shared.db.types import MYSQL_SESSION_TIME_ZONE, DbClockDateTime, db_clock_as_utc
from shared.ist import format_ist
from shared.models import PlatformAlert
from shared.models.base import TimestampMixin

MYSQL = mysql.dialect()
SQLITE = sqlite.dialect()
TYPE = DbClockDateTime()


@pytest.fixture(autouse=True, params=["UTC", "Asia/Kolkata", "America/New_York", "Asia/Dubai"])
def server_zone(request, monkeypatch):
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_every_mixin_table_uses_the_type():
    for column in (TimestampMixin.created_at, TimestampMixin.updated_at):
        assert isinstance(column.column.type, DbClockDateTime)
    assert isinstance(PlatformAlert.__table__.c.created_at.type, DbClockDateTime)
    # The DDL is unchanged: still a plain DATETIME filled by NOW().
    assert isinstance(PlatformAlert.__table__.c.created_at.type.impl, sa.DateTime)
    assert not PlatformAlert.__table__.c.created_at.type.impl.timezone


def test_a_stored_india_wall_clock_value_is_read_as_utc():
    stored = datetime(2026, 12, 24, 7, 30, 45)                  # what NOW() wrote at 02:00:45 UTC
    read = TYPE.process_result_value(stored, MYSQL)
    assert read == datetime(2026, 12, 24, 2, 0, 45) and read.tzinfo is None
    # What the API sends and what a person reads:
    assert iso(read) == "2026-12-24T02:00:45Z"
    assert format_ist(read) == "24-12-2026 07:30:45 AM IST"     # the wall clock that was stored
    assert TYPE.process_result_value(None, MYSQL) is None


def test_before_this_type_the_same_row_was_shown_five_and_a_half_hours_late():
    stored = datetime(2026, 12, 24, 7, 30, 45)
    assert format_ist(datetime.fromisoformat(iso(stored).replace("Z", "+00:00"))) == "24-12-2026 01:00:45 PM IST"


def test_a_bound_is_converted_for_the_column_and_back_without_loss():
    bound = datetime(2026, 12, 23, 18, 30, 0)                   # naive UTC: start of 24 Dec in India
    assert TYPE.process_bind_param(bound, MYSQL) == datetime(2026, 12, 24, 0, 0, 0)
    aware = datetime(2026, 12, 23, 18, 30, 0, tzinfo=timezone.utc)
    assert TYPE.process_bind_param(aware, MYSQL) == datetime(2026, 12, 24, 0, 0, 0)
    india = datetime(2026, 12, 24, 0, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert TYPE.process_bind_param(india, MYSQL) == datetime(2026, 12, 24, 0, 0, 0)
    for hour in range(24):
        value = datetime(2026, 12, 31, hour, 59, 59)
        assert TYPE.process_result_value(TYPE.process_bind_param(value, MYSQL), MYSQL) == value
    assert TYPE.process_bind_param(None, MYSQL) is None


def test_other_databases_already_keep_utc_and_pass_through():
    value = datetime(2026, 12, 24, 2, 0, 45)
    assert TYPE.process_result_value(value, SQLITE) == value
    assert TYPE.process_bind_param(value, SQLITE) == value


def test_sql_that_mixes_the_column_with_a_utc_one_converts_it_first():
    expression = sa.func.coalesce(PlatformAlert.occurred_at, db_clock_as_utc(PlatformAlert.created_at))
    assert "platform_alerts.created_at - INTERVAL 330 MINUTE" in str(expression.compile(dialect=MYSQL))
    assert "INTERVAL" not in str(expression.compile(dialect=SQLITE))


def test_a_comparison_binds_through_the_type():
    statement = sa.select(PlatformAlert.id).where(PlatformAlert.created_at >= datetime(2026, 12, 23, 18, 30))
    compiled = statement.compile(dialect=MYSQL)
    processor = compiled.binds["created_at_1"].type.dialect_impl(MYSQL).bind_processor(MYSQL)
    assert processor(datetime(2026, 12, 23, 18, 30)) == datetime(2026, 12, 24, 0, 0)


def test_the_session_clock_is_pinned_for_mysql_drivers_only():
    from shared.db.types import _pin_mysql_session_clock

    assert MYSQL_SESSION_TIME_ZONE == "+05:30"
    statements = []

    class _Cursor:
        def execute(self, statement):
            statements.append(statement)

        def close(self):
            statements.append("closed")

    Connection = type("Connection", (), {"cursor": lambda self: _Cursor()})
    Connection.__module__ = "pymysql.connections"
    _pin_mysql_session_clock(Connection(), None)
    assert statements == ["SET time_zone = '+05:30'", "closed"]

    statements.clear()
    Connection.__module__ = "sqlite3"
    _pin_mysql_session_clock(Connection(), None)
    assert statements == []


def test_a_round_trip_through_a_real_engine():
    """On the in-memory database the clock function is UTC already."""
    engine = sa.create_engine("sqlite://")
    PlatformAlert.__table__.create(engine)
    with Session(engine) as db:
        db.add(PlatformAlert(id="a1", title="t"))
        db.commit()
        row = db.get(PlatformAlert, "a1")
        assert abs((row.created_at - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds()) < 5
        found = db.scalars(sa.select(PlatformAlert.id).where(
            PlatformAlert.created_at >= row.created_at - timedelta(seconds=1))).all()
        assert found == ["a1"]
