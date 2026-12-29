"""Definitions tried as if in force (``CatalogMixin._as_if_in_force``: ``check_together``, ``broken_by_text``) are so for the
thread that tries them and for no other: another request of the same process, asking meanwhile or afterwards, is told what is
approved.

The trial is held open by the test itself, on an equipment loan, a client that lists its people and a binder of leaves.
What the process holds in memory answers the other thread at once; what is in the database makes it wait for the trial's
transaction to end, so the test ends the trial before it takes those answers. Nothing depends on the clock."""
import json
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import M, snapshot_hub
from nova import schema, views
from nova.schema import DefinitionError
from test_check_together import FLOW, LOAN, in_force, item, pair, with_field
from test_core_is_neutral import NEUTRAL
from test_package_folder import BINDER, CRATE, _build
from test_reach_core import AUDIT, CLIENT, ENGAGEMENT, _world

LONG = 120  # seconds: only so that a broken test ends; nothing is decided by it
CLIENTS = {"id": "clients", "title": "Clients", "widget": [
    {"title": "All", "kind": "table", "source": "records", "type": "Client", "columns": ["name"]}]}


@pytest.fixture
def other():
    with ThreadPoolExecutor(1) as pool:
        yield pool


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("package-folder", NEUTRAL, _build)


def changed(src: str, **with_) -> dict:
    return {k: v for k, v in {**tomllib.loads(src), **with_}.items() if v is not None}


def tried(*items) -> list[tuple]:
    return [(x["kind"], x["id"], x["source"]) for x in items]


def told_from_memory(hub, liam) -> dict:
    """Answers that need no read of the database once the process has worked them out."""
    return {"scoped": hub.scoped_types(), "clients are closed off": "Client" in hub.reach(liam).plan.scoped,
            "unreadable": sorted(getattr(hub, "broken_types", {}))}


def told_from_database(hub, liam, acme) -> dict:
    rows, _ = views.rows_for(hub, liam, hub.view("clients").widgets[0])
    loan = hub.record_type("EquipmentLoan")
    return {"fields": [f["name"] for f in loan.fields], "moves": sorted({t["label"] for t in loan.lifecycle["transition"]}),
            "acme kept from him": hub.kept_from(liam, acme), "named in the view": sorted(r.get("name") or "" for r in rows),
            "view": hub.view("clients").title, "workflow": hub.workflow("equipment-loan")[1]["version"],
            "workflows": sorted(w["workflow"].id for w in hub.workflows()), "new type": hub.record_type("ToolLoan"),
            "sealed": hub.sealed_active("type", "Client")}


def test_another_thread_is_told_only_what_is_approved_while_definitions_are_tried(hub, other):
    acme = _world(hub)["acme"]
    in_force(hub, ("type", LOAN), ("workflow", FLOW))
    hub.approve(M(hub, "amara"), "view", "clients", hub.propose("view", M(hub, "rana"), json.dumps(CLIENTS))["version"])
    liam = M(hub, "liam")  # in no scope of Acme's
    memory, database = told_from_memory(hub, liam), told_from_database(hub, liam, acme)
    assert memory["scoped"]["Client"] == "people" and memory["clients are closed off"] and not memory["unreadable"]
    assert database["acme kept from him"] and "Acme" not in database["named in the view"]
    texts = tried(item("type", changed(CLIENT, members=None)), item("type", changed(ENGAGEMENT, access=None)),
                  *pair(with_field(LOAN, "item", "thing"), {**with_field(FLOW, "item", "thing"), "edge": [
                      {**e, "label": "Tried"} for e in FLOW["edge"]]}),
                  item("type", {**LOAN, "id": "ToolLoan", "label": "Tool loan", "key": "TOOL", "title": "{gone}"}),
                  item("view", {**CLIENTS, "title": "Tried"}))
    with hub._as_if_in_force(texts):
        # this thread has them in force, whatever it asks: nobody's reach is limited any more
        assert hub.record_type("ToolLoan") is None  # it cannot be read
        here = told_from_memory(hub, liam)
        assert here == {"scoped": {"Space": "people", "SpacePicture": "owned_by"}, "clients are closed off": False, "unreadable": ["ToolLoan"]}
        assert not hub.kept_from(liam, acme) and hub.record_type("EquipmentLoan").field("thing")
        assert other.submit(told_from_memory, hub, liam).result(LONG) == memory
        begun = threading.Event()
        asked = other.submit(lambda: (begun.set(), told_from_database(hub, liam, acme))[1])
        assert begun.wait(LONG)
        assert told_from_memory(hub, liam) == here  # and the other thread's asking changes nothing here
    assert asked.result(LONG) == database
    for ask in (lambda f, *a: f(*a), lambda f, *a: other.submit(f, *a).result(LONG)):  # afterwards, in either thread
        assert ask(told_from_memory, hub, liam) == memory
        assert ask(told_from_database, hub, liam, acme) == database


