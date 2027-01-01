"""A record made in a state other than its first is asked all the move that leads there asks, whoever makes it and however, and so is
whoever writes the state of a record that is there without a move. The yard's dock passes have a move from any state for each thing a
move can ask; its jobs, walked by a workflow, have the gates. All of it is invented."""
import ast
import json
from pathlib import Path

import pytest
from conftest import M
from gates_yard import FIELDS, a_yard, job_flow, job_type
from test_gates_asked import KEEPER, a_job, api, form, ok, other_flow, stored, the_item, to_checking, use
from test_web import server, token  # noqa: F401 - server is a fixture

from nova import importer, mcp
from nova.hub import Denied, Invalid
from nova.shipped import NOVA

STATES = ["asked", "ready", "void", "filed", "sealed", "led", "dated", "counted", "closed", "torn", "seen"]
CHECKED = "I checked this pass"
ANYWHERE = {"from": ["*"]}
PASS = {
    "id": "DockPass", "key": "PASS", "label": "Dock pass", "plural": "Dock passes", "scheme": "passes", "strict": True, "title": "{what}",
    "field": [{"name": "what", "label": "What for", "type": "string", "required": True},
              {"name": "job", "label": "Job", "type": "reference", "target": ["Job"]},
              {"name": "holder", "label": "Berth holder", "type": "reference", "target": ["Holder"], "rel": "subject"},
              {"name": "due", "label": "Due", "type": "date"}, {"name": "hours", "label": "Hours", "type": "number"},
              {"name": "seen_by", "label": "Seen by", "type": "member"}, {"name": "seen_on", "label": "Seen on", "type": "date"},
              {"name": "bay", "label": "Bay", "type": "string", "path": "berth.bay"},
              {"name": "state", "label": "State", "type": "choice", "choices": STATES}],
    "lifecycle": {"field": "state", "initial": "asked", "gone": ["torn"], "transition": [
        {"from": ["asked"], "to": "ready", "label": "Get it ready"},
        {**ANYWHERE, "to": "void", "label": "Void it"},
        {**ANYWHERE, "to": "filed", "label": "File it", "sign": CHECKED},
        {"from": ["ready"], "to": "sealed", "label": "Seal it", "sign": "I sealed this pass"},
        {**ANYWHERE, "to": "led", "label": "Take it over", "only_by": {"roles": ["yard-lead"]}},
        {**ANYWHERE, "to": "dated", "label": "Date it", "asks": ["due"], "requires": ["due"]},
        {**ANYWHERE, "to": "counted", "label": "Count it", "check": [{"must": "record.hours > 0", "message": "say how many hours it is for"}]},
        {**ANYWHERE, "to": "closed", "label": "Close it", "by": "workflow"},
        {**ANYWHERE, "to": "torn", "label": "Tear it up"},
        {**ANYWHERE, "to": "seen", "label": "See it", "stamp": ["seen_by", "seen_on"]}]}}
SIGNED = f"a new dock pass starts as asked, not filed: it is moved there by 'File it', which is signed {CHECKED!r} by the person who moves it"


def the_job():
    """A job a person may put in for its check from any state, where its workflow has a way out to it from the first, and take back."""
    return job_type(field=FIELDS, workflow={"id": "yard-job", "when": "record.stage == 'asked'"}, lifecycle={
        **job_type()["lifecycle"], "transition": [{**ANYWHERE, "to": "checking", "label": "Put it in for its check"},
                                                  {"from": ["checking"], "to": "asked", "label": "Take it back"}]})


def the_yard(doc):
    """Passes are written by everybody of the yard, moved by its lead, its office and its desk, and deleted by its lead."""
    doc["schemes"].append({"id": "passes", "name": "Dock passes", "record_types": ["DockPass"]})
    all_ = ["yard-lead", "shipwright", "dock-office", "online-desk"]
    doc["access"]["schemes"]["passes"] = {"view": all_, "create": all_, "edit": all_, "delete": ["yard-lead"],
                                          "move": ["yard-lead", "dock-office", "online-desk"]}
    agent = next(m for m in doc["members"] if m["id"] == "yard-agent")
    agent["groups"], agent["profile"]["direct_writes"], agent["profile"]["max_risk"] = ["dock-office"], True, "high"
    doc["access"]["workflows"]["yard-issue"] = {"start": ["yard-lead"]}


def issue(action="record.create", **data):
    """A workflow about a job that makes a dock pass."""
    return other_flow("yard-issue", action, {"type": "DockPass", "data": {"what": "Out on the slip", **data}})


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "made", monkeypatch, key="made-in-a-state", job=the_job(), edit=the_yard,
                  files={"types/DockPass.json": PASS, "workflows/yard-issue.json": issue()})


def passes(hub) -> list[dict]:
    return hub.records.search("DockPass", limit=None)


