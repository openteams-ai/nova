"""A definition being approved is in force for the thread that approves it only, until the approval is committed
(``CatalogMixin._definitions_change``): another request of the same process is told what is in force, one that is undone leaves
nothing of it behind, and one that is committed counts for every thread from then on.

On a client that lists its people (``[members]``), whose next version lists nobody: who may see what hangs on it. The approval
is held open, or fails, from inside itself. Nothing depends on the clock."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pymongo.errors import AutoReconnect

from conftest import M
from nova import reach, remarks
from nova.store import Transient
from nova.workflows import DefinitionError
from test_check_together import in_force, item
from test_reach_core import CLIENT, PLAIN, _in_force
from test_trial_apart import LONG, changed, told_from_memory

OPEN = changed(CLIENT, members=None)              # every reader of its scheme may see every client
MENDED = changed(PLAIN, summary="Can be read")
ALWAYS = {"Space": "id", "SpacePicture": "owned_by"}   # the types under a scope that every organization has
LIMITED = {"scoped": {**ALWAYS, "Client": "people"}, "clients are closed off": True, "unreadable": ["Plain"]}


@pytest.fixture
def other():
    with ThreadPoolExecutor(1) as pool:
        yield pool


@pytest.fixture
def liam(hub, monkeypatch):
    """A person in no client's list. A client is in force, and a plain type stored before a check that now refuses it."""
    for src in (CLIENT, PLAIN):
        _in_force(hub, src)
    hub.create_record(M(hub, "amara"), "Client", {"name": "Acme", "people": ["amara", "rana"], "private": True})
    parse = type(hub)._def_parse

    def stricter(self, kind, source, *more):
        said = remarks.loads(source)
        if kind == "type" and said.get("id") == "Plain" and "summary" not in said:
            raise DefinitionError(["summary: say what it is for"])
        return parse(self, kind, source, *more)
    monkeypatch.setattr(type(hub), "_def_parse", stricter)
    hub.__dict__.pop("_types_parsed", None)   # a stricter check comes with a new process, which has parsed nothing yet
    hub._defs_reset()
    hub.record_types()
    assert told_from_memory(hub, M(hub, "liam")) == LIMITED
    return M(hub, "liam")


def one(hub):
    version = hub.propose("type", M(hub, "rana"), json.dumps(OPEN))["version"]
    return lambda: hub.approve(M(hub, "amara"), "type", "Client", version)


def several(hub):
    tid = hub.propose_together(M(hub, "rana"), [item("type", OPEN), item("type", MENDED)])["together"]
    return lambda: hub.approve_together(M(hub, "amara"), tid)


APPROVALS = {one: {"scoped": ALWAYS, "clients are closed off": False, "unreadable": ["Plain"]},
             several: {"scoped": ALWAYS, "clients are closed off": False, "unreadable": []}}
both = pytest.mark.parametrize("proposed", APPROVALS, ids=lambda f: f.__name__)


def every_thread(hub, liam, other) -> list[dict]:
    return [told_from_memory(hub, liam), other.submit(told_from_memory, hub, liam).result(LONG)]


@both
def test_another_thread_is_told_what_is_in_force_until_the_approval_is_committed(hub, liam, other, monkeypatch, proposed):
    approve, given, committed, told, counts = proposed(hub), hub._scopes_given, hub._upgrades_after, [], []

    def held_open(before, did):
        given(before, did)  # the last part of an approval: the types were read, and who reaches what was worked out
        if did == "Client":
            told.extend(every_thread(hub, liam, other))
            begun = threading.Event()  # what is asked of the database waits for the approval to end
            told.append(other.submit(lambda: (begun.set(), hub.record_type("Client").members)[1]))
            assert begun.wait(LONG)

    def first_thing_after(actor):
        counts.extend(every_thread(hub, liam, other))
        committed(actor)
    monkeypatch.setattr(hub, "_scopes_given", held_open)
    monkeypatch.setattr(hub, "_upgrades_after", first_thing_after)
    approve()
    here, there, waited = told
    assert here == APPROVALS[proposed] and there == LIMITED
    assert waited.result(LONG) is None
    assert counts == every_thread(hub, liam, other) == [APPROVALS[proposed]] * 2


