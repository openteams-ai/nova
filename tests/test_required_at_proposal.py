"""A record a workflow makes by itself is refused at every run when its type requires a field that nothing gives. That is
said when the workflow is proposed, and not first on Monday."""
import json
from pathlib import Path

import pytest
from conftest import M
from test_mcp_setup import check, on, text_of
from test_module_workflows import install
from test_sbir_empty_org import empty_of, person
from test_subtasks import TYPE, edge, state, task

from nova import workflows as wfmod
from nova.hub import Invalid

ROOT = Path(__file__).resolve().parent.parent
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}

REPORT = {"id": "Report", "label": "Sales report", "plural": "Sales reports", "title": "{name}",
          "field": [{"name": "name", "type": "string", "required": True},
                    {"name": "week", "label": "Week starting", "type": "date", "required": True},
                    {"name": "area", "type": "string"}]}


def flow(data=..., *, type="Report", **more):
    """A workflow that makes a report each Monday."""
    data = {"name": "The week"} if data is ... else data
    step = {"id": "make", "title": "Make it", "action": "record.create", "params": {"type": type, "data": data}}
    return json.dumps({"id": "weekly-report", "title": "Weekly report", "trigger": {"schedule": "weekly mon 07:00"},
                       "start": {"label": "On Monday", "do": [step]}, **more})


def put(hub, doc: dict):
    """A version of the type, approved."""
    hub.approve(M(hub, "amara"), "type", doc["id"], hub.propose("type", M(hub, "rana"), json.dumps(doc), "x")["version"])


def with_fields(*more, **said):
    return {**REPORT, "field": [*REPORT["field"], *more], **said}


def said(hub, source: str) -> list[str]:
    try:
        hub.check_workflow(source, member=M(hub, "rana"))
    except Exception as exc:  # noqa: BLE001 - every problem it has
        return exc.problems
    return []


def missing(problems: list[str]) -> list[str]:
    return [p for p in problems if "requires" in p]


@pytest.fixture
def town(hub):
    put(hub, REPORT)
    return hub


NEEDS = ("step make: a Sales report requires Week starting, and this step does not give it: give it here, or do not require "
         "it on the type")


def test_a_step_that_leaves_a_required_field_out_is_refused_at_the_proposal(town):
    assert said(town, flow()) == [NEEDS]
    with pytest.raises(Invalid) as refused:
        town.propose_workflow(M(town, "rana"), flow(), "x")
    assert refused.value.problems == [NEEDS]
    with pytest.raises(Invalid) as at_the_write:   # what it would have met on Monday
        town.create_record(NOVA, "Report", {"name": "The week"})
    assert at_the_write.value.problems == ["Sales report: Week starting is required"]


def test_several_fields_are_one_sentence(town):
    assert said(town, flow({})) == ["step make: a Sales report requires Name and Week starting, and this step does not give them: "
                                    "give them here, or do not require them on the type"]


@pytest.mark.parametrize("data", [
    {"name": "The week", "week": "2026-12-07"}, {"name": "The week", "week": "{{run.today}}"}, "{{input.report}}",
    {"name": "The week", "{{input.field}}": "2026-12-07"}],
    ids=["written out", "a placeholder", "the whole record a placeholder", "a field named by a placeholder"])
def test_what_is_or_may_be_given_is_not_said(town, data):
    assert missing(said(town, flow(data))) == []


@pytest.mark.parametrize("blank", ["", "  ", None, []])
def test_an_empty_value_gives_nothing(town, blank):
    assert missing(said(town, flow({"name": "The week", "week": blank}))) == [NEEDS]


def test_a_type_named_by_a_placeholder_or_an_abstract_one_is_left_to_the_run(town):
    assert missing(said(town, flow(type="{{input.kind}}"))) == []
    put(town, {**REPORT, "id": "AnyReport", "label": "Any report", "plural": "Any reports", "abstract": True})
    assert missing(said(town, flow(type="AnyReport"))) == []


def test_a_form_s_default_does_not_fill_a_record_a_workflow_makes(town):
    put(town, {**REPORT, "field": [REPORT["field"][0], {**REPORT["field"][1], "default": "today"}]})
    assert missing(said(town, flow())) == [NEEDS]


def test_required_unless_is_asked_of_what_is_given(town):
    put(town, {**REPORT, "field": [REPORT["field"][0], {**REPORT["field"][1], "required_unless": "record.area == 'none'"},
                                   REPORT["field"][2]]})
    assert missing(said(town, flow({"name": "a", "area": "none"}))) == []
    assert missing(said(town, flow({"name": "a", "area": "{{input.area}}"}))) == []   # not known until it runs
    assert missing(said(town, flow({"name": "a", "area": "north"}))) == [NEEDS]
    assert missing(said(town, flow({"name": "a"}))) == [NEEDS]