def test_what_another_thread_works_out_during_a_trial_is_not_kept_from_it(yard, other, monkeypatch):
    """The other thread takes the packages from memory, then reads the types from the database, so it waits for the trial
    to end: what it keeps for every later request is worked out from the approved packages alone."""
    governed = yard._package_content_types()
    assert governed == {"Section", "Leaf"}
    yard._defs.pop(("package content types",))
    reading, types = threading.Event(), yard.record_types_for_reading
    mine = threading.get_ident()

    def for_reading():
        if threading.get_ident() != mine:
            reading.set()
        return types()
    monkeypatch.setattr(yard, "record_types_for_reading", for_reading)
    binder = tomllib.loads(BINDER)
    with yard._as_if_in_force(tried(item("type", {**binder, "package": {**binder["package"], "contents": ["Section"]}}),
                                    item("type", changed(CRATE, package=None)))):
        assert set(yard.package_types()) == {"Binder"}
        asked = other.submit(yard._package_content_types)
        assert reading.wait(LONG)
    assert asked.result(LONG) == governed
    assert yard._package_content_types() == governed  # a leaf is still held by its binder


def test_the_request_that_tried_them_goes_on_with_what_is_approved(hub):
    """A page that tries definitions and then names records: the reach it worked out meanwhile goes with the trial."""
    acme = _world(hub)["acme"]
    liam, rec = M(hub, "liam"), hub.records.read(*acme.split("/"))
    hub.db.records.update({"_id": acme}, {"$unset": {"scope_closed": ""}})  # a row from before it had its columns
    with hub.definitions_read_once():
        hub.read_as(liam)
        assert not hub.reader_may_name(rec)
        client = changed(CLIENT)
        client["field"].append({"name": "shut", "type": "boolean"})
        client["members"] = {**client["members"], "restricted": "shut"}  # Acme is not ``shut``: open to all, as tried
        with hub._as_if_in_force(tried(item("type", client))):
            assert hub.reader_may_name(rec)
        assert not hub.reader_may_name(rec)


def test_a_type_being_checked_in_one_thread_is_still_checked_whole_in_another(hub, other, monkeypatch):
    """A type is read with the types under it, and one met again on the way is passed over: only on the way of the same
    check, not because another thread is checking it."""
    _world(hub)
    bad = json.dumps(changed(ENGAGEMENT, abstract=False, field=[
        *tomllib.loads(ENGAGEMENT)["field"], {"name": "status", "type": "choice", "choices": ["a", "b"]}],
        lifecycle={"field": "status", "initial": "a"}))
    in_force(hub, ("type", {**changed(AUDIT), "field": [{"name": "status", "type": "date"}]}))

    def problems():
        try:
            hub.check_definition("type", bad)
        except DefinitionError as exc:
            return exc.problems
        return []
    alone = problems()
    assert [p for p in alone if "Audit would no longer hold" in p], alone
    found, parse = [], schema.parse
    mine = threading.get_ident()

    def meanwhile(source, catalog=None, **more):
        if catalog is hub and more.get("parent") is not None and threading.get_ident() == mine and not found:
            found.append(other.submit(problems).result(LONG))  # this check has come to the types under Engagement
        return parse(source, catalog, **more)
    monkeypatch.setattr(schema, "parse", meanwhile)
    assert problems() == alone
    assert found == [alone]
