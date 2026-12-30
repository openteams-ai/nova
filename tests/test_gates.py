"""Gates (#603): a library of what has to hold before a record takes a way out of a state. A gate is a definition, proposed
and approved like a skill; an edge of a workflow names the ones it asks, with their settings. Here: how one is written, where
one may come from, and everything that is checked when a gate, or a workflow that names one, is proposed. What the moves do
with them is ``test_gates_asked.py``'s."""
import json

import pytest
from conftest import M
from gates_yard import a_task, a_yard, job_flow, job_type
from test_web import call, server, token  # noqa: F401 - server is a fixture

from nova import config_ops, gates, remarks, schema_export
from nova.hub import Denied, Invalid
from nova.web import flow_changes
from nova.workflows import DefinitionError


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "gates", monkeypatch, key="gates")


def a_gate(**over):
    doc = {"id": "keeper-only", "title": "The person is the job's keeper", "about": "person", "types": ["Job"],
           "must": "record.keeper == me", "message": "Only its keeper may make this move.", **over}
    return json.dumps({k: v for k, v in doc.items() if v is not None})


def said_of(gates_, hub, on="pass", **flow):
    """What proposing the yard's workflow with these gates on an edge is refused for ([] when it is taken)."""
    try:
        hub.check_workflow(json.dumps(job_flow(gates_, on, **flow)))
    except DefinitionError as exc:
        return exc.problems
    return []


def approved(hub, source, kind="gate"):
    out = hub.propose(kind, M(hub, "una"), source, "for the tests")
    hub.approve(M(hub, "finn"), kind, out[f"{kind}_id"], out["version"])
    return out


# ------------------------------------------------------------------------------------------------------ how one is written
def test_a_gate_is_read():
    g = gates.parse(a_gate(summary="The keeper's own move."))
    assert (g.id, g.about, g.types, g.must, g.code, g.settings) == ("keeper-only", "person", ["Job"], "record.keeper == me", None, [])


SETTING, CODE = {"name": "fields", "type": "field"}, {"must": None, "code": "yard.x"}


@pytest.mark.parametrize("over, word", [
    ({"id": "Keeper Only"}, "id:"), ({"id": "new"}, "id:"), ({"title": " "}, "title:"), ({"message": None}, "message:"),
    ({"about": "agent"}, "about:"), ({"types": []}, "types:"), ({"types": "Job"}, "types:"), ({"mesage": "x"}, 'did you mean "message"'),
    ({"must": None}, "must, code or action:"), ({"code": "yard.x"}, "must, code or action:"), ({"must": "record.keeper =="}, "must:"), ({"must": ""}, "must:"),
    ({"must": "record.due != null"}, "says nothing of the person"), ({"about": "record"}, "me is who makes the move"),
    ({"must": "me.groups != [] and me.name == 'Bo'"}, "it reads 'me.name'"), ({"must": "run.started_by == me"}, "it reads 'run.started_by'"),
    ({"must": "record.keeper == me and record.keeper under 'WEB-1'"}, "is asked by a view's widget"),
    ({"settings": [SETTING]}, "a condition takes none"), ({**CODE, "settings": {"name": "x"}}, "settings: a list"),
    ({**CODE, "settings": ["x"]}, "settings: a list"), ({**CODE, "settings": [{"name": "any", "type": "field"}]}, "name is lower-case"),
    ({**CODE, "settings": [SETTING, SETTING]}, "named twice"), ({**CODE, "settings": [{"name": "x", "type": "person"}]}, "type is one of"),
    ({**CODE, "settings": [{"name": "x", "type": "choice"}]}, "choices lists"),
    ({**CODE, "settings": [{**SETTING, "of": ["people"]}]}, "of is for a field"),
    ({**CODE, "settings": [{**SETTING, "many": "yes"}]}, "many is true or false"),
    ({**CODE, "settings": [{**SETTING, "wants": 1}]}, 'unknown key "wants"')])
def test_each_mistake_in_a_gate_is_said(over, word):
    with pytest.raises(DefinitionError) as e:
        gates.parse(a_gate(**over))
    assert any(word in p for p in e.value.problems), e.value.problems


def test_nova_brings_twelve_and_their_ids_are_taken(yard):
    assert sorted(gates.stock()) == ["a-person", "been-in", "date-compared", "field-value", "in-group", "may", "named-in", "not-earlier",
                                     "only-nova", "place-in-state", "signed", "under-finished"]
    assert {g.code for g in gates.stock().values()} == set(gates._ASKS)
    assert {g.about for g in gates.stock().values()} == {"person", "record"} and all(g.message and g.summary for g in gates.stock().values())
    with pytest.raises(Invalid) as e:
        yard.propose("gate", M(yard, "una"), a_gate(id="in-group"))
    assert any("one of Nova's own gates" in p for p in e.value.problems)