def facts(hub):
    """Everything a refused record leaves as it was: none was made, none was told of, and no key was used up."""
    return (sorted(r["id"] for r in passes(hub)), hub.db.record_versions.count({"type": "DockPass"}),
            hub.db.events.count({"action": {"$in": ["record.created", "record.updated", "record.transitioned"]}}))


def by_code(hub, base, who, data):
    hub.create_record(M(hub, who), "DockPass", data)


def by_the_api(hub, base, who, data):
    api(hub, base, None, who, "POST", "/api/records/DockPass", data)


def by_an_import(hub, base, who, data):
    spec = {"type": "DockPass", "format": "csv", "columns": {n: n for n in data}}
    got = importer.run(hub, M(hub, who), json.dumps(spec), (",".join(data) + "\n" + ",".join(map(str, data.values())) + "\n").encode())
    if got["problems"]:
        raise Invalid("; ".join(got["problems"]))


MAKES = {"code": by_code, "the API": by_the_api, "an import": by_an_import}
# state -> who may not make a pass there, what they are told, and who may make it there with what
ASKS = {"void": ("bo", {}, "moving a dock pass", "mel", {}),
        "led": ("mel", {}, "only the yard lead group may move it to led", "una", {}),
        "dated": ("una", {}, "fill in Due", "una", {"due": "2026-11-20"}),
        "counted": ("una", {}, "say how many hours it is for", "una", {"hours": 2}),
        "closed": ("una", {}, "only a workflow makes a dock pass closed", None, {}),
        "torn": ("mel", {}, "putting a dock pass aside", None, {}),
        "ready": ("una", {}, "a new dock pass starts as asked, not ready", None, {}),
        "sealed": ("una", {}, "a new dock pass starts as asked, not sealed", None, {}),
        "filed": ("una", {}, SIGNED, None, {})}


@pytest.mark.parametrize("state", ASKS)
@pytest.mark.parametrize("how", MAKES)
def test_whoever_makes_a_record_in_a_state_is_asked_what_the_move_there_asks(hub, server, how, state):  # noqa: F811
    make, (who, has, words, may, then) = MAKES[how], ASKS[state]
    before = facts(hub)
    with pytest.raises((Denied, Invalid)) as e:
        make(hub, server, who, {"what": "Crane", "state": state, **has})
    said = str(e.value)
    assert words.lower() in (json.loads(said)["error"] if said.startswith("{") else said).lower(), said
    assert facts(hub) == before
    if may:
        make(hub, server, may, {"what": "Crane", "state": state, **then})
        assert [r["state"] for r in passes(hub)] == [state]


def test_a_move_from_anywhere_that_asks_nothing_is_open_to_whoever_may_move(hub):
    rec = hub.create_record(M(hub, "mel"), "DockPass", {"what": "Crane", "state": "void"})
    assert rec["state"] == "void" and rec["meta"]["versionId"] == "1"
    assert hub.create_record(M(hub, "bo"), "DockPass", {"what": "Crane"})["state"] == "asked"   # the first state is no move


def test_a_record_put_aside_as_it_is_made_says_why_and_there_is_nowhere_to_say_it(hub):
    before = facts(hub)
    with pytest.raises(Invalid, match="Say why it is deleted"):
        hub.create_record(M(hub, "una"), "DockPass", {"what": "Crane", "state": "torn"})
    assert facts(hub) == before


def test_the_move_a_record_is_made_by_stamps_it(hub):
    rec = hub.create_record(M(hub, "mel"), "DockPass", {"what": "Crane", "state": "seen"})
    assert rec["seen_by"] == "mel" and rec["seen_on"] == hub.engine.now().date().isoformat()
    with pytest.raises(Invalid, match="set by the move that stamps it"):
        hub.create_record(M(hub, "mel"), "DockPass", {"what": "Crane", "state": "seen", "seen_by": "bo"})


@pytest.mark.parametrize("who", ["yard-agent", "dock-portal"])
def test_an_agent_and_a_service_are_asked_it_too(hub, who):
    before = facts(hub)
    for state, words in (("filed", SIGNED), ("led", "only the yard lead group may move it to led"), ("dated", "fill in Due")):
        with pytest.raises((Denied, Invalid)) as e:
            hub.create_record(M(hub, who), "DockPass", {"what": "Crane", "state": state})
        assert words.lower() in str(e.value).lower()
    assert facts(hub) == before
    assert hub.create_record(M(hub, who), "DockPass", {"what": "Crane"})["state"] == "asked"


