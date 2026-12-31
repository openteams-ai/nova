"""A new workflow about a record type that has states of its own starts from them (issue #569): the editor's starter is the
type's lifecycle, so once its records follow the workflow the record's status is where its work is and its page
draws one line. A workflow whose stages are not the type's states is warned of in words wherever a workflow is checked."""
import copy
import json
import re

import pytest

from conftest import M
from nova import cli, schema
from nova.hub import Denied, Invalid
from nova.web.workflow_editor import from_lifecycle
from test_check_together import FLOW, LOAN, in_force
from test_propose_both import BARE, check, propose, yard
from test_web import call, server, token  # noqa: F401 - server is a fixture
from test_workflow_editor_in_browser import READY, card, done, editing, go, model
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

STATES = ["to do", "in progress", "done"]
WAYS = [{"from": ["to do"], "to": "in progress", "label": "Start"}, {"from": ["in progress"], "to": "done", "label": "Finish"}]


def errand(tid="Errand", states=STATES, ways=WAYS, **lifecycle):
    return {"id": tid, "label": tid, "plural": f"{tid}s", "scheme": "workshop-service", "title": "{what}",
            "owner": ["Space"],
            "field": [{"name": "what", "label": "What", "type": "string", "required": True},
                      {"name": "reason", "label": "Reason", "type": "text"},
                      {"name": "status", "label": "Status", "type": "choice", "choices": states}],
            "lifecycle": {"field": "status", "initial": states[0], "transition": ways, "terminal": [
                s for s in states if any(w["to"] == s for w in ways) and not any(s in w["from"] or "*" in w["from"] and w["to"] != s for w in ways)],
                          **lifecycle}}


def starters(server, who):  # noqa: F811
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', call(server, "GET", "/workflows/new", who)[1], re.S)[1])
    return boot["starter"], boot["starters"]


def flow_of(starter, tid="Errand"):
    return {"id": f"{tid.lower()}-tracking", "title": f"{tid} tracking", "record": tid, **starter}


def walked(hub, server, doc):  # noqa: F811
    """The type in force, and the workflow the editor starts from for it, proposed and named with one press: how each stage is got to."""
    in_force(hub, ("type", doc))
    flow = flow_of(starters(server, token(hub, "amara"))[1][doc["id"]], doc["id"])
    got = check(server, token(hub, "amara"), flow)
    assert got["ok"] and not got["problems"] and not got["warnings"] and got["unnamed"]["choices"], got
    where = propose(hub, server, flow)
    assert where.startswith("/define/together/"), where[:2000]
    hub.approve_together(M(hub, "amara"), where.removeprefix("/define/together/"))
    return flow


def made(hub, tid="Errand", **data):
    owned = {"owned_by": {"reference": yard(hub)}} if hub.record_type(tid).owner else {}
    return f"{tid}/{hub.create_record(M(hub, 'amara'), tid, {'what': 'Order paper', **owned, **data})['id']}"


def status(hub, ref):
    return hub.records.read(*ref.split("/"))["status"]


def finish(hub, ref, outcome=None):
    """The open work of a record done, as its page does it."""
    item = hub.open_step(hub.record_type(ref.split("/")[0]), ref)[3]
    hub.engine.complete(M(hub, "amara"), item["id"], {"outcome": outcome} if outcome else {})


def lines(hub, server, ref):  # noqa: F811
    """What a record's page says of where it is: the stage its strip rings, and any other work's stage beside it."""
    page = call(server, "GET", f"/records/{ref}", token(hub, "amara"))[1]
    words = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in (
        *re.findall(r"<li[^>]*aria-current[^>]*>.*?</li>", page, re.S),
        *re.findall(r'<span class="rs-item" title="[^"]*">.*?</b></span>', page, re.S))]
    return words