# --------------------------------------------------------------------------------------------- the organization's own
def test_an_organization_proposes_its_own_and_another_owner_approves_it(yard):
    una = M(yard, "una")
    out = yard.propose("gate", una, a_gate(), "the keeper signs off")
    assert yard.gate("keeper-only") is None and "keeper-only" not in yard.gates_now()   # proposed: nothing asks it
    with pytest.raises(Denied):
        yard.approve(una, "gate", "keeper-only", out["version"])
    with pytest.raises(Denied):
        yard.approve(M(yard, "bo"), "gate", "keeper-only", out["version"])
    yard.approve(M(yard, "finn"), "gate", "keeper-only", out["version"])
    assert yard.gate("keeper-only").must == "record.keeper == me" and "keeper-only" in yard.gates_now()
    assert said_of([{"gate": "keeper-only"}], yard) == []


@pytest.mark.parametrize("over, word", [
    ({"types": ["Jobb"]}, "there is no record type 'Jobb' (did you mean \"Job\"?)"),
    ({"must": "record.keper == me"}, "a Yard job has no field 'keper' (did you mean \"keeper\"?)"),
    ({"types": ["Record"]}, "a Record has no field 'keeper'"),   # what any record has, and no more
    ({"must": None, "code": "yard.nothing"}, "no module here brings 'yard.nothing'"),
    ({"must": None, "code": "named-in"}, "no module here brings 'named-in'"),   # Nova's own code is not another gate's
])
def test_a_gate_reads_what_its_types_have(yard, over, word):
    with pytest.raises(Invalid) as e:
        yard.propose("gate", M(yard, "una"), a_gate(**over))
    assert any(word in p for p in e.value.problems), e.value.problems


# --------------------------------------------------------------------------------------------- the gates of an edge
def test_an_edge_lists_gates_and_nests_them(yard):
    mine = [{"gate": "in-group", "groups": ["yard-lead"]},
            {"any": [{"gate": "named-in", "fields": ["keeper", "helpers"]},
                     {"all": [{"gate": "field-value", "field": "due", "is": "filled"},
                              {"gate": "not-earlier", "work": ["ask-for"]}]}]},
            {"gate": "been-in", "states": ["working"], "never": True}]
    wf = yard.check_workflow(json.dumps(job_flow(mine)))
    shape = {e["id"]: e for e in wf.shape["edges"]}
    assert shape["pass"]["gates"] == mine and "gates" not in shape["back"]
    assert [x["gate"] for x in gates.each(mine)] == ["in-group", "named-in", "field-value", "not-earlier", "been-in"]
    assert gates.named_in(wf) == {"in-group", "named-in", "field-value", "not-earlier", "been-in"}


@pytest.mark.parametrize("bad, word", [
    ({"gate": "in-group"}, "edge pass: gates: a list of gates"), ("", "edge pass: gates: a list of gates"), ([{"groups": ["yard-lead"]}], "each names its gate"),
    ([{"any": []}], "gates: any: a list of gates"), ([{"any": [{"gate": "x"}], "gate": "y"}], "any stands alone"),
    ([{"any": [{"any": [{"any": [{"any": [{"any": [{"any": [{"gate": "x"}]}]}]}]}]}]}], "nest at most 5 deep")])
def test_gates_written_wrongly_are_refused_where_they_stand(yard, bad, word):
    found = said_of(bad, yard)
    assert any(word in p for p in found), found
    assert [p.place for p in found if word in p] == [("edge", 1)]