def test_a_form_a_box_and_a_tool_make_a_record_in_its_first_state_whatever_they_are_sent(hub, server):  # noqa: F811
    form(hub, server, None, "una", "/records/DockPass", what="By the form", state="filed")
    form(hub, server, None, "una", "/records/DockPass/add", _title="In the box", state="filed")
    ok(mcp.call_tool(hub, "organization", M(hub, "una"), "create_dockpass", {"what": "By a tool"}))
    assert sorted((r["what"], r["state"]) for r in passes(hub)) == [("By a tool", "asked"), ("By the form", "asked"), ("In the box", "asked")]
    tool = next(t for t in mcp.tools(hub, "organization", M(hub, "una")) if t["name"] == "create_dockpass")
    assert "state" not in tool["inputSchema"]["properties"]


# -------------------------------------------------------------------------------------------------- a workflow's step
def run_it(hub, flow, ref):
    use(hub, flow)
    run = hub.engine.run(hub.engine.start(M(hub, "una"), "yard-issue", record=ref)["id"])
    st = run["steps"]["go"]
    if st["state"] == "failed":
        raise Invalid(st["error"])
    assert st["state"] == "done", st


@pytest.mark.parametrize("action", ["record.create", "record.child"])
@pytest.mark.parametrize("state, words, then", [
    ("filed", SIGNED, None),
    ("sealed", "a new dock pass starts as asked, not sealed: it is moved there by 'Seal it', which is signed 'I sealed this pass'", None),
    ("dated", "fill in Due", {"due": "2026-11-20"}),
    ("counted", "say how many hours it is for", {"hours": 2})])
def test_a_workflows_step_is_asked_what_a_workflows_move_is(hub, action, state, words, then):
    ref = a_job(hub)
    before = facts(hub)
    with pytest.raises(Invalid) as e:
        run_it(hub, issue(action, state=state), ref)
    assert words in str(e.value) and facts(hub) == before, str(e.value)
    if then:
        run_it(hub, issue(action, state=state, **then), ref)
        assert [r["state"] for r in passes(hub)] == [state]


@pytest.mark.parametrize("action", ["record.create", "record.child"])
def test_a_step_may_name_a_field_by_its_path_as_the_editor_names_it(hub, action):
    run_it(hub, issue(action, **{"berth.bay": "C14"}), a_job(hub))
    assert [r["berth"] for r in passes(hub)] == [{"bay": "C14"}]


@pytest.mark.parametrize("state", ["ready", "led", "closed", "torn", "void"])
def test_and_makes_one_where_no_person_has_to(hub, state):
    """``ready`` is led to only from the first state, and not signed: the work was done before the record was. The rest are its moves,
    which are not limited to some people."""
    run_it(hub, issue(state=state), a_job(hub))
    assert [r["state"] for r in passes(hub)] == [state]


# --------------------------------------------------------------------------------------- the gates of its workflow
DUE = {"gate": "field-value", "field": "due", "is": "filled"}


@pytest.mark.parametrize("gate, who, has, words, may, then", [
    (DUE, "una", {}, "Due has to be filled in", "una", {"due": "2026-11-20"}),
    (KEEPER, "una", {"keeper": "bo"}, "only someone named in Keeper makes this move", "bo", {"keeper": "bo"}),
    ({"gate": "not-earlier", "wrote": True}, "una", {}, "whoever wrote or changed this record", None, {})])
def test_the_gates_of_the_way_out_of_the_first_state_are_asked(hub, gate, who, has, words, may, then):
    """As if it stood in its first state and took that way out at once: who makes it wrote it."""
    use(hub, job_flow([gate], "ask"))
    before = hub.db.records.count({"type": "Job"})
    with pytest.raises((Denied, Invalid)) as e:
        a_job_by(hub, who, stage="checking", **has)
    assert words in str(e.value), str(e.value)
    assert hub.db.records.count({"type": "Job"}) == before and not hub.db.runs.count({"workflow_id": "yard-job"})
    if may:
        assert stored(hub, a_job_by(hub, may, stage="checking", **then))["stage"] == "checking"