def test_the_starter_has_a_stage_for_each_state_and_a_way_for_each_move(hub, server):  # noqa: F811
    in_force(hub, ("type", errand(labels={"to do": "Waiting to start"}, tones={"done": "done"})))
    starter = starters(server, token(hub, "amara"))[1]["Errand"]
    assert starter["start"] == {"to": "to do"}
    assert [(s["id"], s["label"], s.get("tone"), len(s.get("work", []))) for s in starter["state"]] == [
        ("to do", "Waiting to start", None, 1), ("in progress", "In progress", None, 1), ("done", "Done", "done", 0)]
    assert [(e["from"], e["to"], e["label"]) for e in starter["edge"]] == [
        ("to do", "in progress", "Start"), ("in progress", "done", "Finish")]
    assert not {"role", "assign_to", "default_to"} & {k for s in starter["state"] for w in s.get("work", []) for k in w}
    got = check(server, token(hub, "amara"), flow_of(starter))
    assert got["ok"] and got["problems"] == got["warnings"] == []


def test_a_type_with_no_states_to_walk_or_a_workflow_of_its_own_starts_as_before(hub, server):  # noqa: F811
    plain = {k: v for k, v in errand("Note").items() if k != "lifecycle"}
    aside = errand("Tag", ["kept", "binned"], [{"from": ["kept"], "to": "binned", "label": "Bin"}], gone=["binned"])
    in_force(hub, ("type", plain), ("type", aside), ("type", LOAN), ("workflow", FLOW))
    generic, own = starters(server, token(hub, "amara"))
    assert not {"Note", "Tag", "EquipmentLoan"} & set(own)
    assert [s["id"] for s in generic["state"]] == ["doing", "approving", "closed"]
    assert from_lifecycle(schema.parse(json.dumps(errand(ways=WAYS[1:])))) is None   # nothing leads out of its first state


def test_states_no_move_leads_to_from_the_first_are_entered_where_a_record_is_in_them(hub, server):  # noqa: F811
    apart = [{"from": ["lost"], "to": "found", "label": "Find"}, {"from": ["found"], "to": "lost", "label": "Lose"}]
    in_force(hub, ("type", errand(states=[*STATES, "lost", "found"], ways=[*WAYS, *apart])))
    starter = starters(server, token(hub, "amara"))[1]["Errand"]
    assert [(d["to"], d["when"]) for d in starter["start"]["do"]] == [
        ("lost", "record.status == 'lost'"), ("found", "record.status == 'found'")]
    got = check(server, token(hub, "amara"), flow_of(starter))
    assert got["ok"] and got["problems"] == []


@pytest.mark.parametrize("by", ["the work", "a move"])
def test_a_record_it_walks_has_one_line_and_its_status_is_where_the_work_is(hub, server, by):  # noqa: F811
    walked(hub, server, errand())
    ref = made(hub)
    for n, (at, said) in enumerate(zip(STATES, ("To do", "In progress", "Done"))):
        run, = hub.engine.runs(record=ref, limit=9)
        assert (status(hub, ref), run["status"], run.get("at")) == (at, "completed" if at == "done" else "running", None)
        (line,) = lines(hub, server, ref)
        assert said in line
        if at != "done":
            finish(hub, ref) if by == "the work" else hub.move_record(M(hub, "amara"), ref, STATES[n + 1])


def test_a_type_that_names_its_states_too_is_told_why_no_specification_can_name_it(hub, server):  # noqa: F811
    in_force(hub, ("type", errand(labels={"to do": "Waiting to start"})))
    flow = flow_of(starters(server, token(hub, "amara"))[1]["Errand"])
    said = check(server, token(hub, "amara"), flow)["unnamed"]
    assert not said["choices"] and "None can name it as the two are: lifecycle.labels: 'to do'" in said["says"]


