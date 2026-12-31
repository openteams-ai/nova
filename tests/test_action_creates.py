"""How many records one run of an action makes (#770): 20, or the number its definition declares (``writes.creates``), at most 200. The approver
reads the number, and an export keeps it. Its ``set`` may name the records the same answer makes."""
import json

import pytest

from conftest import M
from nova import actions
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_action_changes import CLOCK, doing, flow, world  # noqa: F401 - a fixture
from test_own_actions import approved, in_force
from test_reach_core import _in_force
from test_seed_export import cookie, exported, restore, target  # noqa: F401 - a fixture


def making(n: int, **writes):
    code = f"def run(input, nova):\n    return {{'create': [{{'type': 'Chore', 'data': {{'title': f'Listed {{i}}'}}}} for i in range({n})]}}\n"
    return doing(id="lister", writes={"create": ["Chore"], **writes}, code=code)


def listed(hub) -> int:
    return len([r for r in hub.db.records.find({"type": "Chore"}) if str(r["data"].get("title", "")).startswith("Listed ")])


def ran(hub, refs, source):
    approved(hub, source)
    in_force(hub, flow(wid="list-up", changes=None).replace("own.tidy", "own.lister"))
    run = hub.engine.start(CLOCK, "list-up", record=refs["audit_cove"], via_automation=True)
    return hub.engine.run(run["id"])["steps"]["tidy"]


@pytest.mark.parametrize("n, writes", [(20, {}), (60, {"creates": 60})])
def test_a_run_makes_as_many_as_it_may(world, n, writes):
    hub, refs = world
    st = ran(hub, refs, making(n, **writes))
    assert st["state"] == "done" and listed(hub) == n, st


@pytest.mark.parametrize("n, writes, most", [(21, {}, 20), (61, {"creates": 60}, 60), (3, {"creates": 2}, 2)])
def test_one_over_is_refused_and_nothing_is_made(world, n, writes, most):
    hub, refs = world
    st = ran(hub, refs, making(n, **writes))
    assert st["state"] == "failed" and f"asked for {n} records to be made; at most {most}" in st["error"] and listed(hub) == 0, st


def test_the_number_is_a_whole_one_up_to_200_of_an_action_that_makes_records(hub):
    assert actions.parse(making(1, creates=200)).creates == 200
    for bad in (0, 201, "60", True, 2.5, None):
        with pytest.raises(Exception, match="writes.creates"):
            actions.parse(making(1, creates=bad))
    with pytest.raises(Exception, match="writes.creates"):
        actions.parse(doing(writes={"creates": 5}))


def test_whoever_approves_it_reads_the_number(world):
    hub, _ = world
    row = hub.propose_action(M(hub, "jo"), making(1, creates=60))
    with pytest.raises(Denied):
        hub.approve_action(M(hub, "jo"), "lister", row["version"])
    hub.approve_action(M(hub, "rana"), "lister", row["version"])
    words = [(e.get("signed") or e["data"].get("signed") or {}).get("meaning", "") for e in hub.track.list(limit=5000) if e["action"] == "action.approved"]
    assert any("may make up to 60 records in one run" in w for w in words), words
    assert actions.parse(making(1, creates=60)).declared_writes()["creates"] == 60 and "creates" not in actions.parse(making(1)).declared_writes()


def test_an_export_keeps_the_number(world, tmp_path, monkeypatch, target):  # noqa: F811
    hub, _ = world
    approved(hub, making(1, creates=60))
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    there = restore(path, monkeypatch, tmp_path, target())
    assert there.action("lister")[0].creates == 60


# ------------------------------------------------------------------------------------------------ ``set`` naming what the answer makes
ROUND = """id = "Round"
label = "Round"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "first"
type = "reference"
target = "Chore"
[[field]]
name = "said"
[[field]]
name = "lines"
type = "table"
[[field.column]]
name = "what"
required = true
[[field.column]]
name = "made"
type = "reference"
target = "Chore"
"""
LINES = [{"what": "one", "made": {"reference": "$0"}}, {"what": "two", "made": {"reference": "$1"}}]