def test_the_state_nova_fills_is_not_asked_of_the_step_and_a_code_still_is(town):
    """A code made from the name is given only after the write has asked what is required."""
    put(town, {**REPORT, "id": "Coded", "label": "Coded report", "plural": "Coded reports", "field": [REPORT["field"][0],
               {"name": "status", "type": "choice", "choices": ["open", "done"], "required": True},
               {"name": "code", "type": "string", "key_code": True, "made_from": "name", "required": True}],
               "lifecycle": {"field": "status", "initial": "open", "states": ["open", "done"], "terminal": ["done"],
                             "transition": [{"from": "open", "to": "done", "label": "Finish"}]}})
    (problem,) = missing(said(town, flow({"name": "Alpha"}, type="Coded")))
    assert "requires Code, and" in problem
    with pytest.raises(Invalid) as at_the_write:
        town.create_record(NOVA, "Coded", {"name": "Alpha"})
    assert at_the_write.value.problems == ["Coded report: Code is required"]
    assert town.create_record(NOVA, "Coded", {"name": "Alpha", "code": "ALPHA"})["status"] == "open"


OWNED = 'owner = ["Space"]\n' + TYPE


def test_the_space_a_workflow_starts_in_is_not_asked_of_the_step(hub):
    hub.approve(M(hub, "amara"), "type", "Writeup", hub.propose("type", M(hub, "rana"), OWNED, "x")["version"])
    head = 'id = "pieces-flow"\ntitle = "Weekly"\nrecord = "Writeup"\n[trigger]\nschedule = "weekly mon 08:00"\n'
    body = ('[start]\nto = "draft"\nmakes = "open"\n[[start.do]]\nid = "open"\ntitle = "Open it"\naction = "record.create"\n'
            '[start.do.params]\ntype = "Writeup"\n[start.do.params.data]\ntitle = "The writeup"\n'
            + state("draft", task("piece", script=False)) + state("review") + edge("written", "draft", "review"))
    assert missing(said(hub, head + "in_spaces = true\n" + body)) == []
    (problem,) = missing(said(hub, head + body))
    assert problem.startswith("step open: a Writeup requires Belongs to, and this step does not give it")


def test_a_type_proposed_in_the_same_set_is_the_one_read(town):
    new = {**REPORT, "id": "Fresh", "label": "Fresh report"}
    got = town.check_together([{"kind": "type", "id": "Fresh", "source": json.dumps(new)},
                                                {"kind": "workflow", "id": "weekly-report", "source": flow(type="Fresh")}],
                              member=M(town, "rana"))
    assert [p for g in got for p in g["problems"]] == [NEEDS.replace("Sales", "Fresh")]


def test_what_is_in_force_is_read_as_before(town):
    assert town.check_workflow(flow(), approving=True) and town.check_workflow(flow(), legacy=True)


def test_new_record_must_give_what_the_record_requires(town):
    about = {"name": "about", "type": "reference", "target": ["Person"], "rel": "subject", "required": True}
    put(town, with_fields(about))
    doc = {"id": "report-on", "title": "Report on someone", "record": "Report", "new_record": {"name": "{{input.name}}"},
           "input": [{"name": "name", "type": "string"}], "start": {"label": "Begin", "do": [
               {"id": "told", "title": "Tell", "action": "notice.send", "params": {"to": "rana", "text": "Begun."}}]}}
    assert missing(said(town, json.dumps(doc))) == ["new_record: a Sales report requires Week starting, and new_record does not give "
                                                    "it: give it there, or do not require it on the type"]
    doc["new_record"]["week"] = "{{run.today}}"
    assert missing(said(town, json.dumps(doc))) == []


def test_the_chat_s_check_says_it_too(town):
    on(town)
    out = text_of(check(town, kind="workflow", id="weekly-report", text=flow()))
    assert NEEDS in out["problems"]


def test_a_type_that_makes_a_field_required_is_told_which_workflow_leaves_it_out(town):
    optional = {**REPORT, "field": [REPORT["field"][0], {**REPORT["field"][1], "required": False}]}
    put(town, optional)
    town.approve_workflow(M(town, "amara"), "weekly-report", town.propose_workflow(M(town, "rana"), flow(), "x")["version"])
    version = town.propose("type", M(town, "rana"), json.dumps(REPORT), "x")["version"]
    note = f"The Weekly report workflow would fail when it runs: {NEEDS}"
    assert note in town.impact("type", "Report", version)
    town.approve(M(town, "amara"), "type", "Report", version)   # a note, not a refusal
    assert town.workflow("weekly-report")
    again = town.propose("type", M(town, "rana"), json.dumps(with_fields({"name": "more", "type": "string"})), "x")["version"]
    assert note not in town.impact("type", "Report", again)   # it did before too


def test_the_shipped_workflows_pass(monkeypatch):
    """Every workflow of the core, the base organization, each shipped module and the overlay of this repository."""
    hub = empty_of(monkeypatch, ROOT / "overlays" / "openteams")
    person(hub, "amara", ["director"])
    person(hub, "rana", ["director"])
    for name in ("spaces", "tasks"):
        if name not in hub.installed_modules():
            install(hub, name)
    flows = {w["workflow"].id: w["workflow"] for w in hub.workflows()}
    for path in ROOT.glob("modules/*/workflows/*.json"):   # and those this organization leaves out, as their files say them
        wf = wfmod.parse(path.read_text())
        flows.setdefault(wf.id, wf)
    assert len(flows) > 20
    assert [f"{wid}: {p}" for wid, wf in flows.items() for p in hub._unfilled_problems(wf)] == []
