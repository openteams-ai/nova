"""Module clock work (``TICKS`` in a pack.py): a function a module asks the clock to run every so many seconds, outside
any transaction, after what time makes due. A failure never stops the tick or the other functions: it is on the track
once for each different thing it says, the third in a row gives the escalation role one notice, and the next success
clears it. Code that is not running runs none."""

import shutil
from datetime import datetime, timedelta

import pytest

from conftest import M
from nova import pack as packmod

MODULE = '''[module]
id = "pollers"
name = "Pollers"
version = "1"
'''

CODE = '''
def _note(hub, name, **more):
    got = hub.db.get_setting("pollers_log", []) or []
    got.append({"fn": name, "in_transaction": hub.db.in_transaction(), **more})
    hub.db.set_setting("pollers_log", got)


def poll(hub, now):
    _note(hub, "poll", now=now.isoformat(), aware=now.tzinfo is not None)


def flaky(hub, now):
    _note(hub, "flaky")
    if hub.db.get_setting("pollers_ok"):
        return
    raise RuntimeError(hub.db.get_setting("pollers_words") or "the service is down")


TICKS = {"pollers.poll": {"every": 60, "run": poll}, "pollers.flaky": {"every": 30, "run": flaky}}
'''

T0 = datetime(2026, 12, 2, 10, 0, 0)  # the organization's wall time


@pytest.fixture
def pollers(hub, monkeypatch, tmp_path):
    """A module of our own, installed: two functions of clock work, one that works and one that can fail."""
    d = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, d)
    (d / "pollers").mkdir()
    (d / "pollers" / "module.toml").write_text(MODULE)
    (d / "pollers" / "pack.py").write_text(CODE)
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    hub.approve_module_code(M(hub, "amara"), "pollers")
    hub.install_module(M(hub, "rana"), "pollers")
    return hub


def _calls(hub, fn):
    return [c for c in hub.db.get_setting("pollers_log", []) or [] if c["fn"] == fn]


def _failed(hub):
    return list(hub.db.events.find({"action": "tick.failed", "subject": "tick:pollers.flaky"}, sort="seq"))


def _notices(hub):
    return [i for i in hub.db.items.find({"kind": "notice"}) if "pollers.flaky" in (i.get("title") or "")]


# ---------------------------------------------------------------------------------------------------- the table
def test_a_module_s_ticks_are_loaded_with_its_code(pollers):
    assert sorted(pollers.pack.ticks) == ["pollers.flaky", "pollers.poll"]
    assert pollers.pack.ticks["pollers.poll"]["every"] == 60 and callable(pollers.pack.ticks["pollers.poll"]["run"])


def test_what_a_ticks_table_may_say():
    check = packmod._ticks
    ok = {"pollers.sync": {"every": 30, "run": lambda hub, now: None}}
    assert check(ok, "pollers", "the module pollers")["pollers.sync"]["every"] == 30
    with pytest.raises(ValueError, match="must start with the module's id"):
        check({"other.sync": ok["pollers.sync"]}, "pollers", "the module pollers")
    with pytest.raises(ValueError, match="not an id like"):
        check({"sync": ok["pollers.sync"]}, "pollers", "the module pollers")
    for every in (29, 0, 60.5, "60", True, None):
        with pytest.raises(ValueError, match="every is a whole number of seconds, 30 or more"):
            check({"pollers.sync": {"every": every, "run": lambda hub, now: None}}, "pollers", "the module pollers")
    with pytest.raises(ValueError, match="run is a function"):
        check({"pollers.sync": {"every": 60, "run": "poll"}}, "pollers", "the module pollers")
    with pytest.raises(ValueError, match="is a table"):
        check([("pollers.sync", ok)], "pollers", "the module pollers")