@pytest.mark.parametrize("gate, word", [
    ({"gate": "in-grup", "groups": ["yard-lead"]}, "there is no gate 'in-grup' (did you mean \"in-group\"?)"),
    ({"gate": "in-group"}, "gate in-group: groups: say a group, or in fields a field that names one"),
    ({"gate": "in-group", "groups": "yard-lead"}, "groups: a list (a group)"),
    ({"gate": "in-group", "groups": ["director"]}, "there is no group 'director'"),
    ({"gate": "in-group", "groups": ["yard-lead"], "field": "keeper"}, "it has no setting 'field' (did you mean \"fields\"?)"),
    ({"gate": "in-group", "fields": ["keeper"]}, "keeper holds a person, and this asks for short text or one of a list"),
    ({"gate": "named-in", "fields": ["keper"]}, "has no field 'keper' (did you mean \"keeper\"?)"),
    ({"gate": "named-in", "fields": ["what"]}, "what holds short text, and this asks for a person"),
    ({"gate": "named-in", "fields": [7]}, "a field of the record, not 7"),
    ({"gate": "not-earlier", "work": ["sand-it"]}, "there is no work 'sand-it' that someone does (work: ask-for, work)"),
    ({"gate": "not-earlier", "work": ["check"]}, "check is the work this way out finishes"),
    ({"gate": "not-earlier", "work": ["ask--to"]}, "there is no work 'ask--to'"),
    ({"gate": "been-in", "states": ["sanding"]}, "there is no state 'sanding'"),
    ({"gate": "been-in", "states": ["checking"]}, "so it always has been"),
    ({"gate": "been-in", "states": ["done"], "never": "yes"}, "never: true or false"),
    ({"gate": "field-value", "field": "due", "is": "there"}, "is: one of filled, empty"),
    ({"gate": "field-value", "field": "stage", "is": "filled"}, "says the record's state"),
    ({"gate": "field-value", "field": "due", "is": "filled", "value": "2026-01-01"}, "filled compares with none"),
    ({"gate": "field-value", "field": "due", "is": "at-most"}, "say what due is compared with"),
    ({"gate": "field-value", "field": "due", "is": "at-most", "value": "soon"}, "due is a date"),
    ({"gate": "field-value", "field": "paint", "is": "equals", "value": "green"}, "paint is never 'green'"),
    ({"gate": "field-value", "field": "paint", "is": "at-least", "value": "red"}, "at-least is for a number or a date"),
    ({"gate": "field-value", "field": "hours", "is": "at-least", "value": "many"}, "hours is a number"),
    ({"gate": "field-value", "field": "insured", "is": "equals", "value": "yes"}, "insured is yes or no"),
    ({"gate": "field-value", "field": "keeper", "is": "equals", "value": "bo"}, "only filled, empty, one or changed can be asked of it"),
    ({"gate": "field-value", "field": "keeper", "is": "one"}, "one is for a field that may hold several"),
    ({"gate": "field-value", "field": "hours", "is": "matches", "value": "##"}, "matches is for text, and hours holds number"),
    ({"gate": "field-value", "field": "what", "is": "matches", "value": 12}, "the pattern is text"),
    ({"gate": "may", "may": "sign"}, "may: one of edit, approve"),
    ({"gate": "date-compared", "field": "due", "is": "near"}, "is: one of before, after, within"),
    ({"gate": "date-compared", "field": "due", "is": "within"}, "days: say within how many days"),
    ({"gate": "date-compared", "field": "due", "is": "before", "than": "due"}, "due is compared with itself"),
    ({"gate": "date-compared", "field": "due", "is": "before", "than": "hours"}, "hours holds number, and this asks for date"),
    ({"gate": "date-compared", "field": "due", "is": "within", "days": 1.5}, "days: a whole number, not 1.5"),
    ({"gate": "signed", "count": 0}, "count: at least 1"), ({"gate": "signed", "count": True}, "count: a whole number"),
    ({"gate": "place-in-state", "states": ["asked"]}, "a Yard job is never under another record that goes through states"),
    ({"gate": "field-value", "field": "hours", "is": "equals", "value": [1]}, "one plain value"),
])
def test_a_gates_settings_say_what_the_workflow_has(yard, gate, word):
    found = said_of([gate], yard)
    assert len(found) == 1 and found[0].startswith("edge pass:") and word in found[0], found
    assert len(said_of([{"any": [{"gate": "field-value", "field": "due", "is": "filled"}, gate]}], yard)) == 1   # inside a group too


def test_every_kind_of_field_goes_with_what_can_be_asked_of_it(yard):
    ok = [("due", "at-most", "2026-12-31"), ("hours", "at-least", 2), ("hours", "equals", 2.5), ("paint", "not", "red"),
          ("insured", "equals", False), ("what", "equals", "Antifoul"), ("keeper", "filled", None), ("survey", "empty", None),
          ("parts", "filled", None), ("helpers", "empty", None), ("helpers", "one", None), ("parts", "one", None), ("keeper", "changed", None),
          ("hours", "above", 2), ("due", "below", "2026-12-31"), ("what", "matches", "A*")]
    for f, how, v in ok:
        assert said_of([{"gate": "field-value", "field": f, "is": how, **({"value": v} if v is not None else {})}], yard) == [], f


def test_only_a_workflow_with_a_decision_has_someone_who_approves(yard):
    approve, states = [{"gate": "may", "may": "approve"}], job_flow()["state"]
    assert said_of(approve, yard) == []
    found = said_of(approve, yard, state=[states[0], {"id": "checking", "work": [a_task("look")]}, *states[2:]])
    assert len(found) == 1 and "nobody approves a record in this workflow" in found[0], found


