"""Two things a workflow says for a type that lists no state (#768): a state that is a step inside another (``within``), whose
records say the outer one, and an edge only an automation takes (``by_automation``). In the neutral boatyard (``tasks_yard``)."""
import json

import pytest

from conftest import M
from nova import importer, states, workflows
from nova.hub import Denied, Invalid
from nova.workflows import DefinitionError
from tasks_yard import a_yard, go, reviewed, status, stored, task
from test_module_added_pages import _get
from test_moves_by_hand import put_in

NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
FLOW = {"id": "yard-check", "title": "Do and check", "record": "Task", "summary": "A job done, checked, then filed by Nova.",
        "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open",
                   "work": [{"id": "do", "title": "Do it", "kind": "task", "assign_to": "{{record.meta.assignee}}", "gates": [{"gate": "a-person"}]}]},
                  {"id": "checking", "label": "Checking", "within": "open",
                   "work": [{"id": "look", "title": "Look at it", "kind": "task", "assign_to": "{{record.meta.assignee}}",
                             "gates": [{"gate": "a-person"}]}]},
                  {"id": "done", "label": "Done", "terminal": True},
                  {"id": "filed", "label": "Filed", "terminal": True}],
        "edge": [{"id": "did", "label": "Done it", "from": "open", "to": "checking"},
                 {"id": "fine", "label": "Fine", "from": "checking", "to": "done"},
                 {"id": "file", "label": "File it away", "from": "done", "to": "filed", "by_automation": True,
                  "when": "record.milestone != true", "gates": [{"gate": "field-value", "field": "due", "is": "filled"}]}]}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-steps")
    put_in(hub, FLOW)
    return hub, reviewed(hub, "Sales", workflow="yard-check")


def done_task(hub, sales, **says) -> str:
    ref = task(hub, sales, "A skiff", **says)
    go(hub, "bo", ref, "did", "fine")
    assert status(hub, ref) == "done"
    return ref


def file_by_nova(hub, ref) -> None:
    hub.update_record(NOVA, ref, {**stored(hub, ref), "status": "filed"})


def test_a_record_at_a_step_inside_a_state_says_that_state(yard):
    hub, sales = yard
    ref = task(hub, sales, "A skiff")
    go(hub, "bo", ref, "did")
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    assert run["at"] == "checking" and status(hub, ref) == "open"
    rec = stored(hub, ref)
    rt = hub.type_for(hub.record_type("Task"), rec)
    assert "checking" not in rt.states() and rt.state_of(rec) == "open"
    assert "Checking" in _get(hub, "bo", f"/records/{ref}")
    go(hub, "bo", ref, "fine")
    assert status(hub, ref) == "done"


def test_nobody_takes_nova_s_own_edge_by_hand(yard):
    hub, sales = yard
    ref = done_task(hub, sales, due="2026-12-20")
    for who in ("bo", "una", "yard-agent"):
        with pytest.raises((Denied, Invalid)) as no:
            hub.move_record(M(hub, who), ref, "filed")
        assert "Nova makes this move" in str(no.value) or who == "yard-agent"   # (who reads no task at all here)
        with pytest.raises((Denied, Invalid)):
            hub.update_record(M(hub, who), ref, {**stored(hub, ref), "status": "filed"})
    assert status(hub, ref) == "done"
    file_by_nova(hub, ref)
    assert status(hub, ref) == "filed"


@pytest.mark.parametrize("says", [{}, {"due": "2026-12-20", "milestone": True}], ids=["its-gate", "its-condition"])
def test_nova_s_own_edge_asks_its_gates_and_its_condition(yard, says):
    hub, sales = yard
    ref = done_task(hub, sales, **says)
    with pytest.raises((Denied, Invalid)):
        file_by_nova(hub, ref)
    assert status(hub, ref) == "done"


@pytest.mark.parametrize("change, said", [
    (lambda s: s[1].update(within="nowhere"), "within names another state"),
    (lambda s: s[2].update(within="checking"), "within names another state"),
    (lambda s: s[1].update(locked=True), "says locked for it"),
], ids=["no-such-state", "two-deep", "a-mark-on-a-step"])
def test_what_a_step_inside_a_state_may_not_say(yard, change, said):
    hub, _ = yard
    doc = json.loads(json.dumps(FLOW))
    change(doc["state"])
    with pytest.raises(DefinitionError) as wrong:
        hub.check_workflow(json.dumps(doc))
    assert any(said in p for p in wrong.value.problems), wrong.value.problems


