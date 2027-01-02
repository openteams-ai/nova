"""An upgrade that changes more records than one transaction holds is made with everyone locked out (``nova/lockout.py``): the person
who starts it is told so beforehand; nobody gets in meanwhile, on a page, over the API or MCP, by the clock, a job, an agent or
another process; and wherever it is stopped, what there is afterwards is the old version whole or the new one whole.

The organization is tests/test_upgrade_whole.py's: three pumps on file, of which version 2 of their module notes something."""
import json
import shlex
import subprocess

import pytest

from conftest import M
from nova import cli, lockout
from nova import store as st
from nova.agents.runner import AgentRunner
from nova.db import open_database
from nova.hub import Hub, Invalid, LockOutNeeded
from nova.store import Shut
from nova.web.server import App
from test_change_apart import runs
from test_module_added_pages import LIST, _at, _fields, _get, _post
from test_module_kept import AUTOMATION, _organization, _says, mods  # noqa: F401
from test_upgrade_whole import everything, notes, pump_2, three_pumps

pytestmark = pytest.mark.integration   # MongoDB's own copies of whole collections, put in place by it, and the room on its disk

SINCE = r"Nova is being upgraded, since \d\d:\d\d"


class Stopped(BaseException):
    """The process stops here: nothing after it is done, the clearing up neither."""


@pytest.fixture
def waits(tmp_path, mods, monkeypatch):  # noqa: F811
    """``(the state, the hub, its pumps)``: version 2 is reviewed, and changes one record more than fits."""
    monkeypatch.setattr(st, "WAIT_SECONDS", 0)
    state, hub = _organization(tmp_path, mods)
    refs = three_pumps(hub, monkeypatch)
    pump_2(mods)
    hub.approve_module_code(M(hub, "lee"), "pump")
    monkeypatch.setattr(Hub, "ONE_STEP", 2)
    return state, hub, refs


def upgraded(hub, **how):
    return hub.upgrade_module(M(hub, "kai"), "pump", **how)


def copies(hub) -> list[str]:
    return lockout._sides(hub.db)


def indexes(hub, names) -> dict:
    return {name: hub.db[name].c.index_information() for name in names}


def is_old(state, hub, refs, before, ran) -> None:
    hub.sync_modules()   # as the next request begins
    assert everything(hub) == before and runs(hub) == runs(Hub(state)) == ran and notes(hub, refs) == [None] * 3 and not copies(hub)


def is_new(state, hub, refs) -> None:
    hub.sync_modules()
    assert notes(hub, refs) == ["looked at"] * 3 and _says(hub) == "version 2" and runs(hub) == runs(Hub(state)) and not copies(hub)
    assert hub.track.verify()["ok"] and hub.db.events.count({"action": "module.upgraded"}) == 1
    assert hub.create_record(AUTOMATION, "Valve", {"name": "Gate"})


@pytest.mark.parametrize("ended_by, says", [("its own clock", "It changes .*"), ("the database", "It changes what is installed")])
def test_what_takes_too_long_is_done_with_everyone_locked_out_too(waits, monkeypatch, ended_by, says):
    state, hub, refs = waits
    monkeypatch.setattr(Hub, "ONE_STEP", 100)
    monkeypatch.setattr(Hub, "ONE_STEP_SECONDS", -1)   # (over before anything is written)
    before, ran = everything(hub), runs(hub)
    with monkeypatch.context() as m:
        if ended_by == "the database":
            def ended(self, actor):
                raise st.Transient("Transaction with { txnNumber: 7 } has been aborted.")
            m.setattr(st.Store, "_tallied", lambda self, *a, **kw: None)
            m.setattr(Hub, "run_pack_upgrades", ended)
        with pytest.raises(LockOutNeeded, match=f"{says}, which takes longer here than people can be kept waiting, .*Nothing was changed"):
            upgraded(hub)
    is_old(state, hub, refs, before, ran)
    upgraded(hub, lock_out=True)
    is_new(state, hub, refs)


