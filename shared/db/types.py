"""Column types that record what a stored date-time means.

MySQL date-times are stored as naive UTC, written by Python, with one
exception: ``created_at`` and ``updated_at`` of ``TimestampMixin`` are filled
by MySQL itself (``NOW()``, on insert and on every update). ``NOW()`` is the
database session's wall clock, and on LOCAL, DEMO and PRODUCTION that clock is
India time (read on 2026-12-24: ``@@system_time_zone = IST`` on all three, and
``created_at`` is 330 minutes ahead of the Python-written ``started_at`` of
the same row). The API used to label those values "Z", so every "created" and
"updated" time was shown five and a half hours late.

The stored values are left exactly as they are. ``DbClockDateTime`` states
their meaning instead: India wall clock in the column, naive UTC in Python,
like every other date-time the code handles. The session clock is pinned to
+05:30 on every MySQL connection, so the meaning does not depend on how a
server happens to be configured.
"""

from datetime import datetime

from sqlalchemy import DateTime, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ColumnElement
from sqlalchemy.types import TypeDecorator

from shared.ist import IST_OFFSET, to_naive_utc

#: What ``NOW()`` means on every MySQL connection this code opens.
MYSQL_SESSION_TIME_ZONE = "+05:30"


class DbClockDateTime(TypeDecorator):
    """A DATETIME MySQL fills with ``NOW()``: India wall clock in the column,
    naive UTC in Python.

    India time has no daylight saving, so the conversion is exact both ways.
    On other databases (the in-memory ones tests use) the clock function
    already returns UTC and the value passes through unchanged.
    """

    impl = DateTime
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None or dialect.name != "mysql":
            return value
        return value - IST_OFFSET

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is not None:
            value = to_naive_utc(value)
        if dialect.name != "mysql":
            return value
        return value + IST_OFFSET


class db_clock_as_utc(ColumnElement):
    """A database-clock column as a UTC value INSIDE a SQL expression.

    Python never needs this (the column type converts what it reads and what
    it binds). It is for SQL that mixes such a column with a UTC one, for
    example ``COALESCE(occurred_at, created_at)`` in an ORDER BY.
    """

    inherit_cache = True
    type = DateTime()

    def __init__(self, column):
        self.column = column


@compiles(db_clock_as_utc)
def _db_clock_as_utc_default(element, compiler, **kw):
    return compiler.process(element.column, **kw)


@compiles(db_clock_as_utc, "mysql")
def _db_clock_as_utc_mysql(element, compiler, **kw):
    minutes = int(IST_OFFSET.total_seconds() // 60)
    return f"({compiler.process(element.column, **kw)} - INTERVAL {minutes} MINUTE)"


@event.listens_for(Engine, "connect")
def _pin_mysql_session_clock(dbapi_connection, _connection_record) -> None:
    """``NOW()`` is India time on every MySQL connection, on every server."""
    module = type(dbapi_connection).__module__ or ""
    if not module.startswith(("pymysql", "MySQLdb", "mysql.connector", "aiomysql", "asyncmy")):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(f"SET time_zone = '{MYSQL_SESSION_TIME_ZONE}'")
    finally:
        cursor.close()