def test_a_move_that_asks_and_a_correction_and_a_reopening_stay_the_types_own(hub, server):  # noqa: F811
    ways = [{"from": ["to do"], "to": "in progress", "label": "Start"},
            {"from": ["to do", "in progress"], "to": "on hold", "label": "Put on hold", "asks": ["reason"], "requires": ["reason"]},
            {"from": ["on hold"], "to": "in progress", "label": "Resume"},
            {"from": ["in progress"], "to": "done", "label": "Finish"},
            {"from": ["done"], "to": "in progress", "label": "Reopen"},
            {"from": ["*"], "to": "void", "label": "Entered in error"}]
    flow = walked(hub, server, errand(states=[*STATES[:2], "on hold", "done", "void"], ways=ways, terminal=["done", "void"]))
    assert [(e["from"], e["to"]) for e in flow["edge"]] == [
        ("to do", "in progress"), ("to do", "on hold"), ("in progress", "on hold"), ("in progress", "done"), ("on hold", "in progress")]
    me, ref = M(hub, "amara"), made(hub)
    with pytest.raises(Denied):   # an answer of the work: not made beside it
        hub.move_record(me, ref, "in progress")
    with pytest.raises(Invalid, match="fill in Reason"):   # what the move asks is still asked
        hub.move_record(me, ref, "on hold")
    hub.move_record(me, ref, "on hold", {"reason": "no paper"})
    finish(hub, ref)   # the one way on from there: resumed
    assert status(hub, ref) == "in progress"
    finish(hub, ref, "finish")
    assert status(hub, ref) == "done"
    hub.move_record(me, ref, "in progress", comment="A page was missing")   # reopened, and the work with it, where the move put it
    assert status(hub, ref) == "in progress" and hub.open_step(hub.record_type("Errand"), ref)[2].id == "do-in-progress"
    assert len(lines(hub, server, ref)) == 1
    hub.move_record(me, ref, "void")
    assert status(hub, ref) == "void" and hub.open_step(hub.record_type("Errand"), ref) is None


BESIDE = {"id": "errand-approval", "title": "Errand approval", "record": "Errand", "trigger": {"event": "record.created:Errand"},
          "start": {"to": "doing"}, "state": [
              {"id": "doing", "label": "Being done", "work": [{"id": "do", "title": "Do it", "kind": "task",
                                                               "fields": [{"name": "note", "type": "text"}]}]},
              {"id": "closed", "label": "Closed", "terminal": True}], "edge": [{"id": "finished", "from": "doing", "to": "closed"}]}
SAID = ("ts stages are not Errand's states (To do, In progress, Done): the record will show two lines, its own status and where "
        "this work is, and neither moves the other")


def test_stages_that_are_not_the_types_states_are_warned_of_wherever_it_is_checked(hub, server, capsys):  # noqa: F811
    in_force(hub, ("type", errand()))
    got = check(server, token(hub, "jo"), BESIDE)
    assert got["ok"] and got["problems"] == [] and got["warnings"] == ["I" + SAID]   # said, not refused
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(BESIDE))["version"]
    assert f"Warning: i{SAID}." in hub.agent_impact("errand-approval", version)
    hub.approve_workflow(M(hub, "amara"), "errand-approval", version)
    capsys.readouterr()
    cli.say_access_warnings(hub)   # as Nova says it when it starts
    assert f"warning: workflow: Errand approval: i{SAID}\n" in capsys.readouterr().err
    assert len(lines(hub, server, made(hub))) == 2   # and so it is
    page = call(server, "GET", "/workflows/errand-approval/edit", token(hub, "jo"))[1]
    assert json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S)[1])["warnings"] == ["I" + SAID]