def test_whoever_starts_it_is_told_first_and_then_it_is_whole(waits):
    state, hub, refs = waits
    hub.db["records"].c.create_index([("version", 1)], name="by_hand")   # whoever looks after the database added one: it is kept
    before, ran, found_by = everything(hub), runs(hub), indexes(hub, hub.db.collections())
    with pytest.raises(LockOutNeeded, match=r"It changes about 4 records \(Pumps, Workflow specifications\).*everyone is locked out.*Nothing was changed"):
        upgraded(hub)
    is_old(state, hub, refs, before, ran)
    served = Hub(state)
    assert upgraded(hub, lock_out=True)["version"] == "2"
    is_new(state, hub, refs)
    served.sync_modules()   # a server that ran beside it
    assert runs(served) == runs(hub) and indexes(hub, found_by) == found_by
    old = {json.loads(d)["_id"]: d for d in before["events"]}   # the track goes on from what it was
    assert {k: v for k, v in ((json.loads(d)["_id"], d) for d in everything(hub)["events"]) if k in old} == old


def test_the_command_line_says_it_and_takes_the_word_for_it(waits, capsys):
    state, hub, refs = waits
    line = ["--state", str(state), "module", "upgrade", "pump", "--as", "kai"]
    with pytest.raises(SystemExit) as told:
        cli.main(line)
    says, again = str(told.value).split(":\n  ")
    assert "everyone is locked out of Nova while it runs. Nothing was changed. When that suits, start it again" in says
    assert shlex.split(again) == ["nova", *line, "--lock-out"]
    cli.main(shlex.split(again)[1:])
    assert "upgraded pump to 2" in capsys.readouterr().out
    is_new(state, hub, refs)


@pytest.mark.parametrize("stage", ["_copied", "_changed_whole", "_goes_on"])
@pytest.mark.parametrize("ends", ["fails", "stops"])
def test_what_ends_before_it_is_decided_leaves_the_old_version(waits, monkeypatch, stage, ends):
    state, hub, refs = waits
    before, ran = everything(hub), runs(hub)
    where = Hub if stage == "_changed_whole" else lockout
    does, how, why = getattr(where, stage), {"fails": Invalid, "stops": Stopped}[ends], "the disk is full"

    def ended(*args):
        does(*args)
        raise how(why)
    if (stage, ends) == ("_goes_on", "fails"):
        ended, how, why = (lambda *_: False), lockout.Ended, "something was written to the track meanwhile"
    with monkeypatch.context() as patched:
        patched.setattr(where, stage, ended)
        if ends == "stops":
            patched.setattr(lockout, "_throw_away", lambda *_: None)
        with pytest.raises(how, match=why):
            upgraded(hub, lock_out=True)
        assert bool(copies(hub)) == (ends == "stops")
    if ends == "fails":   # it is said on the track and on the modules page
        said = hub.db.get_setting(Hub.FAILED)
        assert (said["what"], said["error"], said["by"]) == ("upgrade module pump", why, "kai")
        assert "It did not go through: upgrade module pump." in _get(hub, "lee", "/modules/pump")
        assert hub.db.events.count({"action": "organization.upgrade_failed", "data.locked_out": True}) == 1
        assert notes(hub, refs) == [None] * 3 and runs(hub) == runs(Hub(state)) == ran and not copies(hub)
        upgraded(hub, lock_out=True)
        assert hub.db.get_setting(Hub.FAILED) is None
        return is_new(state, hub, refs)
    is_old(state, hub, refs, before, ran)


