"""Work finishes on the version of its workflow it began on, a workflow in use is not retired, and a policy owner
can move stuck work to the version in force (docs/workflows.md, Change control). The boatyard is the test-only
neutral organization: Una and Finn are its policy owners, Bo a shipwright, Mel the dock office."""

import json

import pytest

from nova.hub import Denied, Invalid, NotFound
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)

SWEEP = json.dumps({"id": "yard-sweep", "title": "Yard sweep", "record": "Job",
                    "start": {"label": "Told", "do": [{"id": "note", "action": "context.set"}]}})


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _page(app, path, who="una"):
    code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, body.decode()


def _edit_job_workflow(hub, change):
    """Version 2 of the yard job workflow: its text as ``change`` (a function of the parsed JSON) leaves it, proposed by
    Una and approved by Finn."""
    una, finn = hub.member("una"), hub.member("finn")
    doc = json.loads(hub.workflow("yard-job")[1]["source"])
    change(doc)
    out = hub.propose_workflow(una, json.dumps(doc), "a change")
    hub.approve_workflow(finn, "yard-job", out["version"])
    return out["version"]


def _relabelled(edge_id, label):
    def change(doc):
        for e in doc["edge"]:
            if e["id"] == edge_id:
                e["label"] = label
    return change


def _words(rt):
    """What each edge's move says, by edge."""
    return {t["edge"]: t["label"] for t in rt.lifecycle["transition"] if t.get("edge")}


def test_a_record_in_a_run_keeps_the_moves_of_the_version_its_run_began_on(yard):  # noqa: F811
    hub, ids = yard
    ref = f"Job/{ids['Job']}"
    _edit_job_workflow(hub, _relabelled("go-ahead", "Approve it"))
    rec = hub.records.read("Job", ids["Job"])
    rt = hub.type_for(hub.record_type("Job"), rec)
    assert hub.db.runs.get(ids["run"])["version"] == 1 and rt.on_version == 1
    assert _words(rt)["go-ahead"] == "Go ahead"
    assert _words(hub.record_type("Job"))["go-ahead"] == "Approve it"          # a record with no run has the version in force
    assert hub.transition_screen(hub.member("una"), ref)["state"] == "estimating"
    hub.engine.cancel(hub.member("una"), ids["run"], "no longer needed")
    assert hub.type_for(hub.record_type("Job"), hub.records.read("Job", ids["Job"])).on_version is None


def test_the_record_page_of_a_record_in_a_run_draws_the_version_its_run_began_on(yard):  # noqa: F811
    hub, ids = yard
    _edit_job_workflow(hub, _relabelled("go-ahead", "Approve it"))
    wf = hub._own_workflow(hub.type_for(hub.record_type("Job"), hub.records.read("Job", ids["Job"])))
    assert {e["id"]: e["label"] for e in wf.shape["edges"]}["go-ahead"] == "Go ahead"
    assert {e["id"]: e["label"] for e in hub.workflow("yard-job")[0].shape["edges"]}["go-ahead"] == "Approve it"


def test_a_workflow_a_type_names_is_not_retired_and_the_refusal_says_what_to_change(yard):  # noqa: F811
    hub, ids = yard
    una = hub.member("una")
    with pytest.raises(Invalid) as exc:
        hub.retire(una, "workflow", "yard-job", "no longer used")
    said = str(exc.value)
    assert "the Yard job record type names it: change the type first" in said
    assert "run is open on it" in said or "runs are open on it" in said
    links = dict(hub.retire_blockers("workflow", "yard-job"))
    assert links["the Yard job record type names it: change the type first"] == "/define/types/Job"