def rounding(hub, sets: dict, make: str = "Chore"):
    """A run of an action that makes two records and answers ``sets``; returns its step and the record it ran on."""
    _in_force(hub, ROUND)
    code = ("def run(input, nova):\n    return {'create': [{'type': %r, 'data': {'title': f'Listed {i}'}} for i in range(2)], 'set': %r}\n" % (make, sets))
    approved(hub, doing(id="rounder", record="Round", params=[], writes={"set": ["first", "said", "lines"], "create": [make]}, code=code))
    in_force(hub, json.dumps({"id": "go-round", "title": "Go round", "record": "Round", "trigger": {}, "start": {"to": "done", "do": [
        {"id": "go", "title": "Go", "action": "own.rounder", "on_fail": "failed"}]},
        "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}))
    ref = "Round/" + hub.create_record(M(hub, "amara"), "Round", {"title": "One round"})["id"]
    run = hub.engine.start(CLOCK, "go-round", record=ref, via_automation=True)
    return hub.engine.run(run["id"])["steps"]["go"], ref


def test_set_names_the_records_the_same_answer_makes(world):
    hub = world[0]
    st, ref = rounding(hub, {"first": {"reference": "$1"}, "lines": LINES})
    assert st["state"] == "done", st
    made = {r["data"]["title"]: f"Chore/{r['_id'].rpartition('/')[2]}" for r in hub.db.records.find({"type": "Chore"}) if r["data"].get("title", "").startswith("Listed")}
    got = hub.records.read(*ref.split("/"))
    assert got["first"]["reference"] == made["Listed 1"] and [r["made"]["reference"] for r in got["lines"]] == [made["Listed 0"], made["Listed 1"]]


@pytest.mark.parametrize("sets, make, word", [
    ({"first": {"reference": "$2"}}, "Chore", "not a record the answer makes"),
    ({"first": {"reference": "$x"}}, "Chore", "not a record the answer makes"),
    ({"said": {"reference": "$0"}}, "Chore", "which it does not take"),
    ({"first": {"reference": "$0"}}, "Plain", "a type it does not take"),
    ({"lines": [{"what": {"reference": "$0"}}]}, "Chore", "which it does not take")])
def test_a_number_outside_the_list_or_a_field_that_takes_none_is_refused_before_anything_is_made(world, monkeypatch, sets, make, word):
    hub = world[0]
    real, asked = hub.create_record, []
    monkeypatch.setattr(hub, "create_record", lambda a, t, *x, **k: (asked.append(t), real(a, t, *x, **k))[1])
    st, _ = rounding(hub, sets, make)
    assert st["state"] == "failed" and word in st["error"] and asked == ["Round"], (st, asked)


@pytest.mark.parametrize("how", ["a column", "the write"])
def test_a_set_refused_after_the_records_are_made_leaves_none_of_them(world, monkeypatch, how):
    hub = world[0]
    if how == "the write":
        real = hub.update_record

        def refusing(actor, ref, *a, **k):
            if ref.startswith("Round/"):
                raise Invalid("not written (invented)")
            return real(actor, ref, *a, **k)
        monkeypatch.setattr(hub, "update_record", refusing)
    made = []
    real_create = hub.create_record
    monkeypatch.setattr(hub, "create_record", lambda a, t, *x, **k: (made.append(t), real_create(a, t, *x, **k))[1])
    lines = [{"what": "", "made": {"reference": "$0"}}] if how == "a column" else LINES
    st, ref = rounding(hub, {"first": {"reference": "$0"}, "lines": lines})
    assert st["state"] == "failed" and made.count("Chore") == 2, st   # both were made, and then the write was refused
    assert not [r for r in hub.db.records.find({"type": "Chore"}) if str(r["data"].get("title", "")).startswith("Listed")]
    there = {world[1]["sweep"], world[1]["paint"]}   # the two the world began with
    assert {e["subject"] for e in hub.db.events.find({"action": "record.created"}) if str(e["subject"]).startswith("Chore/")} == there
    assert not hub.records.read(*ref.split("/")).get("first")