def test_a_gate_is_used_only_on_the_types_it_is_for(yard):
    approved(yard, a_gate(id="holder-berth", types=["Holder"], about="record", must="record.berth != null", message="It has no berth."))
    assert said_of([{"gate": "holder-berth"}], yard) == ["edge pass: gate holder-berth: it is for Holder, and this workflow is about Job"]
    approved(yard, a_gate(id="any-record", types=["Record"], about="person", must="'yard-lead' in me.groups"))
    assert said_of([{"gate": "any-record"}], yard) == []   # a type above the workflow's


def test_a_gate_about_a_person_is_never_on_a_way_out_nova_takes_by_itself(yard):
    states = job_flow()["state"]
    automatic = [states[0], {"id": "checking", "work": [{"id": "wait", "title": "Wait a day", "kind": "wait", "for": "1d"}]}, *states[2:]]
    person, record = {"gate": "in-group", "groups": ["yard-lead"]}, {"gate": "field-value", "field": "due", "is": "filled"}
    edges = lambda g: [dict(e) if e["id"] != "pass" else {**e, "gates": g} for e in job_flow()["edge"] if e["id"] != "back"]  # noqa: E731
    of = lambda g: said_of(None, yard, state=automatic, edge=edges(g))  # noqa: E731
    word = "nobody does: Nova takes this way out by itself"
    assert of([record]) == []
    for g in ([person], [{"any": [record, person]}]):
        found = of(g)
        assert len(found) == 1 and word in found[0], found
    # work done in order: whoever does the last piece makes the move, unless that piece is Nova's
    turns = lambda *work: [states[0], {"id": "checking", "in_order": True, "work": list(work)}, *states[2:]]  # noqa: E731
    note, wait = a_task("write"), {"id": "wait", "title": "Wait a day", "kind": "wait", "for": "1d"}
    assert said_of(None, yard, state=turns(wait, note), edge=edges([person])) == []
    found = said_of(None, yard, state=turns(note, wait), edge=edges([person]))
    assert len(found) == 1 and word in found[0], found


def test_the_start_takes_gates_as_an_edge_does(yard):
    flow = job_flow()
    flow["start"]["gates"] = [{"gate": "in-group", "groups": ["yard-lead"]}]
    assert yard.check_workflow(json.dumps(flow)).shape["start"]["gates"] == flow["start"]["gates"]
    flow["start"]["gates"] = [{"gate": "nothing"}]
    with pytest.raises(DefinitionError) as e:
        yard.check_workflow(json.dumps(flow))
    assert any("there is no gate 'nothing'" in p for p in e.value.problems)


def test_me_is_still_refused_in_a_workflows_own_conditions(yard):
    flow = job_flow()
    for cond in ("record.keeper == me", "'yard-lead' in me.groups"):
        flow["edge"][1]["when"] = cond
        with pytest.raises(DefinitionError) as e:
            yard.check_workflow(json.dumps(flow))
        assert any("me is the member looking at a view" in p for p in e.value.problems)


# ------------------------------------------------------------------------------------------------- once one is in use
def in_use(hub, gate_="keeper-only"):
    out = hub.propose_workflow(M(hub, "una"), json.dumps(job_flow([{"gate": gate_}])))
    hub.approve_workflow(M(hub, "finn"), "yard-job", out["version"])


def test_a_gate_in_use_is_not_retired_nor_changed_so_that_its_workflow_breaks(yard):
    una = M(yard, "una")
    approved(yard, a_gate())
    in_use(yard)
    assert yard.retire_blockers("gate", "keeper-only") == [("Yard job", "/workflows/yard-job")]
    with pytest.raises(Invalid, match="active workflows still use it: Yard job"):
        yard.retire(una, "gate", "keeper-only", "no longer")
    out = yard.propose("gate", una, a_gate(types=["Holder"], must="record.name != null and me != null"))
    assert yard.impact("gate", "keeper-only", out["version"])[0].startswith("Asked by Yard job:")
    with pytest.raises(Invalid) as e:
        yard.approve(M(yard, "finn"), "gate", "keeper-only", out["version"])
    assert e.value.problems == ["Yard job: edge pass: gate keeper-only: it is for Holder, and this workflow is about Job"]
    assert yard.gate("keeper-only").types == ["Job"]


def test_a_field_a_gate_reads_is_not_taken_from_its_type(yard):
    approved(yard, a_gate())
    in_use(yard)
    out = yard.propose("type", M(yard, "una"), json.dumps(job_type(field=[f for f in job_type()["field"] if f["name"] != "keeper"])))
    with pytest.raises(Invalid) as e:
        yard.approve(M(yard, "finn"), "type", "Job", out["version"])
    assert any("a Yard job has no field 'keeper'" in p for p in e.value.problems), e.value.problems


