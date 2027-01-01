"""The clock the tests read (tests/conftest.py): one clock, ``clock.real``, which a test can stop. A result that compares two
dates must not depend on the day or the time it runs."""
import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import conftest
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


@pytest.mark.parametrize("on_disk", [False, True], ids=["in memory", "in the shared directory"])
def test_a_hub_kept_for_other_tests_is_dated_by_the_process_s_clock_though_its_first_test_stopped_it(on_disk, frozen_clock, monkeypatch, tmp_path):
    """Which test builds a shared hub is chance: the times in it are never ahead of the clock the next test reads. Undo: build it under the
    test's own clock (``_the_process_clock`` yields alone)."""
    monkeypatch.setattr(conftest, "_SNAPSHOTS", {})
    monkeypatch.setenv("NOVA_SNAPSHOTS", str(tmp_path)) if on_disk else monkeypatch.delenv("NOVA_SNAPSHOTS", raising=False)
    before = conftest._CLOCK.read()
    (_, built), made = conftest._shared("clock-of-a-kept-hub", lambda: ({}, clock.instant()))
    assert made and before <= built <= conftest._CLOCK.read()
    assert clock.real() == frozen_clock                         # and the test has its own again


def test_back_dating_counts_from_the_test_clock(hub, frozen_clock):
    """``clock.back_dated`` (what a setup dates its history with) counts back from the test clock, not from the day the
    suite runs, so data built on any day has the same dates."""
    then = frozen_clock - timedelta(days=3, hours=4)
    day = then.astimezone(HALIFAX)
    with clock.back_dated(then):
        assert clock.instant() == then
        assert clock.instant().astimezone(HALIFAX).strftime("%Y-%m-%d %H:%M") == day.strftime("%Y-%m-%d %H:%M")


def test_a_test_that_undoes_its_own_patches_keeps_what_every_test_stands_on(monkeypatch):
    from nova import restrictions
    from nova.engine import Engine
    was = (restrictions._TTL, Engine.ZONE_FOR, clock.real, os.environ["NOVA_DATABASE"])
    assert was[0] == was[1] == 1e9
    monkeypatch.setattr(restrictions, "_TTL", 1.0)
    monkeypatch.undo()
    assert (restrictions._TTL, Engine.ZONE_FOR, clock.real, os.environ["NOVA_DATABASE"]) == was