def test_a_tick_may_be_given_a_name_in_words_and_it_is_checked_at_load():
    run = lambda hub, now: None  # noqa: E731
    check = packmod._ticks
    got = check({"pollers.sync": {"every": 30, "run": run, "name": "Poller sync"}}, "pollers", "the module pollers")
    assert got["pollers.sync"]["name"] == "Poller sync"
    assert "name" not in check({"pollers.sync": {"every": 30, "run": run}}, "pollers", "the module pollers")["pollers.sync"]
    for bad in ("", "  ", " padded", "x" * 61, 5, ["a"]):
        with pytest.raises(ValueError, match="name is a few words"):
            check({"pollers.sync": {"every": 30, "run": run, "name": bad}}, "pollers", "the module pollers")


def test_a_clash_between_two_parts_is_refused_in_words(hub):
    mine = packmod.forked(hub.pack)
    mine.ticks = {"dms.poll": {"every": 60, "run": lambda hub, now: None}}
    theirs = packmod.load_module("dms")
    theirs.ticks = {"dms.poll": {"every": 60, "run": lambda hub, now: None}}  # another function, the same id
    with pytest.raises(ValueError, match="module dms: ticks dms.poll already exist in this organization"):
        packmod.add_module(mine, theirs)
    assert "dms.poll" in mine.ticks and theirs not in mine.modules  # nothing was half done


# ----------------------------------------------------------------------------------------------------- the clock
def test_a_function_runs_on_its_interval_and_not_before(pollers):
    hub = pollers
    first = hub.engine.tick(T0)
    assert first["ticks"] == ["pollers.flaky", "pollers.poll"]  # never run: due now
    assert len(_calls(hub, "poll")) == 1 and len(_calls(hub, "flaky")) == 1
    assert "ticks" not in hub.engine.tick(T0 + timedelta(seconds=20))  # nothing is due
    assert len(_calls(hub, "poll")) == 1 and len(_calls(hub, "flaky")) == 1
    assert hub.engine.tick(T0 + timedelta(seconds=30))["ticks"] == ["pollers.flaky"]  # every 30
    assert len(_calls(hub, "poll")) == 1 and len(_calls(hub, "flaky")) == 2
    assert "ticks" not in hub.engine.tick(T0 + timedelta(seconds=59))  # flaky ran 29 seconds ago, poll 59
    assert len(_calls(hub, "poll")) == 1
    assert "pollers.poll" in hub.engine.tick(T0 + timedelta(seconds=60))["ticks"]  # every 60
    assert len(_calls(hub, "poll")) == 2


def test_the_function_is_given_the_tick_s_own_time_and_the_hub(pollers):
    hub = pollers
    hub.engine.tick(T0)
    got = _calls(hub, "poll")[0]
    assert got["aware"] is True and got["now"].startswith("2026-12-02T14:00:00")  # Halifax in December is UTC-4


def test_it_runs_outside_any_transaction(pollers):
    hub = pollers
    hub.engine.tick(T0)
    hub.engine.tick(T0 + timedelta(seconds=60))
    assert [c["in_transaction"] for c in _calls(hub, "poll") + _calls(hub, "flaky")] == [False] * 4


def test_the_last_run_of_each_is_kept_under_one_setting(pollers):
    hub = pollers
    hub.engine.tick(T0)
    last = hub.db.get_setting("tick_last")
    assert sorted(last) == ["pollers:flaky", "pollers:poll"] and last["pollers:poll"].endswith("Z")


def test_the_clock_set_back_runs_again(pollers):
    hub = pollers
    hub.engine.tick(T0)
    hub.engine.tick(T0 - timedelta(hours=1))
    assert len(_calls(hub, "poll")) == 2


# ---------------------------------------------------------------------------------------------- code not running
def test_a_module_whose_code_is_not_running_runs_none(pollers):
    hub = pollers
    hub.module_problems["pollers"] = "its files changed after they were reviewed"
    assert "ticks" not in hub.engine.tick(T0)
    assert _calls(hub, "poll") == [] and _calls(hub, "flaky") == []
    del hub.module_problems["pollers"]
    assert hub.engine.tick(T0 + timedelta(seconds=1))["ticks"] == ["pollers.flaky", "pollers.poll"]