def test_the_work_may_end_at_a_step_inside_a_state(yard):
    hub, sales = yard
    ends = json.loads(json.dumps(FLOW))
    ends["state"][1] = {"id": "checking", "label": "Checked", "within": "open", "terminal": True}
    ends["edge"] = [e for e in ends["edge"] if e["from"] != "checking"]
    ends["edge"].append({"id": "close", "label": "Close it", "from": "open", "to": "done", "by_automation": True})
    put_in(hub, ends)
    ref = task(hub, sales, "A skiff")
    go(hub, "bo", ref, "did")
    assert not list(hub.db.runs.find({"record": ref, "status": "running"}))
    assert status(hub, ref) == "open"
    assert not hub.type_for(hub.record_type("Task"), stored(hub, ref)).is_terminal("open")


FINAL = json.loads(json.dumps(FLOW))
FINAL["state"][3] = {"id": "filed", "label": "Filed", "final": True}


def filed(yard):
    hub, sales = yard
    put_in(hub, FINAL)
    ref = done_task(hub, sales, due="2026-12-20")
    file_by_nova(hub, ref)
    assert status(hub, ref) == "filed"
    return hub, ref


@pytest.mark.parametrize("writer", ["a-person", "an-automation", "an-upgrade", "an-import"])
def test_nothing_changes_a_record_in_a_final_state(yard, writer):
    hub, ref = filed(yard)
    before = stored(hub, ref)
    changed = {**before, "due": "2027-01-01"}
    if writer == "an-import":
        spec = {"type": "Task", "format": "csv", "match": ["id"], "on_match": "update", "columns": {"id": "Id", "due": "Due"}}
        try:
            importer.parse_mapping(hub, spec)
        except Invalid as e:
            raise AssertionError(e.problems)
        got = importer.run(hub, M(hub, "una"), spec, f"Id,Due\n{ref.split('/')[1]},2027-01-01\n".encode())
        assert not got["written"] and got["problems"], got
    else:
        with pytest.raises((Denied, Invalid)):
            if writer == "an-upgrade":
                hub.rewrite_record(NOVA, changed, why="made over", changed=["due"])
            else:
                hub.update_record(NOVA if writer == "an-automation" else M(hub, "una"), ref, changed)
    assert stored(hub, ref) == before
    assert "filed" in hub.type_for(hub.record_type("Task"), before).lifecycle["final"]


def test_a_final_state_has_no_way_out(yard):
    hub, _ = yard
    doc = json.loads(json.dumps(FINAL))
    doc["edge"].append({"id": "again", "label": "Again", "from": "filed", "to": "done"})
    with pytest.raises(DefinitionError) as wrong:
        hub.check_workflow(json.dumps(doc))
    assert any("leads out of a final state" in p for p in wrong.value.problems), wrong.value.problems


@pytest.mark.parametrize("change", [lambda s: s.update(final=False, terminal=True), lambda s: s.update(id="shelved", label="Shelved")],
                         ids=["the-mark-off", "the-state-gone"])
def test_a_state_that_records_are_in_stays_final(yard, change):
    hub, ref = filed(yard)
    doc = json.loads(json.dumps(FINAL))
    change(doc["state"][3])
    doc["edge"][2]["to"] = doc["state"][3]["id"]
    with pytest.raises(Invalid) as no:
        put_in(hub, doc)
    assert any("final" in p for p in no.value.problems), no.value.problems


SIGNED = {"id": "yard-read", "title": "Read it", "record": "Task", "summary": "Read and signed.", "start": {"to": "open"},
          "state": [{"id": "open", "label": "Open", "work": [{"id": "read", "title": "Read it", "kind": "task",
                                                              "assign_to": "{{record.meta.assignee}}", "gates": [{"gate": "a-person"}]}]},
                    {"id": "done", "label": "Done", "terminal": True}],
          "edge": [{"id": "read", "label": "Read", "from": "open", "to": "done", "sign": "I read it"}]}


def test_a_task_s_one_way_out_is_signed_as_it_is_taken(yard):
    hub, _ = yard
    hub.check_workflow(json.dumps(SIGNED))
    for change, said in [(lambda d: d["edge"].append({"id": "no", "label": "No", "from": "open", "to": "done"}), "one way out"),
                         (lambda d: d["state"][0]["work"][0].update(skill="triage"), "only a person signs"),
                         (lambda d: d["state"][0]["work"][0].update(kind="gate"), "for one task")]:
        doc = json.loads(json.dumps(SIGNED))
        change(doc)
        with pytest.raises(DefinitionError) as wrong:
            hub.check_workflow(json.dumps(doc))
        assert any(said in p for p in wrong.value.problems), (said, wrong.value.problems)


