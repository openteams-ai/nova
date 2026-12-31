"""A space an action makes may take the limits of the space it is made in, or of one its definition names (``limits_from``): copied as a person
set them, when it is made, and only where whoever set the action going may see that space (#770)."""
import json

import pytest

from conftest import M, set_access
from nova import actions, limits
from test_action_asks import CLOCK
from test_own_actions import a_problem, in_force, approved, problems
from test_reach_core import _world

CODE = """def run(input, nova):
    return {'create': [{'type': 'Space', 'data': {'name': 'Bids of May'}, 'limits_from': %r}]}
"""


def making(source, **over):
    doc = {"id": "make", "title": "Make a space", "record": "Audit", "reads": [], "params": [], "output": [],
           "writes": {"create": ["Space"]}, "code": CODE % source}
    return json.dumps({**doc, **over})


def flow(wid):
    return json.dumps({"id": wid, "title": "Make", "record": "Audit", "trigger": {}, "start": {"to": "making", "do": [
        {"id": "make", "title": "Make", "action": "own.make", "on_fail": "failed"}]},
        "state": [{"id": "making", "label": "Making", "work": [{"id": "read", "title": "Read", "kind": "task",
                                                                 "fields": [{"name": "found", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}],
        "edge": [{"id": "ok", "from": "making", "to": "done", "label": "Go on"}]})


def a_space(hub, name, see=None, change=None):
    made = hub.create_record(CLOCK, "Space", {**hub.space_defaults("Space"), "name": name})
    ref = f"Space/{made['id']}"
    for kind, people in ((limits.SEE, see), (limits.CHANGE, change)):
        if people:
            hub.write_limit(limits.NOVA, ref, kind, people, [])
    return ref


def run_it(hub, refs, definition, who="liam"):
    approved(hub, definition)
    wid = f"make-{len(hub.db.workflow_versions.distinct('workflow_id'))}"
    in_force(hub, flow(wid))
    set_access(hub, wid, start=M(hub, "liam")["roles"])
    run = hub.engine.start(M(hub, who) if who else CLOCK, wid, record=refs["audit_cove"], via_automation=not who)
    return hub.engine.run(run["id"])["steps"]["make"]


def made(hub):
    return next((r for r in hub.records.search("Space", limit=None) if r["name"] == "Bids of May"), None)


def on(hub, record):
    return (hub.row_of(f"Space/{record['id']}") or {}).get("limits") or {}


@pytest.mark.parametrize("who", ["liam", None])
def test_a_space_takes_the_limits_of_the_one_its_definition_names(hub, who):
    refs = _world(hub)
    people = sorted([M(hub, "liam")["id"], M(hub, "amara")["id"]])
    source = a_space(hub, "Bids", see=people, change=[M(hub, "amara")["id"]])
    st = run_it(hub, refs, making(source, limits_from=[source]), who)
    assert st["state"] == "done", st
    kept = on(hub, made(hub))
    assert sorted(kept[limits.SEE]["people"]) == people and kept[limits.CHANGE]["people"] == [M(hub, "amara")["id"]]


def test_one_whose_source_has_no_limit_has_none(hub):
    refs = _world(hub)
    source = a_space(hub, "Bids")
    st = run_it(hub, refs, making(source, limits_from=[source]))
    assert st["state"] == "done" and on(hub, made(hub)) == {}, st


def test_somebody_who_may_not_see_the_source_makes_nothing(hub):
    refs = _world(hub)
    source = a_space(hub, "Bids", see=[M(hub, "amara")["id"]])
    st = run_it(hub, refs, making(source, limits_from=[source]))
    assert st["state"] == "failed" and made(hub) is None and "there is no space" in str(st["error"]), st


def test_it_takes_from_no_space_its_definition_does_not_name(hub):
    refs = _world(hub)
    source = a_space(hub, "Bids", see=[M(hub, "liam")["id"]])
    st = run_it(hub, refs, making(source))
    assert st["state"] == "failed" and made(hub) is None and "does not name" in str(st["error"]), st


def test_the_approver_reads_whose_limits_and_each_is_written_as_a_space(hub):
    _world(hub)
    a_problem(problems(hub, making("Space/1", limits_from=["Bids"])), "limits_from")
    source = a_space(hub, "Bids", see=[M(hub, "liam")["id"]])
    a = actions.parse(making(source, limits_from=[source]))
    row = {"version": 1, "action_id": "make", "source": a.source}
    signs, said = hub._signs("action", row, a, actor=M(hub, "liam"))
    assert "may take the limits of: the space Bids (" in signs and "only these may see now: Liam" in signs and said["limits_from"] == [source]
    assert f"may take the limits of: a space you can't see ({source})" in hub._signs("action", row, a, actor=M(hub, "jo"))[0]


def test_a_space_is_named_only_to_who_may_open_it(hub):
    _world(hub)
    source = a_space(hub, "Bids", see=[M(hub, "liam")["id"]])
    assert hub.spaces_in_words([source], M(hub, "liam")).startswith("the space Bids (")
    assert hub.spaces_in_words([source], M(hub, "jo")) == f"a space you can't see ({source})"