def test_a_module_listed_without_its_code_has_no_clock_work(hub):
    assert hub.pack.ticks == {}
    assert "ticks" not in hub.engine.tick(T0)


# --------------------------------------------------------------------------------------------------- a failure
def test_a_failure_stops_neither_the_tick_nor_the_other_functions(pollers):
    hub = pollers
    got = hub.engine.tick(T0)
    assert got["ticks"] == ["pollers.flaky", "pollers.poll"] and len(_calls(hub, "poll")) == 1
    [one] = _failed(hub)
    assert one["data"]["id"] == "pollers.flaky" and one["data"]["error"] == "RuntimeError: the service is down"
    assert one["data"]["in_a_row"] == 1 and one["actor_kind"] == "automation"


def test_the_same_words_are_logged_once_and_new_words_again(pollers):
    hub = pollers
    for i in range(2):
        hub.engine.tick(T0 + timedelta(seconds=30 * i))
    assert len(_calls(hub, "flaky")) == 2 and len(_failed(hub)) == 1  # a repeat with the same words
    hub.db.set_setting("pollers_words", "the service said no")
    hub.engine.tick(T0 + timedelta(seconds=60))
    got = _failed(hub)
    assert [e["data"]["error"] for e in got] == ["RuntimeError: the service is down",
                                                 "RuntimeError: the service said no"]
    assert got[1]["data"]["in_a_row"] == 3


def test_the_third_failure_in_a_row_gives_the_escalation_role_one_notice(pollers):
    hub = pollers
    for i in range(2):
        hub.engine.tick(T0 + timedelta(seconds=30 * i))
    assert _notices(hub) == []
    hub.engine.tick(T0 + timedelta(seconds=60))
    one = _notices(hub)
    assert one and all(n["status"] == "open" and "failed 3 times" in n["title"] for n in one)
    assert hub.db.events.count({"action": "tick.escalated", "subject": "tick:pollers.flaky"}) == 1
    for i in (3, 4, 5):
        hub.engine.tick(T0 + timedelta(seconds=30 * i))
    assert [n["id"] for n in _notices(hub)] == [n["id"] for n in one]  # told once, not at every failure after
    assert hub.db.events.count({"action": "tick.escalated", "subject": "tick:pollers.flaky"}) == 1
    assert "service" not in one[0]["title"]  # the notice names the clock work; the words are on the track


def test_the_next_success_clears_it(pollers):
    hub = pollers
    for i in range(3):
        hub.engine.tick(T0 + timedelta(seconds=30 * i))
    told = _notices(hub)
    assert told and hub.db.get_setting("tick_failed")["pollers:flaky"]["n"] == 3
    hub.db.set_setting("pollers_ok", True)
    hub.engine.tick(T0 + timedelta(seconds=90))
    assert all(hub.db.items.get(n["id"])["status"] == "done" for n in told)
    assert hub.db.events.find_one({"action": "notice.closed", "data.why": "the clock work pollers.flaky ran again"})
    assert "pollers:flaky" not in (hub.db.get_setting("tick_failed") or {})
    # a failure after that starts counting again, and is on the track again
    hub.db.set_setting("pollers_ok", False)
    hub.engine.tick(T0 + timedelta(seconds=120))
    assert len(_failed(hub)) == 2 and hub.db.get_setting("tick_failed")["pollers:flaky"]["n"] == 1
    assert [n for n in _notices(hub) if n["status"] == "open"] == []


def test_two_failures_then_a_success_raise_nothing(pollers):
    hub = pollers
    for i in range(2):
        hub.engine.tick(T0 + timedelta(seconds=30 * i))
    hub.db.set_setting("pollers_ok", True)
    hub.engine.tick(T0 + timedelta(seconds=60))
    assert _notices(hub) == [] and not hub.db.get_setting("tick_failed")