def test_a_type_a_gate_is_for_is_not_retired(yard):
    approved(yard, a_gate(id="surveyed", types=["Survey"], about="record", must="record.id != null", message="No."))
    assert ("the gate The person is the job's keeper", "/define/gates/surveyed") in yard.retire_blockers("type", "Survey")
    with pytest.raises(Invalid, match="it is still in use: the gate"):
        yard.retire(M(yard, "una"), "type", "Survey", "no longer")


# ------------------------------------------------------------------------------------------ one a module or an overlay ships
SHIPPED = {"id": "yard-tide", "title": "The tide is right", "about": "record", "types": ["Job"], "code": "yard.tide",
           "settings": [{"name": "least", "type": "value", "required": True}], "message": "The tide is too low."}
SCRIPT = "def tide(record, settings):\n    return True\n\n\nGATES = {'yard.tide': tide}\n"


def test_an_overlay_ships_gates_with_their_code(tmp_path, monkeypatch):
    hub = a_yard(tmp_path, monkeypatch, job_flow([{"gate": "yard-tide", "least": 2}]),
                 files={"gates/yard-tide.json": SHIPPED, "scripts/tide.py": SCRIPT})
    assert hub.gate("yard-tide").code == "yard.tide" and "yard.tide" in hub.pack.gates
    assert hub.db.gate_versions.find_one({"gate_id": "yard-tide"})["status"] == "active"
    assert said_of([{"gate": "yard-tide"}], hub) == ["edge pass: gate yard-tide: least: say a value"]


@pytest.mark.parametrize("flow, files, word", [
    (None, {"gates/yard-tide.json": SHIPPED}, "no module here brings 'yard.tide'"),   # its code is not there
    (None, {"gates/named-in.json": {**SHIPPED, "id": "named-in"}}, "one of Nova's own gates"),
    ([{"gate": "in-group", "groups": ["director"]}], {}, "there is no group 'director'"),   # its workflow is checked as one proposed is
])
def test_what_an_overlay_ships_is_checked_as_it_goes_in(tmp_path, monkeypatch, flow, files, word):
    with pytest.raises(Invalid) as e:
        a_yard(tmp_path, monkeypatch, job_flow(flow), files=files)
    assert any(word in p for p in e.value.problems), e.value.problems


# -------------------------------------------------------------------------------------------------- pages, texts, tools
@pytest.fixture
def hub(yard):
    return yard


def test_the_pages_list_propose_and_approve_a_gate(hub, server):  # noqa: F811
    una, finn = token(hub, "una"), token(hub, "finn")
    code, page = call(server, "GET", "/records/GateDefinition", una)
    assert code == 200 and "The person is in a group" in page and "New gate" in page
    assert "/records/GateDefinition" in call(server, "GET", "/records/Setup/setup", una)[1]
    call(server, "POST", "/define/gates/propose", una, form={"source": a_gate(), "note": "the keeper signs off"})
    code, page = call(server, "GET", "/define/gates/keeper-only", finn)
    assert code == 200 and "Only its keeper may make this move." in page and "No workflow asks it yet." in page
    call(server, "POST", "/define/gates/keeper-only/1/approve", finn, form={})
    assert hub.gate("keeper-only") is not None and 'href="/records/GateDefinition/keeper-only"' in call(server, "GET", "/records/GateDefinition", una)[1]


def test_a_change_of_an_edges_gates_is_said_and_is_kept_by_other_changes(yard):
    mine = [{"gate": "in-group", "groups": ["yard-lead"]}]
    without, with_ = json.dumps(job_flow()), json.dumps(job_flow(mine))
    lines, marks = flow_changes.compare(with_, without)
    assert any("the gates on it" in x for x in lines) and marks["edge"] == {"pass": "Changed"}
    changed = remarks.loads(config_ops.apply_ops("workflow", with_, [{"op": "set_edge", "id": "pass", "label": "Let it through"}]))
    assert changed["edge"][1]["gates"] == mine and changed["edge"][1]["label"] == "Let it through"


def test_the_exported_schemas_know_a_gate():
    made = schema_export.schemas()
    for g in gates.stock().values():
        assert schema_export.validate(made["gate.json"], remarks.raw(g.source)) == []
    assert schema_export.validate(made["gate.json"], {**json.loads(a_gate()), "mesage": "x"})
    assert "gates" in made["workflow.json"]["properties"]["edge"]["items"]["properties"]