@both
@pytest.mark.parametrize("lost", ["in its last part", "at the commit"])
def test_an_approval_that_is_undone_leaves_nothing_of_it(hub, liam, other, monkeypatch, proposed, lost):
    approve, given, told = proposed(hub), hub._scopes_given, []

    def fails(before, did):
        given(before, did)
        told.append(told_from_memory(hub, liam))
        raise AutoReconnect("the connection is lost")

    def not_committed(session):
        told.append(told_from_memory(hub, liam))
        session.abort_transaction()
        raise Transient("another writer was first")
    with monkeypatch.context() as at:
        if lost == "at the commit":
            at.setattr(hub.db, "_commit", not_committed)
        else:
            at.setattr(hub, "_scopes_given", fails)
        with pytest.raises((AutoReconnect, Transient)):
            approve()
    assert told == [APPROVALS[proposed]]  # it had come that far
    assert every_thread(hub, liam, other) == [LIMITED] * 2
    assert hub.record_type("Client").members and hub.record_type("Plain") is None
    assert not [k for k in hub._sealed_ok if k[1] in ("Client", "Plain") and k[2] == 2]  # a row switched on by hand would not run
    approve()
    assert every_thread(hub, liam, other) == [APPROVALS[proposed]] * 2


def test_a_commit_that_was_made_though_it_failed_counts(hub, liam, other, monkeypatch):
    """The connection can go after the database committed and before it said so: the approval is told as failed, and what is
    asked next is read from the database, whichever it was."""
    approve, commit = one(hub), hub.db._commit

    def committed_unsaid(session):
        commit(session)
        raise AutoReconnect("the answer did not come")
    with monkeypatch.context() as at:
        at.setattr(hub.db, "_commit", committed_unsaid)
        with pytest.raises(AutoReconnect):
            approve()
    assert hub.record_type("Client").members is None
    assert every_thread(hub, liam, other) == [APPROVALS[one]] * 2


def test_a_request_begun_before_an_approval_leaves_nothing_of_the_version_before(hub, other):
    """A page that read the types before a limit was approved goes on with those: what it works out from them is not kept for the
    requests after it."""
    in_force(hub, ("type", OPEN))
    liam, version = M(hub, "liam"), hub.propose("type", M(hub, "rana"), CLIENT)["version"]
    read, approved = threading.Event(), threading.Event()

    def page():
        with hub.db.reads_once(), hub.definitions_read_once():
            hub.record_types()
            read.set()
            assert approved.wait(LONG)
            return hub.reach(liam).sees_all
    hub._defs_reset()
    asked = other.submit(page)
    assert read.wait(LONG)
    hub.approve(M(hub, "amara"), "type", "Client", version)
    approved.set()
    asked.result(LONG)
    assert [t["clients are closed off"] for t in every_thread(hub, liam, other)] == [True, True]


def test_a_reach_worked_out_while_a_type_is_approved_is_not_kept_after_it(hub, other, monkeypatch):
    in_force(hub, ("type", OPEN))
    liam, version = M(hub, "liam"), hub.propose("type", M(hub, "rana"), CLIENT)["version"]
    worked_out, approved, plan, mine = threading.Event(), threading.Event(), reach._plan, threading.get_ident()

    def slow(*of):
        got = plan(*of)
        if threading.get_ident() != mine:
            worked_out.set()
            assert approved.wait(LONG)
        return got
    monkeypatch.setattr(reach, "_plan", slow)
    hub._defs_reset()
    asked = other.submit(hub.scoped_types)
    assert worked_out.wait(LONG)
    hub.approve(M(hub, "amara"), "type", "Client", version)
    approved.set()
    assert asked.result(LONG) == ALWAYS  # it had asked before
    assert [t["clients are closed off"] for t in every_thread(hub, liam, other)] == [True, True]