def test_a_pending_retirement_shows_to_the_second_owner_and_once_approved_every_page_says_so(yard):  # noqa: F811
    hub, ids = yard
    una, finn = hub.member("una"), hub.member("finn")
    out = hub.propose_workflow(una, SWEEP, "a sweep")
    hub.approve_workflow(finn, "yard-sweep", out["version"])
    app = _app(hub)
    hub.retire(una, "workflow", "yard-sweep", "the sweep is not wanted")
    assert hub.waiting_approvals(una) == []
    waiting = hub.waiting_approvals(finn)
    assert [w["href"] for w in waiting] == ["/workflows/yard-sweep"]
    assert "Retiring the Yard sweep workflow" in waiting[0]["what"]
    code, page = _page(app, "/", "finn")
    assert code == 200 and "Retiring the Yard sweep workflow" in page
    code, page = _page(app, "/workflows/yard-sweep", "finn")
    assert "Waiting for a second policy owner" in page and "Approve and retire" in page
    code, page = _page(app, "/workflows/yard-sweep", "una")
    assert "Withdraw the proposal" in page and "Approve and retire" not in page
    with pytest.raises(Denied):
        hub.approve_retirement(una, "workflow", "yard-sweep")
    hub.approve_retirement(finn, "workflow", "yard-sweep")
    with pytest.raises(NotFound):
        hub.workflow("yard-sweep")
    gone = hub.workflow_retired("yard-sweep")
    assert gone["title"] == "Yard sweep" and gone["by"] == "finn"
    code, page = _page(app, "/workflows/yard-sweep")
    assert code == 200 and "This workflow was retired" in page
    code, page = _page(app, "/track")
    assert "Yard sweep" in page and "Workflow retired" in page


def test_a_workflow_that_comes_with_a_module_is_not_used_here_not_retired(yard):  # noqa: F811
    hub, ids = yard
    una, finn = hub.member("una"), hub.member("finn")
    out = hub.propose_workflow(una, SWEEP, "a sweep")
    hub.approve_workflow(finn, "yard-sweep", out["version"])
    hub.db.workflow_versions.update({"workflow_id": "yard-sweep", "status": "active"}, {"$set": {"module": "yard-tools"}},
                                    many=True)
    with pytest.raises(Invalid, match="comes with the yard-tools module, so it is not retired: say it is not used here"):
        hub.retire(una, "workflow", "yard-sweep", "not wanted")
    code, page = _page(_app(hub), "/workflows/yard-sweep")
    assert "comes with the yard-tools module" in page and "Propose stopping it" not in page \
        and ">Not used here</button>" in page


def test_a_workflow_a_module_provides_is_not_used_here_not_retired_even_as_the_overlays_own_copy(yard, monkeypatch):  # noqa: F811
    import dataclasses
    hub, ids = yard
    una, finn = hub.member("una"), hub.member("finn")
    out = hub.propose_workflow(una, SWEEP, "a sweep")
    hub.approve_workflow(finn, "yard-sweep", out["version"])  # stored under no module: the overlay's own copy of it
    assert not hub.db.workflow_versions.find_one({"workflow_id": "yard-sweep", "status": "active"}).get("module")
    tools = dataclasses.replace(hub.pack, id="yard-tools", kind="module", modules=[], data_classes=[], roles=[], members=[],
                                skills={}, type_sources={}, view_sources={}, block_sources={}, subjects=[],
                                workflow_sources={"yard-sweep": SWEEP})
    monkeypatch.setattr(hub.pack, "modules", [tools])
    with pytest.raises(Invalid, match="comes with the yard-tools module, so it is not retired: say it is not used here"):
        hub.retire(una, "workflow", "yard-sweep", "not wanted")