@pytest.mark.parametrize("change, said", [
    (lambda e: e.update(asks=["due"]), "takes no asks"),
    (lambda e: e.update(only_by={"fields": [], "roles": []}), "takes no only_by"),
    (lambda e: (e.pop("by_automation"), e.update(by_hand=True, asks=["no-such"])), "asks: there is no field 'no-such'"),
    (lambda e: (e.pop("by_automation"), e.update(by_hand=True, only_by={"fields": ["due"], "roles": []})), "'due' is not a member field"),
], ids=["asks-on-nova-s-own", "only-by-on-nova-s-own", "asks-for-no-field", "only-by-of-no-member"])
def test_what_a_way_by_hand_asks_and_who_alone_takes_it_are_checked(yard, change, said):
    hub, _ = yard
    doc = json.loads(json.dumps(FLOW))
    doc["state"][2].pop("terminal")   # a way by hand out of it is then no pull back
    change(doc["edge"][2])
    with pytest.raises((DefinitionError, Invalid)) as wrong:
        hub.propose_workflow(M(hub, "finn"), json.dumps(doc))
    assert any(said in p for p in wrong.value.problems), wrong.value.problems


def test_a_way_by_hand_says_what_it_asks_and_who_alone_takes_it(yard):
    hub, sales = yard
    doc = json.loads(json.dumps(FLOW))
    del doc["edge"][2]["by_automation"], doc["state"][2]["terminal"]
    doc["edge"][2].update(by_hand=True, asks=["due"], only_by={"fields": [], "roles": ["shipwright"]})
    put_in(hub, doc)
    ref = done_task(hub, sales, due="2026-12-20")
    rec = stored(hub, ref)
    rt = hub.type_for(hub.record_type("Task"), rec)
    offered = {who: {x["t"]["to"]: x for x in hub.move_options(M(hub, who), rt, ref, rec)}.get("filed") for who in ("bo", "una")}
    assert offered["bo"] and not offered["bo"]["why"] and "due" in offered["bo"]["t"]["asks"]
    assert not offered["una"] or offered["una"]["why"]
    with pytest.raises((Denied, Invalid)):
        hub.move_record(M(hub, "una"), ref, "filed")
    hub.move_record(M(hub, "bo"), ref, "filed")
    assert status(hub, ref) == "filed"


def test_a_state_whose_steps_have_the_ways_out_needs_none_of_its_own(yard):
    hub, _ = yard
    doc = json.loads(json.dumps(FLOW))
    doc["state"][0] = {"id": "open", "label": "Open"}
    doc["start"] = {"to": "checking"}
    doc["edge"] = [e for e in doc["edge"] if e["from"] != "open"]
    put_in(hub, doc)


def test_a_task_s_way_out_asks_its_own_gates_wherever_a_way_by_hand_is_listed(yard):
    """The gates of a way somebody takes by hand are that way's alone: listed before the task's own way out, or after it,
    they are not asked as the task is done, and the page does not shut the task's button with them.
    Undo: have ``Engine._ways_of`` keep the ways marked ``hand``."""
    hub, sales = yard
    aside = {"id": "aside", "label": "Set it aside", "from": "open", "to": "done", "by_hand": True,
             "gates": [{"gate": "field-value", "field": "due", "is": "filled"}]}
    for n, edges in enumerate(([aside, *FLOW["edge"]], [*FLOW["edge"], aside])):
        put_in(hub, {**FLOW, "edge": edges})
        ref = task(hub, sales, f"A dinghy {n}")
        page = _get(hub, "bo", f"/records/{ref}")
        assert 'aria-disabled="true"' not in page.split('id="strip"', 1)[1].split('class="rec-page"', 1)[0]
        go(hub, "bo", ref, "did")
        (run,) = hub.db.runs.find({"record": ref, "status": "running"})
        assert run["at"] == "checking"


def test_the_work_on_a_record_is_not_finished_in_a_state_whose_steps_have_the_ways_out():
    """A state with no way out of its own, left by a step inside it: a record there is still being worked on, and a run
    may be started on it. Undo: have ``states.no_edge_leaves`` read the state's own edges only."""
    flow = {**FLOW, "start": {"to": "checking"},
            "state": [{"id": "open", "label": "Open"}, *FLOW["state"][1:]],
            "edge": [e for e in FLOW["edge"] if e["from"] != "open"]}
    shape = workflows.parse(json.dumps(flow)).shape
    assert "open" not in states.no_edge_leaves(shape) and states.terminal_states(shape) == ["done", "filed"]
