"""The library of gates in the browser (#603): its list and the page of each gate, with where it is used; the form an organization
writes its own gate in; what the workflow editor is given to pick gates from; and a way out's gates on the workflow's page."""
import json
import re

import pytest
from conftest import M
from gates_yard import FIELDS, a_task, a_yard, job_flow, job_type
from test_gates_asked import use
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture

from nova.web.server import App

KEEPER, LEAD = {"gate": "named-in", "fields": ["keeper"]}, {"gate": "in-group", "groups": ["yard-lead"]}
HAND = [{"from": ["asked"], "to": "checking", "label": "Take it in", "only_by": {"fields": ["keeper"], "roles": ["yard-lead"]},
         "check": [{"must": "record.hours", "message": "Say how long it takes."}]}]


def the_yard(doc):
    """A scheme only the yard lead reads, for a field the others are not to know of; and one way out with a list of its own."""
    doc["schemes"].append({"id": "books", "name": "Books", "record_types": []})
    doc["access"]["schemes"]["books"] = {k: ["yard-lead"] for k in ("view", "create", "edit", "delete", "move")}
    doc["access"]["workflows"]["yard-job"]["exits"] = {"back": ["dock-office"]}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    job = job_type(field=[*FIELDS, {"name": "payer", "label": "Payer", "type": "member", "scheme": "books"}],
                   lifecycle={**job_type()["lifecycle"], "transition": HAND})
    return a_yard(tmp_path_factory.getbasetemp() / "pages", monkeypatch, key="gates-pages", job=job, edit=the_yard)


def text_of(page):
    return " ".join(re.sub(r"<[^>]+>", " ", page.split("<main", 1)[-1]).split())


# ------------------------------------------------------------------------------------------------------------- the library
def test_the_library_says_what_each_gate_asks_and_where_it_is_used(hub, server):  # noqa: F811
    flow = job_flow([KEEPER, {"any": [LEAD]}])
    flow["state"][2]["work"] = [a_task("work", persons_only=True)]
    use(hub, flow)
    code, page = call(server, "GET", "/records/GateDefinition", token(hub, "bo"))
    rows = {m[1]: m[2] for m in re.finditer(r'<tr><td><a href="/define/gates/([\w-]+)">(.*?)</tr>', page, re.S)}
    assert code == 200 and len(rows) == 12 and "Used on" in page
    assert '<a href="/workflows/yard-job">Yard job: Pass</a>' in rows["named-in"] and "Yard job: Pass" in rows["in-group"]
    assert "Yard job: Work" in rows["a-person"] and "nowhere yet" in rows["signed"]   # said in the older words, it is the same gate
    code, page = call(server, "GET", "/define/gates/named-in", token(hub, "bo"))
    said = text_of(page)
    assert code == 200 and "Asks about who makes the move For any record Is set to Fields: a field Otherwise it says Only a person named on the record" in said
    assert "Used on Yard job: Pass" in said and "Propose a change" not in said


def fill(**over):
    return {"title": "Its keeper agrees", "id": "", "types": "Job", "about": "person", "must": "record.keeper == me",
            "message": "Only its keeper may make this move.", "summary": "", "kept": "{}", "note": "the keeper signs off", **over}


def test_an_own_gate_is_written_in_a_form_approved_and_shown(hub, server):  # noqa: F811
    una, finn = token(hub, "una"), token(hub, "finn")
    code, page = call(server, "GET", "/define/gates/new", una)
    assert code == 200 and all(f'name="{n}"' in page for n in ("title", "id", "types", "about", "must", "message", "note")) and 'name="source"' not in page
    assert 'data-pick-row="Any record"' in page and 'data-pick-row="Yard job"' in page
    assert 'name="source"' in call(server, "GET", "/define/gates/new?as=json", una)[1]
    call(server, "POST", "/define/gates/propose", una, form=fill())
    assert hub.gate("its-keeper-agrees") is None
    call(server, "POST", "/define/gates/its-keeper-agrees/1/approve", finn, form={})
    g = hub.gate("its-keeper-agrees")
    assert (g.title, g.types, g.about, g.must, g.message) == ("Its keeper agrees", ["Job"], "person", "record.keeper == me", "Only its keeper may make this move.")
    said = text_of(call(server, "GET", "/define/gates/its-keeper-agrees", una)[1])
    assert "In force: v1" in said and "For Yard job Holds when" in said and "record.keeper == me" in said and "Used on nowhere yet" in said


def test_a_mistake_in_the_form_is_said_and_what_was_written_is_kept(hub, server):  # noqa: F811
    una = token(hub, "una")
    code, page = call(server, "POST", "/define/gates/propose", una, form=fill(must="record.keepr == me"))
    assert "It was not saved" in page and "has no field" in page and "did you mean" in page and "keeper" in page
    assert ">record.keepr == me</textarea>" in page and 'value="Its keeper agrees"' in page and 'value="the keeper signs off"' in page
    assert re.search(r'value="Job" checked', page) and re.search(r'value="person" required checked', page)
    assert hub.definition_versions("gate", "its-keeper-agrees") == []


