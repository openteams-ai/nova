"""The clock the tests read (tests/conftest.py): one clock, ``clock.real``, which a test can stop. A result that compares two
dates must not depend on the day or the time it runs."""
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from nova import clock

HALIFAX = ZoneInfo("America/Halifax")


def _just_before_midnight():
    """A clock that reads one second before the organization's midnight (04:00 UTC) and then a minute later at each read:
    what a clock that crosses midnight between two reads of a test does, every time."""
    reads = []

    def read():
        reads.append(1)
        return datetime(2026, 12, 9, 3, 59, 59, tzinfo=timezone.utc) + timedelta(minutes=len(reads) - 1)
    return read


def test_a_clock_that_runs_across_the_organizations_midnight_gives_two_dates(hub, monkeypatch):
    """The bad case a test must be protected from: a clock one second before midnight, and a test that reads the
    organization's date twice. Without ``frozen_clock`` the two reads are on either side of it."""
    monkeypatch.setattr(clock, "real", _just_before_midnight())
    first = hub.engine.now().date()
    assert hub.engine.now().date() == first + timedelta(days=1)


def test_a_frozen_clock_stands_at_mid_day_whatever_the_clock_it_replaces_was_doing(hub, frozen_clock):
    """With ``frozen_clock`` no time passes, so two reads are the same date however long the test takes, and it is
    mid-day in the organization, hours from either midnight."""
    first, at = hub.engine.now(), clock.real()
    time.sleep(0.05)
    assert clock.real() == at == frozen_clock and hub.engine.now() == first
    assert first.hour == 13 and first.date() == frozen_clock.astimezone(HALIFAX).date()
    assert hub.engine.instant() == frozen_clock and clock.instant() == frozen_clock
    assert hub.engine.utc(hub.engine.now())[:10] == frozen_clock.date().isoformat()


def test_back_dating_counts_from_the_test_clock(hub, frozen_clock):
    """``clock.back_dated`` (what a setup dates its history with) counts back from the test clock, not from the day the
    suite runs, so data built on any day has the same dates."""
    then = frozen_clock - timedelta(days=3, hours=4)
    day = then.astimezone(HALIFAX)
    with clock.back_dated(then):
        assert clock.instant() == then
        assert clock.instant().astimezone(HALIFAX).strftime("%Y-%m-%d %H:%M") == day.strftime("%Y-%m-%d %H:%M")