def test_two_tickers_do_not_both_run_the_same_clock_work_in_one_period(pollers):
    """The last-run stamp is taken by one atomic update that matches only while it is still what the ticker read: the
    second ticker that read the same stamp does not get the work."""
    hub = pollers
    eng = hub.engine
    hub.engine.tick(T0)
    old = hub.db.get_setting("tick_last")["pollers:poll"]
    assert eng._claim_tick("pollers:poll", old, "2026-12-02T14:01:00Z") is True
    assert eng._claim_tick("pollers:poll", old, "2026-12-02T14:01:00Z") is False  # the same old value again: taken
    assert hub.db.get_setting("tick_last")["pollers:poll"] == "2026-12-02T14:01:00Z"
    assert hub.db.get_setting("tick_last")["pollers:flaky"]  # what else was kept is not touched
    # never run: the first of two claims gets it
    assert eng._claim_tick("pollers:new", None, "2026-12-02T14:02:00Z") is True
    assert eng._claim_tick("pollers:new", None, "2026-12-02T14:02:00Z") is False


def test_a_ticker_that_lost_the_claim_does_not_run_the_work(pollers, monkeypatch):
    hub = pollers
    real = hub.engine._claim_tick
    hub.engine.tick(T0)
    before = len(_calls(hub, "poll"))

    def other_ticker_first(key, old, new):  # the other ticker's claim lands between this one's read and its own
        real(key, old, "2026-12-02T14:00:59Z")
        return real(key, old, new)
    monkeypatch.setattr(hub.engine, "_claim_tick", other_ticker_first)
    assert "pollers.poll" not in hub.engine.tick(T0 + timedelta(seconds=60)).get("ticks", [])
    assert len(_calls(hub, "poll")) == before


# ------------------------------------------------------------------------------------------ dms.watch-pages (#162)
def test_document_control_brings_the_page_watch_clock_work(hub):
    from conftest import snapshot_onto
    from dmstree import build_dms
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    spec = hub.pack.ticks["dms.watch-pages"]
    assert spec["every"] == 900 and spec["name"] == "Page watch" and callable(spec["run"])
    calls = []

    def seen(h, now):
        calls.append((h.db.in_transaction(), now.tzinfo is not None))
        return {"read": []}

    hub.pack.ticks["dms.watch-pages"] = {**spec, "run": seen}
    assert "dms.watch-pages" in hub.engine.tick(T0)["ticks"]
    assert calls == [(False, True)]   # outside any transaction, given the tick's aware time
    assert "ticks" not in hub.engine.tick(T0 + timedelta(seconds=899)) and len(calls) == 1
    assert "dms.watch-pages" in hub.engine.tick(T0 + timedelta(seconds=900))["ticks"] and len(calls) == 2


def test_a_page_watch_that_cannot_write_is_raised_after_the_others_were_read(hub, monkeypatch):
    from conftest import M, snapshot_onto
    from dmstree import build_dms
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    for i in range(2):
        hub.create_record(M(hub, "sam"), "WatchedPage", {"title": f"P{i}", "address": f"https://example.org/{i}", "watcher": "sam"})
    read = []

    def fake(url, *, actor=None):
        read.append(url)
        if url.endswith("/0"):
            raise RuntimeError("boom")   # not an outside error: Nova's own trouble
        return {"url": url, "status": 200, "content_type": "text/html", "title": "", "text": "hello", "truncated": False,
                "fingerprint": "f"}

    monkeypatch.setattr(hub, "read_page", fake)
    got = hub.engine.tick(T0)
    assert got["ticks"] == ["dms.watch-pages"] and len(read) == 2   # the second was read though the first broke
    [one] = list(hub.db.events.find({"action": "tick.failed", "subject": "tick:dms.watch-pages"}))
    assert "boom" in one["data"]["error"]