def test_a_page_of_records_reads_the_versions_their_runs_began_on_in_one_query(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    jobs = hub.records.search("Job", limit=None)
    assert len(jobs) >= 2
    _edit_job_workflow(hub, _relabelled("go-ahead", "Approve it"))
    asked = []
    for name in ("find", "find_one"):
        real = getattr(hub.db.runs, name)
        monkeypatch.setattr(hub.db.runs, name, lambda *a, _real=real, _n=name, **k: (asked.append(_n), _real(*a, **k))[1])
    with hub.definitions_read_once():
        hub.prefetch_run_versions(jobs)
        kinds = [hub.type_for(hub.record_type("Job"), j) for j in jobs]
        again = [hub.type_for(hub.record_type("Job"), j) for j in jobs]
    assert len(asked) == 1  # one query for the whole page, none for each row
    assert all(k.on_version == 1 for k in kinds) and [k.on_version for k in again] == [1] * len(jobs)  # the rule is unchanged
    assert all(_words(k)["go-ahead"] == "Go ahead" for k in kinds)  # the moves of the version the run began on


def test_a_policy_owner_moves_stuck_work_to_the_version_in_force_and_the_history_says_so(yard):  # noqa: F811
    hub, ids = yard
    una, bo = hub.member("una"), hub.member("bo")
    ref = f"Job/{ids['Job']}"
    with pytest.raises(Invalid, match="the one in force"):
        hub.move_run_to_version_in_force(una, ids["run"], "already there")
    _edit_job_workflow(hub, _relabelled("go-ahead", "Approve it"))
    app = _app(hub)
    code, page = _page(app, app.record_href(ref))
    assert code == 200 and "This work is on version 1" in page and "Move it to version 2" in page
    with pytest.raises(Denied):
        hub.move_run_to_version_in_force(bo, ids["run"], "not mine to move")
    new = hub.move_run_to_version_in_force(una, ids["run"], "the edit fixed it")
    assert new["version"] == 2 and new["record"] == ref and new["status"] == "running"
    old = hub.db.runs.get(ids["run"])
    assert old["status"] == "cancelled"
    moved = hub.track.list(limit=50)
    event = next(ev for ev in moved if ev["action"] == "run.moved_version")
    assert event["data"]["from_version"] == 1 and event["data"]["to_version"] == 2
    assert event["data"]["reason"] == "the edit fixed it" and event["actor"] == "una"
    stopped = next(ev for ev in moved if ev["action"] == "run.stopped" and ev["run_id"] == ids["run"])
    assert "version 1 to version 2" in stopped["data"]["reason"]
    assert hub.type_for(hub.record_type("Job"), hub.records.read("Job", ids["Job"])).on_version is None


def test_work_is_not_moved_to_a_version_that_has_no_state_for_where_the_record_is(yard):  # noqa: F811
    hub, ids = yard
    una, finn = hub.member("una"), hub.member("finn")
    job = ids["Job"]
    # the job's run is at estimating; the version in force starts it somewhere the record's state is not a state of
    doc = json.loads(hub.workflow("yard-job")[1]["source"])
    doc["state"] = [s for s in doc["state"] if s["id"] != "estimating"]
    doc["start"] = {"to": "agreeing"}
    doc["edge"] = [e for e in doc["edge"] if e["from"] != "estimating"]
    for w in (w for s in doc["state"] for w in s.get("work", [])):   # nothing reads the step that went with the state
        w["context"] = [c for c in w.get("context", []) if c != "estimate"]
    out = hub.propose_workflow(una, json.dumps(doc), "no estimating")
    hub.approve_workflow(finn, "yard-job", out["version"])
    assert hub.records.read("Job", job)["stage"] == "estimating"
    with pytest.raises(Invalid) as exc:
        hub.move_run_to_version_in_force(una, ids["run"], "try")
    said = str(exc.value)
    assert "has no “Estimating” state" in said and "its states:" in said and "To agree" in said
    assert hub.db.runs.get(ids["run"])["status"] == "running"       # nothing changed


def test_moved_work_keeps_its_start_input_its_picked_assignee_and_what_its_state_already_gave(yard):  # noqa: F811
    hub, ids = yard
    una, bo = hub.member("una"), hub.member("bo")
    run_id = ids["run"]
    old = hub.db.runs.get(run_id)
    hub.db.runs.set(run_id, {"ctx": {**old["ctx"], "input": {"job": "engine"}}})
    item = hub.db.items.find_one({"run_id": run_id, "status": {"$in": ["open", "claimed", "waiting"]}})
    assert item and item["step_id"] == "estimate"
    hub.db.items.set(item["id"], {"assignee": "bo"})  # the shipwright it was given to when it was set going
    hub.db.runs.set(run_id, {"steps": {**old["steps"], "estimate": {"state": "done", "by": "bo"}},
                             "ctx": {**old["ctx"], "input": {"job": "engine"}, "estimate": {"by": "bo", "price": 400}}})

    def two_tasks(doc):  # the version in force asks for a second thing in the same state
        state = next(x for x in doc["state"] if x["id"] == "estimating")
        state["work"].append({"id": "check", "title": "Check the estimate", "kind": "task",
                                "fields": [{"name": "ok", "type": "boolean"}]})
    _edit_job_workflow(hub, two_tasks)
    with pytest.raises(Invalid, match="say why"):
        hub.move_run_to_version_in_force(una, run_id, "  ")
    new = hub.move_run_to_version_in_force(una, run_id, "the edit fixed it")
    assert new["ctx"]["input"] == {"job": "engine"}  # the start form's input is still the run's
    assert new["ctx"]["estimate"] == {"by": "bo", "price": 400}  # what its state already gave is not asked again
    assert new["steps"]["estimate"]["state"] == "done"
    open_items = hub.db.items.find({"run_id": new["id"], "status": {"$in": ["open", "claimed", "waiting"]}})
    assert [i["step_id"] for i in open_items] == ["check"]
    kept = hub.db.runs.get(new["id"])
    assert kept["status"] == "running" and kept["version"] == 2