def test_the_stages_that_are_not_are_named_when_the_others_are(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    some = copy.deepcopy(FLOW)
    some["state"].insert(1, {"id": "checked", "label": "Being checked", "work": [
        {"id": "look", "title": "Look it over", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]})
    some["edge"][0]["to"] = "checked"
    some["edge"].append({"id": "looked", "from": "checked", "to": "lent"})
    (said,) = check(server, token(hub, "jo"), some)["warnings"]
    assert said.startswith("Its stage Being checked is not one of Equipment loan's states (")
    assert check(server, token(hub, "jo"), FLOW)["warnings"] == []


def test_work_beside_the_workflow_a_type_names_is_not_warned_of_and_nor_is_any_shipped(hub, server):  # noqa: F811
    assert hub.stage_warnings() == []
    in_force(hub, ("type", LOAN), ("workflow", FLOW))
    beside = {**BESIDE, "record": "EquipmentLoan", "trigger": {"event": "record.created:EquipmentLoan"}}
    assert check(server, token(hub, "jo"), beside)["warnings"] == []


ABOUT = "#wf-panel [data-k=record] select"
OWN = "[...document.querySelectorAll('#wf-panel button')].find((b) => b.textContent === \"Start from this type's states\")"


def about(page, tid):
    if not page.run(f"!!document.querySelector('{ABOUT}')"):
        go(page, "[data-settings]")
    page.run(f"(() => {{ const s = document.querySelector('{ABOUT}'); s.value = {json.dumps(tid)}; "
             "s.dispatchEvent(new Event('change', { bubbles: true })); })()")
    page.settle()


def stages(page):
    return [s["id"] for s in model(page)["state"]]


@pytest.mark.integration   # a browser
def test_choosing_the_type_starts_from_its_states_until_the_diagram_is_changed(hub):
    in_force(hub, ("type", errand()), ("type", {k: v for k, v in errand("Note").items() if k != "lifecycle"}))
    with editing(hub, who="amara") as page:
        page.until(READY)
        plain = stages(page)
        assert plain == ["doing", "approving", "closed"]
        about(page, "Errand")
        done(page)
        assert stages(page) == STATES and [e["label"] for e in model(page)["edge"]] == ["Start", "Finish"]
        assert "input" not in model(page)
        assert page.run("[...document.querySelectorAll('#wf-canvas .ng-node')].some((n) => n.textContent.includes('In progress'))")
        page.click("[data-settings]")
        assert not page.run(f"!!{OWN}")   # nothing to offer: these are its states
        done(page)
        page.until("!document.querySelector('#wf-propose [name=both]').hidden")   # checked, and the type can name it
        about(page, "Note")   # untouched still: a type with no states has the plain start back
        done(page)
        assert stages(page) == plain and model(page)["record"] == "Note"
        page.click("[data-undo]")   # each choice is one step
        assert stages(page) == STATES and model(page)["record"] == "Errand"
        page.click("[data-undo]")
        assert stages(page) == plain


@pytest.mark.integration   # a browser
def test_a_diagram_that_was_changed_is_kept_and_the_button_offers_the_types_states(hub):
    in_force(hub, ("type", errand()))
    with editing(hub, who="amara") as page:
        page.until(READY)
        page.click(card("s:doing"))
        page.click("#wf-panel [data-k=label] input")
        page.type("Under way")
        go(page, "[data-settings]")
        mine = model(page)["state"]
        assert "Under way" in mine[0]["label"]
        about(page, "Errand")
        assert model(page)["state"] == mine and page.run(f"!!{OWN}")
        page.until("document.querySelector('#wf-status').textContent.includes(\"are not Errand's states\")")
        page.run(f"{OWN}.click()")
        assert stages(page) == STATES and not page.run(f"!!{OWN}")
        done(page)
        assert "now the states of Errand" in page.run("document.querySelector('#wf-status').textContent")
        go(page, "[data-undo]")                              # one Done, one step: the type chosen goes back with the stages
        assert model(page)["state"] == mine and model(page)["record"] != "Errand"
        about(page, "Errand")
        assert model(page)["state"] == mine and page.run(f"!!{OWN}")


def test_a_workflow_that_records_go_on_with_is_not_warned_of_once_their_type_names_none(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE), ("type", LOAN), ("workflow", FLOW))
    ref = f"EquipmentLoan/{hub.create_record(M(hub, 'amara'), 'EquipmentLoan', {'item': 'ladder'})['id']}"
    in_force(hub, ("type", BARE))   # those made before keep the workflow, a new one follows none
    some = copy.deepcopy(FLOW)
    some["state"].insert(1, {"id": "checked", "label": "Being checked", "work": [
        {"id": "look", "title": "Look it over", "kind": "task", "fields": [{"name": "found", "type": "text"}]}]})
    some["edge"][0]["to"] = "checked"
    some["edge"].append({"id": "looked", "from": "checked", "to": "lent"})
    assert hub.records.read(*ref.split("/"))["meta"]["workflow"] == FLOW["id"]
    same, other = (check(server, token(hub, "jo"), x) for x in (some, {**some, "id": "another-way"}))
    assert same["ok"] and other["ok"]   # (one that cannot be read is warned of nothing)
    assert not [w for w in same["warnings"] if "two lines" in w]
    assert [w for w in other["warnings"] if "two lines" in w]
