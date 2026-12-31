"""How many records one run of an action makes (#770): 20, or the number its definition declares (``writes.creates``), at most 200. The approver
reads the number, and an export keeps it."""
import json

import pytest

from conftest import M
from nova import actions
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_action_changes import CLOCK, doing, flow, world  # noqa: F401 - a fixture
from test_own_actions import approved, in_force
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
    words = [e["data"].get("meaning") or "" for e in hub.db.events.find({"action": "action.approved"})]
    assert any("may make up to 60 records in one run" in w for w in words), words
    assert actions.parse(making(1, creates=60)).declared_writes()["creates"] == 60 and "creates" not in actions.parse(making(1)).declared_writes()


def test_an_export_keeps_the_number(world, tmp_path, monkeypatch, target):  # noqa: F811
    hub, _ = world
    approved(hub, making(1, creates=60))
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    there = restore(path, monkeypatch, tmp_path, target())
    assert there.action("lister")[0].creates == 60
