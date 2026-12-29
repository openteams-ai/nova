"""An overlay may leave out workflows (and the types and views that exist only for them) of the modules it uses:
``"leave_out": {"workflows": [...], "types": [...], "views": [...]}`` in its pack.json. What is left out is never installed
(not active, not offered, started by nothing); another organization on the same module still has it. A reference to it from what
stays is skipped quietly where it says it is optional and is refused in words where it is not. An overlay upgrade that adds an
id to the list retires the version in force, through the reviewed pack upgrade, and keeps the runs, the records and the history.

The module here is invented (a yard: jobs, notes, and four small workflows); the real one is dms, in the last tests."""

import json
import shutil
from pathlib import Path

import pytest

from conftest import M, snapshot_hub
import station
from nova import pack as packmod, web_access
from nova.hub import Hub, Invalid, NotFound

OWNERS = ("lee", "kai")


def write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2))


def task_flow(wid: str, title: str) -> dict:
    """A workflow about a Job that stays running until somebody does its one task."""
    return {"id": wid, "title": title, "summary": "A small test workflow.", "record": "Job",
            "start": {"to": "doing", "label": "Asked"},
            "state": [{"id": "doing", "label": "Doing", "tone": "active",
                       "work": [{"id": "do", "title": "Do it", "kind": "task", "persons_only": True,
                                 "fields": [{"name": "note", "type": "text"}]}]},
                      {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
            "edge": [{"id": "finish", "from": "doing", "to": "done"}]}


def starting(wid: str, title: str, target: str, **params) -> dict:
    """A workflow about a Job whose one automation starts ``target`` (and nothing else)."""
    return {"id": wid, "title": title, "summary": "A small test workflow.", "record": "Job",
            "start": {"label": "Started", "do": [{"id": "begin", "title": f"Start {target}", "action": "workflow.start",
                                                  "params": {"workflow": target, **params}}]}}


def make_yard(modules: Path) -> Path:
    """The invented module: two types (a Job, a Note), four workflows (yard-job starts yard-survey if it is there, yard-close
    must start yard-audit) and a view of the notes."""
    d = modules / "yard"
    write(d / "module.json", {
        "module": {"requires_core": "1.21", "id": "yard", "name": "Yard", "version": "1", "summary": "A yard's jobs."},
        "schemes": [{"id": "yard-data", "name": "Yard", "record_types": ["Job", "Note"]}]})
    write(d / "types" / "Job.json", {
        "id": "Job", "label": "Job", "plural": "Jobs", "scheme": "yard-data", "extends": "Subject", "strict": True,
        "title": "{name}", "base": {"identifier": "serial", "contact": "phone", "responsible": False},
        "field": [{"name": "serial", "label": "Serial", "type": "string"}, {"name": "phone", "label": "Phone", "type": "string"},
                  {"name": "name", "label": "Name", "type": "string", "required": True, "match": True}]})
    write(d / "types" / "Note.json", {
        "id": "Note", "label": "Note", "plural": "Notes", "scheme": "yard-data", "title": "{text}",
        "field": [{"name": "text", "label": "Text", "type": "string", "required": True}]})
    write(d / "workflows" / "yard-survey.json", task_flow("yard-survey", "Survey a job"))
    write(d / "workflows" / "yard-audit.json", task_flow("yard-audit", "Audit a job"))
    write(d / "workflows" / "yard-job.json", starting("yard-job", "Run a job", "yard-survey", optional=True))
    write(d / "workflows" / "yard-close.json", starting("yard-close", "Close a job", "yard-audit"))
    write(d / "views" / "yard-notes.json", {
        "id": "yard-notes", "title": "Notes", "summary": "The notes.", "roles": ["yard-lead"], "nav": True,
        "widget": [{"kind": "count", "title": "How many", "type": "Note"}]})
    return d


TASKS = ("yard-survey", "yard-audit")   # the workflows that have a task for a person


def make_overlay(where: Path, leave_out: dict | None = None, name: str = "yardco") -> Path:
    d = where / name
    write(d / "pack.json", {
        "base": "base", "requires": ["yard"], **({"leave_out": leave_out} if leave_out is not None else {}),
        "organization": {"requires_core": "1.21", "id": name, "kind": "yard", "name": "Yard Co",
                         "timezone": "America/Halifax"},
        "groups": [{"id": "yard-lead", "name": "Yard lead", "description": "Runs the yard."}],
        "members": [{"id": "lee", "name": "Lee Fraser", "groups": ["yard-lead"], "owner": True},
                    {"id": "kai", "name": "Kai Murray", "groups": ["yard-lead"], "owner": True}],
        # the yard lead does everything: the module names no group, so the organization says who may do what
        "access": {"schemes": {"yard-data": {a: ["yard-lead"] for a in ("view", "create", "edit", "delete", "move")}},
                   "workflows": {w: {"start": ["yard-lead"], **({"exits": {"finish": ["yard-lead"]}} if w in TASKS else {})}
                                 for w in ("yard-survey", "yard-audit", "yard-job", "yard-close")},
                   "organization": {"policy_owner": ["yard-lead"], "member_admin": ["yard-lead"]}},
        "subjects": [{"type": "Job", "label": "Job", "plural": "Jobs", "path": "jobs"}]})
    return d


@pytest.fixture
def modules(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    d = tmp_path / "modules"
    d.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    make_yard(d)
    return d


def ids(hub, kind: str) -> set:
    if kind == "view":
        return {r["id"] for r in hub.db.records.find({"type": "View"}, fields=["id"])}
    table, col = hub.KINDS[kind]
    return set(hub.db[table].distinct(col))


def a_job(hub) -> str:
    made = hub.create_record(M(hub, "lee"), "Job", {"name": "Hull", "serial": "H-1", "phone": "555"})
    return f"Job/{made['id']}"


def runs_of(hub, wid: str, ref: str | None = None) -> list:
    return [r for r in hub.db.runs.find({"workflow_id": wid}) if ref is None or r["record"] == ref]


# ---- what is left out is never installed

def test_a_workflow_left_out_is_never_installed_and_the_ones_that_stay_are(tmp_path, modules):
    root = make_overlay(tmp_path, {"workflows": ["yard-survey"]})
    pack = packmod.load(str(root), run_code=False)
    assert pack.left_out == {"workflows": ["yard-survey"]}
    yard = next(m for m in pack.modules if m.id == "yard")
    assert sorted(yard.workflow_sources) == ["yard-audit", "yard-close", "yard-job"]    # read without it
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    assert "yard-survey" not in ids(hub, "workflow")           # not a row at all: not active, not retired
    assert {"yard-audit", "yard-close", "yard-job"} <= ids(hub, "workflow")
    with pytest.raises(NotFound):
        hub.workflow("yard-survey")
    assert hub.pack_problem is None


def test_another_organization_on_the_same_module_still_has_the_workflow(tmp_path, modules):
    root = make_overlay(tmp_path, None, "plainco")
    assert packmod.load(str(root), run_code=False).left_out == {}
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    assert "yard-survey" in ids(hub, "workflow") and hub._active_row("workflow", "yard-survey")


def test_what_is_left_out_is_not_offered_or_started_by_any_record_or_listener(tmp_path, modules):
    root = make_overlay(tmp_path, {"workflows": ["yard-survey"]})
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    ref = a_job(hub)
    assert "yard-survey" not in {w["workflow"].id for w in hub.workflows()}
    assert not hub.authz.read(obj="workflow:yard-survey", relation="starter")      # nobody may start it
    with pytest.raises(Exception) as caught:
        hub.engine.start(M(hub, "lee"), "yard-survey", record=ref)
    assert "yard-survey" in str(caught.value)
    assert runs_of(hub, "yard-survey") == []


def test_a_step_that_starts_a_left_out_workflow_and_says_optional_is_skipped_quietly(tmp_path, modules):
    """yard-job starts yard-survey if it is in force: here it is left out, so the run ends with the step saying so."""
    root = make_overlay(tmp_path, {"workflows": ["yard-survey"]})
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    ref = a_job(hub)
    run = hub.engine.start(M(hub, "lee"), "yard-job", record=ref)
    got = hub.engine.run(run["id"])
    assert got["status"] == "completed" and got["steps"]["begin"]["state"] == "done"
    assert got["ctx"]["begin"]["started"] is False and "not run in this organization" in got["ctx"]["begin"]["summary"]
    assert runs_of(hub, "yard-survey") == []


def test_the_same_step_starts_the_workflow_where_it_is_in_force(tmp_path, modules):
    root = make_overlay(tmp_path, None, "plainco")
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    ref = a_job(hub)
    hub.engine.start(M(hub, "lee"), "yard-job", record=ref)
    assert len(runs_of(hub, "yard-survey", ref)) == 1


# ---- what the overlay may not leave out

def refused(root, *words):
    with pytest.raises(ValueError) as caught:
        packmod.load(str(root), run_code=False)
    for w in words:
        assert w in str(caught.value), (w, str(caught.value))


def test_a_required_start_of_a_workflow_left_out_refuses_the_overlay_in_words(tmp_path, modules):
    root = make_overlay(tmp_path, {"workflows": ["yard-audit"]})
    refused(root, "yardco", "leave_out", "the workflow yard-close", "starts the workflow yard-audit",
            "optional")
    # left out together with the one that needs it, it is as the module intended
    ok = make_overlay(tmp_path, {"workflows": ["yard-audit", "yard-close"]}, "okco")
    assert packmod.load(str(ok), run_code=False).left_out == {"workflows": ["yard-audit", "yard-close"]}


def test_a_type_walked_by_a_workflow_left_out_refuses_the_overlay_unless_it_is_left_out_too(tmp_path, modules):
    note = modules / "yard" / "types" / "Note.json"
    doc = json.loads(note.read_text())
    doc["workflow"] = {"id": "yard-survey"}        # the one record type that has a workflow of its own here
    note.write_text(json.dumps(doc))
    refused(make_overlay(tmp_path, {"workflows": ["yard-survey"]}), "the type Note", "walked by the workflow yard-survey",
            "leave the type out too")
    both = make_overlay(tmp_path, {"workflows": ["yard-survey"], "types": ["Note"], "views": ["yard-notes"]}, "bothco")
    assert packmod.load(str(both), run_code=False).left_out["types"] == ["Note"]


def test_a_view_or_type_that_still_names_a_type_left_out_refuses_the_overlay(tmp_path, modules):
    refused(make_overlay(tmp_path, {"types": ["Note"]}), "the view yard-notes", "names the type Note")


@pytest.mark.parametrize("table,words", [
    ({"workflows": ["yard-surveyy"]}, ["no module or connector the organization uses brings a workflow 'yard-surveyy'",
                                       "did you mean 'yard-survey'"]),
    ({"types": ["Nope"]}, ["brings a type 'Nope'"]),
    ({"skills": ["x"]}, ["leave_out says 'skills'", "workflows"]),
    ({"workflows": "yard-survey"}, ["a list of ids"]),
    ("yard-survey", ["leave_out is a table"]),
])
def test_a_leave_out_that_names_nothing_a_module_brings_or_is_not_a_list_is_refused(tmp_path, modules, table, words):
    refused(make_overlay(tmp_path, table), *words)


def test_an_overlay_cannot_leave_out_what_it_defines_itself(tmp_path, modules):
    root = make_overlay(tmp_path, {"workflows": ["yard-survey"]})
    write(root / "workflows" / "yard-survey.json", task_flow("yard-survey", "The overlay's own survey"))
    refused(root, "the organization defines the workflow yard-survey itself")


# ---- an existing install: the upgrade retires it, keeps everything else

def test_an_overlay_upgrade_that_leaves_a_workflow_out_retires_it_and_keeps_its_runs_records_and_history(tmp_path, modules):
    root = make_overlay(tmp_path, None)
    state = tmp_path / "state"
    hub = Hub(state, pack=str(root))
    hub.install(str(root))
    ref = a_job(hub)
    note = hub.create_record(M(hub, "lee"), "Note", {"text": "Check the keel"})
    survey = hub.engine.start(M(hub, "lee"), "yard-survey", record=ref)       # a run under way when the upgrade comes
    assert hub._active_row("workflow", "yard-survey")["version"] == 1
    # the overlay's next version leaves out a workflow, a type and a view
    write(root / "pack.json", {**json.loads((root / "pack.json").read_text()),
                               "leave_out": {"workflows": ["yard-survey"], "types": ["Note"], "views": ["yard-notes"]}})
    hub = Hub(state)
    assert hub.pack_problem is None and hub.overlay_state()["differs"]  # on disk, not yet in force
    assert hub._active_row("workflow", "yard-survey")                # nothing changed before the upgrade
    plan = hub.leave_out_plan(packmod.load(hub._pack_path(), run_code=False))
    assert plan[0]["words"] == "retire workflow yard-survey (1 run under way: kept as they are)"
    assert plan[2]["words"] == "retire type Note (1 record of it: kept as they are)"
    assert [(p["kind"], p["id"]) for p in plan] == [("workflow", "yard-survey"), ("view", "yard-notes"), ("type", "Note")]
    hub.review_pack(M(hub, OWNERS[0]))
    out = hub.upgrade_pack(M(hub, OWNERS[1]))
    assert out["retired"] == ["workflow yard-survey", "view yard-notes", "type Note"]
    assert [r["id"] for r in out["in_flight"]] == ["yard-survey", "Note"] and out["in_flight"][0]["runs"] == 1
    for kind, did in (("workflow", "yard-survey"), ("view", "yard-notes"), ("type", "Note")):
        assert hub._active_row(kind, did) is None                    # no active version
        if kind == "view":                                           # a record: put aside, with its history
            assert hub.is_gone(hub.records.read(*hub.view_ref(did).split("/"))) and hub.db.record_versions.exists({"type": "View", "id": did})
            continue
        table, col = hub.KINDS[kind]
        assert [r["status"] for r in hub.db[table].find({col: did})] == ["retired"]   # and the history is still there
    assert hub.db.events.find_one({"action": "workflow.retired", "subject": "workflow:yard-survey"})
    assert not hub.authz.read(obj="workflow:yard-survey", relation="starter")
    # the run under way finishes as it started; the records are kept and readable
    assert hub.engine.run(survey["id"])["status"] == "running"
    assert hub.records.read("Note", note["id"])["text"] == "Check the keel"
    # after the restart the list is in force, and the module's plan does not bring the retired ones back
    hub = Hub(state)
    assert hub.pack_problem is None and hub.pack.left_out["workflows"] == ["yard-survey"]
    assert hub.leave_out_plan(hub.pack) == []                        # nothing more to retire
    plan = hub.module_plan("yard")
    shown = {x for k in ("new", "changed", "kept", "pending", "removed") for x in plan[k]}
    assert not [x for x in shown if "yard-survey" in x or "Note" in x or "yard-notes" in x], plan
    # a second upgrade has nothing to do for it
    with pytest.raises(Invalid):
        hub.upgrade_pack(M(hub, OWNERS[1]))


def test_the_overlay_upgrade_waits_for_the_module_code_it_needs_to_be_as_new_as_the_overlay_says(tmp_path, modules):
    """A module's code that skips what is left out is a later version of it: the overlay that leaves things out says it needs
    that version, and the upgrade that would retire them refuses until the module itself is upgraded."""
    root = make_overlay(tmp_path, None)
    state = tmp_path / "state"
    hub = Hub(state, pack=str(root))
    hub.install(str(root))
    doc = json.loads((modules / "yard" / "module.json").read_text())
    doc["module"]["version"] = "2"
    write(modules / "yard" / "module.json", doc)
    pack = json.loads((root / "pack.json").read_text())
    write(root / "pack.json", {**pack, "requires": ["yard>=2"], "leave_out": {"workflows": ["yard-survey"]}})
    hub = Hub(state)
    hub.review_pack(M(hub, "lee"))
    with pytest.raises(Invalid) as caught:
        hub.upgrade_pack(M(hub, "kai"))
    assert "yard 1 (needs 2 or later)" in str(caught.value) and "upgrade it first" in str(caught.value)
    assert hub._active_row("workflow", "yard-survey")             # nothing was retired
    hub.approve_module_code(M(hub, "lee"), "yard")
    hub.upgrade_module(M(hub, "kai"), "yard")
    out = hub.upgrade_pack(M(hub, "kai"))
    assert out["retired"] == ["workflow yard-survey"] and hub._active_row("workflow", "yard-survey") is None


def test_the_upgrade_of_the_module_does_not_propose_what_the_overlay_leaves_out(tmp_path, modules):
    root = make_overlay(tmp_path, {"workflows": ["yard-survey"]})
    hub = Hub(tmp_path / "state", pack=str(root))
    hub.install(str(root))
    doc = json.loads((modules / "yard" / "module.json").read_text())
    doc["module"]["version"] = "2"
    write(modules / "yard" / "module.json", doc)
    plan = hub.module_plan("yard")
    assert plan["new"] == [] and plan["removed"] == [] and not [x for x in plan["changed"] if "yard-survey" in x]
    assert "yard-survey" not in str(hub.module_plan("yard"))


def test_the_command_line_says_what_the_upgrade_would_retire_and_what_it_did(tmp_path, modules, capsys, monkeypatch):
    from nova import cli
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    root = make_overlay(tmp_path, None)
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--overlay", str(root)])
    hub = Hub(state)
    hub.engine.start(M(hub, "lee"), "yard-survey", record=a_job(hub))
    write(root / "pack.json", {**json.loads((root / "pack.json").read_text()), "leave_out": {"workflows": ["yard-survey"]}})
    capsys.readouterr()
    cli.main(["--state", str(state), "overlay", "status"])
    assert "would retire workflow yard-survey (1 run under way: kept as they are)" in capsys.readouterr().out
    cli.main(["--state", str(state), "overlay", "review", "--as", "lee"])
    cli.main(["--state", str(state), "overlay", "upgrade", "--as", "kai"])
    out = capsys.readouterr().out
    assert "retired: workflow yard-survey (the organization leaves it out)" in out
    assert "still under way: workflow yard-survey (1 run under way: kept as they are)" in out


# ---- the real module: document control (dms), left out of by the field station (tests/packs/station)

@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("station:leave-out", station.NAME, station.install_with_people)


LEFT_OUT = ("dms-training", "dms-training-ask", "dms-training-due", "dms-read-signed", "dms-periodic-review",
            "dms-template-fill")


def test_the_station_installs_without_the_six_and_keeps_the_review_and_release_of_documents(firm):
    assert firm.pack.left_out["workflows"] == sorted(LEFT_OUT)
    for wid in LEFT_OUT:
        assert not firm.db.workflow_versions.exists({"workflow_id": wid}), wid
    assert {"dms-document", "station-brief"} <= ids(firm, "workflow")
    assert "TrainingRecord" not in ids(firm, "type") and "dms-training" not in ids(firm, "view")
    assert {"Document", "DocumentSpace", "DocumentFolder"} <= ids(firm, "type") and "dms-documents" in ids(firm, "view")
    assert firm.view("base-trainingrecord-list") is None and firm.record_type("TrainingRecord") is None


def test_a_document_released_there_asks_nobody_to_read_it_and_says_so(firm):
    from conftest import item_for, make_doc
    from test_module_workflows import open_run
    ethan, priya = M(firm, "ethan"), M(firm, "priya")
    from dmstree import MIME, office
    file = firm.add_file(ethan, "Document", office("docx"), "Handling a visit.docx", MIME["docx"])
    made = make_doc(firm, ethan, {"title": "Handling a visit", "words": "Greet them.", "keeper": "ethan",
                                  "trainees": ["priya", station.LEAD], "file": file})
    ref = f"Document/{made['id']}"
    run = open_run(firm, "dms-document", ref)
    firm.update_record(ethan, ref, {"status": "review"})
    i = item_for(firm, run, "approve")
    firm.engine.claim(priya, i)
    firm.engine.decide(priya, i, "approve")
    assert firm.records.read("Document", made["id"])["status"] == "released"
    said = firm.engine.run(run["id"])["ctx"]["ask-trainees"]
    assert said["asked"] == [] and said["summary"] == "Training is not run in this organization: nobody was asked."
    assert not [r for r in firm.db.links.find({"to_ref": ref, "rel": "document"})]
    # the periodic review is not offered, and no sweep starts it
    assert {r["workflow_id"] for r in firm.engine.runs(record=ref)} <= {"dms-document", "follow-notice"}