@pytest.mark.parametrize("found_by", ["the running server", "one that opens"])
@pytest.mark.parametrize("at", ["before the first copy", "after some copies", "as the track is added to", "before the mark goes"])
def test_what_stops_once_it_is_decided_is_finished_by_whoever_comes_next(waits, monkeypatch, at, found_by):
    state, hub, refs = waits
    put, add, asked = lockout._put_in_place, lockout._add_what_is_new, []

    def stops(*args):
        if at == "before the mark goes":
            put(*args)
        raise Stopped

    def part(db, side, name):
        if at == "as the track is added to":
            new = db[side].find_one(sort=[("_id", 1)], filter={"_id": {"$gt": db[name].find_one(sort=[("_id", -1)])["_id"]}})
            db[name].insert_one(new)
        asked.append(name)
        raise Stopped
    with monkeypatch.context() as patched:
        if at in ("before the first copy", "before the mark goes"):
            if at == "before the mark goes":   # the mark is put back as it was: all is in place, and it still stands
                marks = lockout._raw(hub.db)[st.GENS]
                patched.setattr(lockout, "_put_in_place", lambda store, token: _all_but_the_mark(marks, put, store, token))
            else:
                patched.setattr(lockout, "_put_in_place", stops)
        else:   # ("events" comes after "cache_gens" and "counters", and before "records")
            patched.setattr(lockout, "_add_what_is_new", part)
        with pytest.raises(Stopped):
            upgraded(hub, lock_out=True)
    assert add is lockout._add_what_is_new and (asked == ["events"]) == (at in ("after some copies", "as the track is added to"))
    if found_by == "one that opens":
        Hub(state)
    is_new(state, hub, refs)


def _all_but_the_mark(marks, put, store, token):
    mark = marks.find_one({"_id": st.SHUT})
    put(store, token)
    marks.insert_one(mark)
    raise Stopped


def meanwhile(monkeypatch, does) -> list:
    """``does()`` is called in the middle of the next upgrade, once its change is made on the copies."""
    walk, seen = Hub.walk_unwalked, []

    def then(self, actor=None):
        out = walk(self, actor)
        if isinstance(self.db, lockout.SideStore) and self._in_step and not seen:
            seen.append(True)
            does()
        return out
    monkeypatch.setattr(Hub, "walk_unwalked", then)
    return seen


def test_nobody_gets_in_meanwhile(waits, monkeypatch, capsys):
    state, hub, refs = waits
    served = Hub(state)
    app, signed_in = App(served, dev=False), _at(served, "lee")
    before = {}

    def write():
        with served.db:
            served.db.set_setting("looked", 1)

    def everyone():
        before.update(everything(served))
        code, head, page = app.handle("GET", LIST, signed_in, b"")
        assert code == 503 and head["Retry-After"] and b"http-equiv=refresh" in page and b"Nova is being upgraded, since " in page
        code, _, page = app.handle("POST", "/modules/pump/upgrade", signed_in, b"digest=1")
        assert code == 503 and b"was not saved" in page and b"http-equiv" not in page
        code, _, said = app.handle("GET", "/api/me", signed_in, b"")
        assert code == 503 and json.loads(said)["error"].startswith("Nova is being upgraded, since ")
        code, _, said = app.handle("POST", "/mcp/core", {"content-type": "application/json"}, b'{"jsonrpc": "2.0", "id": 7, "method": "ping"}')
        assert code == 503 and json.loads(said)["id"] == 7 and "Try again in a while" in json.loads(said)["error"]["message"]
        assert app.handle("GET", "/static/app.css", {}, b"")[0] == 200
        client = type("Client", (), {"hub": served})()
        for what in (served.sync_modules, served.engine.tick, write, lambda: served.db.set_setting("looked", 1),
                     lambda: served.create_record(AUTOMATION, "Pump", {"name": "East"}), AgentRunner(client, None).work_once,
                     lambda: Hub(state), lambda: open_database(read_only=True), lambda: upgraded(served, lock_out=True)):
            with pytest.raises(Shut, match=SINCE):
                what()
        with pytest.raises(SystemExit, match=SINCE + ": nobody can use it"):
            cli.main(["--state", str(state), "module", "list"])
        assert everything(served) == before
    seen = meanwhile(monkeypatch, everyone)
    upgraded(hub, lock_out=True)
    assert seen and app.handle("GET", LIST, signed_in, b"")[0] == 200
    is_new(state, served, refs)