def test_a_change_keeps_what_the_form_has_no_control_for(hub, server):  # noqa: F811
    una, finn = token(hub, "una"), token(hub, "finn")
    source = {"id": "calm", "title": "It is calm", "remark": "Asked for in March", "about": "record", "types": ["Job"], "must": "record.insured", "message": "Wait."}
    call(server, "POST", "/define/gates/propose", una, form={"source": json.dumps(source), "note": "first"})
    call(server, "POST", "/define/gates/calm/1/approve", finn, form={})
    page = call(server, "GET", "/define/gates/calm/edit", una)[1]
    kept = re.search(r'name="kept" value="([^"]*)"', page)[1].replace("&quot;", '"')
    assert json.loads(kept) == {"remark": "Asked for in March"} and 'name="did" value="calm"' in page and 'name="id"' not in page
    call(server, "POST", "/define/gates/propose", una, form=fill(did="calm", title="It is calm", about="record", must="record.insured", message="Wait for it.", kept=kept))
    assert json.loads(hub.definition_versions("gate", "calm")[0]["source"]) == {**source, "message": "Wait for it."}


# --------------------------------------------------------------------------------------------- what the editor picks from
def test_the_editor_is_given_the_gates_of_each_type_and_who_takes_a_way_out_now(hub):
    app = App(hub, dev=False)
    got = app.gate_catalog(M(hub, "una"), "yard-job")
    by_id = {g["id"]: g for g in got["list"]}
    assert len(by_id) == 12 and "Job" in by_id["named-in"]["for"] and [i for i, g in by_id.items() if g["work"]] == ["a-person", "not-earlier"]
    assert ["at-least", "is at least"] in by_id["field-value"]["settings"][1]["choices"]
    assert got["groups"]["yard-lead"] == "Only the Yard lead group" and got["own"] == {"back": "Dock office"}
    assert got["move"]["Job"] == "yard jobs" and got["access"] == "/workflows/yard-job/access"   # no group: the space says who
    fields = {f["name"]: f for f in got["fields"]["Job"]}
    assert fields["keeper"]["only"] == "Only the keeper" and fields["paint"]["choices"] == [["red", "red"], ["blue", "blue"]]
    assert "stage" not in fields and "only" not in fields["due"]   # the state is the way out's own from and to
    assert got["also"]["Job"] == [{"from": ["asked"], "to": "checking", "says": ["Made by hand: Only the keeper, or only the Yard lead group", "Say how long it takes"]}]
    assert app.gate_catalog(M(hub, "una"), None)["own"] == {}


def test_the_editor_is_given_the_people_every_record_names_and_their_managers(hub):
    got = App(hub, dev=False).gate_catalog(M(hub, "bo"), None)["fields"]["Job"]
    people = {f["name"]: f for f in got if f.get("through")}
    assert {n: f["only"] for n, f in people.items()} == {
        "assignee": "Only the assignee", "reporter": "Only the reporter", "assignee.manager": "Only the assignee's manager",
        "reporter.manager": "Only the reporter's manager"}
    assert people["reporter.manager"]["label"] == "Reporter's manager" and {f["type"] for f in people.values()} == {"member"}
    hub.check_workflow(json.dumps(job_flow([{"gate": "named-in", "fields": list(people)}])))   # what is offered may be proposed


def test_a_field_the_reader_may_not_see_is_not_offered_and_the_access_page_only_to_who_reads_it(hub):
    app = App(hub, dev=False)
    lead, bo = app.gate_catalog(M(hub, "una"), "yard-job"), app.gate_catalog(M(hub, "bo"), "yard-job")
    names = lambda got: {f["name"] for f in got["fields"]["Job"]}  # noqa: E731
    assert names(lead) - names(bo) == {"payer"} and bo["access"] == ""


def test_the_check_says_each_gate_in_words_and_where_one_is_wrong(hub, server):  # noqa: F811
    model = job_flow([KEEPER, {"gate": "in-group"}])
    res = json.loads(call(server, "POST", "/api/workflows/check", token(hub, "una"), body={"model": model})[1])
    assert res["gate_words"]['{"gate":"named-in","fields":["keeper"]}'] == "Only the keeper"
    at = next(w for p, w in zip(res["problems"], res["places"]) if "in-group" in p)
    assert at == {"at": ["edge", 1], "field": "gates", "gate": "in-group"}
    page = call(server, "GET", "/workflows/yard-job/edit", token(hub, "una"))[1]
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S)[1])
    assert boot["gate_words"] == {} and boot["catalog"]["gates"]["own"] == {"back": "Dock office"}


def test_the_workflows_page_says_the_gates_of_a_way_out(hub):
    use(hub, job_flow([KEEPER, {"any": [LEAD, {"gate": "field-value", "field": "due", "is": "filled"}]}]))
    panel = App(hub, dev=False).flow_details(hub.workflow("yard-job")[0])["edges"]["pass"]
    items = next(s for s in panel["sections"] if s["h"] == "Gates, conditions and checks")["items"]
    assert items[:2] == [{"k": "Gate", "t": "Only the keeper"}, {"k": "Gate", "t": "Any one of these: Only the Yard lead group; Due is filled in"}]
