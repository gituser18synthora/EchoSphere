"""After a password change the session that made it stays signed in.

The stored change time is compared with the time a token was issued
(backend.core.deps). The column keeps whole seconds and MySQL rounds a
fraction, so the stored time must never be later than a token issued in the
same request.
"""

from datetime import datetime, timedelta, timezone

import pytest

from backend.routers import users


def _mysql_whole_seconds(value: datetime) -> datetime:
    """What a DATETIME column with no fraction keeps: rounded, not cut."""
    return (value + timedelta(microseconds=500_000)).replace(microsecond=0)


@pytest.mark.parametrize("fraction", [0, 1, 499_999, 500_000, 700_000, 999_999])
def test_the_stored_change_time_is_never_later_than_the_token_issued_after_it(monkeypatch, fraction):
    changed_at = datetime(2026, 12, 24, 6, 31, 50, fraction, tzinfo=timezone.utc)
    monkeypatch.setattr(users, "utc_now_naive", lambda: changed_at.replace(tzinfo=None))

    stored = _mysql_whole_seconds(users._password_change_instant())
    token_issued = changed_at + timedelta(milliseconds=10)             # the same request, a moment later

    # backend.core.deps: a token is refused when it was issued before the change.
    assert not token_issued.timestamp() < stored.replace(tzinfo=timezone.utc).timestamp()
    # A session from before the change is still refused.
    earlier = changed_at - timedelta(seconds=60)
    assert earlier.timestamp() < stored.replace(tzinfo=timezone.utc).timestamp()


def test_the_rounding_this_guards_against():
    # 06:31:50.7 kept with its fraction is stored by MySQL as 06:31:51.
    with_fraction = datetime(2026, 12, 24, 6, 31, 50, 700_000)
    assert _mysql_whole_seconds(with_fraction) == datetime(2026, 12, 24, 6, 31, 51)