def test_a_page_that_began_before_it_is_not_answered_with_some_of_each(waits, monkeypatch):
    state, hub, refs = waits
    served, page = Hub(state), App.page_records

    def slow(self, req, **asked):
        first = page(self, req, **asked)
        upgraded(hub, lock_out=True)
        return first
    signed_in = _at(served, "lee")
    with monkeypatch.context() as patched:
        patched.setattr(App, "page_records", slow)
        code, _, said = App(served, dev=False).handle("GET", LIST, signed_in, b"")
    assert code == 503 and b"Nova was upgraded meanwhile" in said
    assert "Version 2 is running" in _get(served, "lee", "/modules/pump")


def test_an_upgrade_that_another_process_ended_puts_nothing_in_place(waits, monkeypatch):
    state, hub, refs = waits
    served, before, ran = Hub(state), everything(hub), runs(hub)

    def taken_for_gone():
        with monkeypatch.context() as patched:
            patched.setattr(lockout, "_over", lambda *_: True)
            served.sync_modules()
        served.sync_modules()   # nobody is locked out any more
        assert notes(served, refs) == [None] * 3
    meanwhile(monkeypatch, taken_for_gone)
    with pytest.raises(lockout.Ended, match="another process ended it"):
        upgraded(hub, lock_out=True)
    hub.sync_modules()
    assert notes(hub, refs) == [None] * 3 and runs(hub) == runs(served) == ran and not copies(hub)
    assert set(everything(hub)["records"]) == set(before["records"])


@pytest.mark.parametrize("its, ends", [("another machine's, still at it", False), ("another machine's, not heard of for long", True),
                                       ("this machine's, and gone", True), ("this machine's, and there", False)])
def test_whose_mark_is_settled(store, monkeypatch, its, ends):
    monkeypatch.setattr(st, "WAIT_SECONDS", 0)
    store.set_setting("looked", 1)
    gone = subprocess.Popen(["true"])
    gone.wait()
    there = subprocess.Popen(["sleep", "60"])
    try:
        with monkeypatch.context() as patched:
            if its.startswith("another"):
                patched.setattr(lockout, "_me", lambda: {"host": "elsewhere", "pid": 1})
                if ends:
                    patched.setattr(lockout, "_STILL", {"$subtract": ["$$NOW", 1000]})
            else:
                patched.setattr(lockout, "_me", lambda: {"host": st._HOST, "pid": (gone if ends else there).pid})
            out = lockout.LockOut(store, "14:02")
            out.__enter__().set_setting("looked", 2)
        assert lockout.settle(store) == ends
        if not ends:
            with pytest.raises(Shut, match="since 14:02"):
                store.set_setting("looked", 3)
            out.__exit__(None, None, None)
        assert store.get_setting("looked") == (1 if ends else 2) and not lockout._sides(store)
    finally:
        out._ends.set()
        there.kill()
        there.wait()


def test_a_page_says_it_and_starts_it(waits):
    state, hub, refs = waits
    path = "/modules/pump/upgrade"
    code, _, page = _post(hub, "kai", path, **_fields(_get(hub, "kai", "/modules/pump"), path))
    assert code == 409 and "This changes about 4 records (Pumps, Workflow specifications)" in page and "Lock everyone out and start" in page
    fields = _fields(page, path)
    assert fields["lock_out"] == "1" and fields["digest"]
    started, start = [], hub.start_locked_out
    hub.start_locked_out = lambda *a: started.append(start(*a))
    code, head, _ = _post(hub, "kai", path, **fields)
    assert (code, head["Location"]) == (303, "/modules")
    started[0].join(60)
    is_new(state, hub, refs)