def a_job_by(hub, who, **data):
    holder = hub.create_record(M(hub, "mel"), "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    rec = hub.create_record(M(hub, who), "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull", **data})
    return f"Job/{rec['id']}"


# ------------------------------------------------------------------------------- what is brought in as it was, by name
def test_nova_brings_in_a_record_as_it_was_only_where_its_own_code_says_so(hub):
    before = facts(hub)
    with pytest.raises(Denied) as e:   # nobody is asked for Nova's own: but it has to say that it is
        hub.create_record(NOVA, "DockPass", {"what": "Crane", "state": "filed"})
    assert str(e.value) == SIGNED and facts(hub) == before
    assert hub.create_record(NOVA, "DockPass", {"what": "Crane", "state": "filed"}, as_it_was=True)["state"] == "filed"


def test_an_upgrade_writes_a_record_as_it_was(hub):
    hub._upgrading = True   # as Hub.run_upgrades says it, while the code of a module's upgrade runs
    try:
        assert hub.create_record(NOVA, "DockPass", {"what": "Crane", "state": "filed"})["state"] == "filed"
    finally:
        hub._upgrading = False


# who makes a record beside Hub.create_record, and why nobody can ask one of them for a record in a state of their choice. A new one goes
# through create_record, or says so here
STORES = {("nova/approved.py", "put"): "what an organization begins with, in force: nobody but Nova gives it",
          ("nova/definition_records.py", "DefinitionRecordsMixin._make_definition_records"): "the records of definitions, as their versions say",
          ("nova/module_records.py", "ModuleRecordsMixin._keep_records_of"): "the records of modules, as they are installed",
          ("nova/hub.py", "Hub.convert_record"): "an upgrade's, and change_kind's, which refuses another state",
          ("nova/hub.py", "Hub.create_record"): "the one that asks",
          ("nova/people.py", "PeopleMixin._write_member_record"): "a member's record, as their account says",
          ("nova/setup_space.py", "SetupSpaceMixin._setup_space_ready"): "the one space that holds the definitions",
          ("nova/view_records.py", "ViewRecordsMixin.carry_views"): "the views of an older organization, as they were in force: a view has no states"}
AS_IT_WAS = {("nova/shipped.py", "ShippedRecordsMixin._ship_one"): "what a module ships"}


def callers(wanted):
    """Every function of Nova and its modules with a call that ``wanted`` says yes to, as (file, its name with its class)."""
    root, out = Path(__file__).parent.parent, set()
    for path in sorted([*(root / "nova").rglob("*.py"), *(root / "modules").rglob("*.py")]):
        def walk(node, names, at=str(path.relative_to(root))):
            for child in ast.iter_child_nodes(node):
                named = isinstance(child, (ast.FunctionDef, ast.ClassDef))
                if isinstance(child, ast.Call) and wanted(child):
                    out.add((at, ".".join(names)))
                walk(child, [*names, child.name] if named else names)
        walk(ast.parse(path.read_text()), [])
    return out


def test_nothing_else_makes_a_record_beside_the_one_that_asks():
    makes = lambda c: (isinstance(c.func, ast.Attribute) and c.func.attr in ("create", "create_many")  # noqa: E731
                       and ast.unparse(c.func.value).split(".")[-1] == "records")
    assert callers(makes) == set(STORES)
    assert callers(lambda c: any(k.arg == "as_it_was" for k in c.keywords)) == set(AS_IT_WAS)


# ------------------------------------------------------------------------------------- a state written without a move
def written(hub, base, who, ref, state):
    hub.update_record(M(hub, who), ref, {"state": state})


def written_by_the_api(hub, base, who, ref, state):
    api(hub, base, None, who, "PATCH", f"/api/records/{ref}", {"state": state, "_version": stored(hub, ref)["meta"]["versionId"]})


def written_by_an_import(hub, base, who, ref, state):
    spec = {"type": "DockPass", "format": "csv", "match": "id", "on_match": "update", "columns": {"id": "id", "state": "state"}}
    got = importer.run(hub, M(hub, who), json.dumps(spec), f"id,state\n{ref.split('/')[1]},{state}\n".encode())
    if got["problems"]:
        raise Invalid("; ".join(got["problems"]))


@pytest.mark.parametrize("write", [written, written_by_the_api, written_by_an_import])
def test_a_state_written_without_a_move_is_the_move_lists_too(hub, server, write):  # noqa: F811
    ref = f"DockPass/{hub.create_record(M(hub, 'bo'), 'DockPass', {'what': 'Crane'})['id']}"
    hub.update_record(M(hub, "bo"), ref, {"what": "Crane and slip"})   # who may edit it does
    before = stored(hub, ref)
    with pytest.raises((Denied, Invalid)) as e:
        write(hub, server, "bo", ref, "ready")
    assert "moving a dock pass" in str(e.value) and stored(hub, ref) == before, str(e.value)
    write(hub, server, "mel", ref, "ready")
    assert stored(hub, ref)["state"] == "ready"


def test_a_state_written_without_a_move_is_of_who_holds_the_work_that_makes_it(hub):
    flow = job_flow()
    flow["state"][1]["work"] = [{"id": "check", "title": "Look it over", "kind": "task", "fields": [{"name": "note", "type": "text"}],
                                 "moves": ["asked"]}]
    use(hub, flow)
    ref = to_checking(hub)
    it = the_item(hub, ref, "check")
    if it["status"] != "claimed":
        hub.engine.claim(M(hub, "bo"), it["id"])
    for move in (lambda: hub.move_record(M(hub, "mel"), ref, "asked"), lambda: hub.update_record(M(hub, "mel"), ref, {"stage": "asked"})):
        with pytest.raises(Denied, match="'Look it over' is assigned to Bo Zwicker"):
            move()
    assert stored(hub, ref)["stage"] == "checking"
