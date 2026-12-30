"""A run that reaches an end ends for good, and a send-back resumes where it was sent.

The boatyard (tests/packs/neutral) has a job workflow whose ends (Done, Dropped) its type does not list as final. The
type is widened here to name the workflow in more states, as an organization's own might, and a way back is added
to the workflow: from the work in the yard back to the estimate's agreement."""

from builders import dms as dms_data
import json
from pathlib import Path

import pytest

from conftest import item_for, quiet
from nova.agents.runner import run_all_local
from test_core_is_neutral import NEUTRAL, yard  # noqa: F401  (the boatyard, built once)

ALL = ["estimating", "agreeing", "working", "done", "dropped"]


def _approved(hub, kind, source):
    una, finn = hub.member("una"), hub.member("finn")
    if kind == "type":
        p = hub.propose("type", una, source)
        hub.approve(finn, "type", json.loads(source)["id"], p["version"])
    else:
        p = hub.propose_workflow(una, source, "a way back")
        hub.approve_workflow(finn, json.loads(source)["id"], p["version"])


def _job_names(hub, when):
    """The Job type naming its workflow where ``when`` says."""
    doc = json.loads((Path(NEUTRAL) / "types" / "Job.json").read_text())
    doc["workflow"] = {"id": "yard-job", "when": when}
    _approved(hub, "type", json.dumps(doc))


def _with_a_way_back(hub):
    """The yard job with an edge from the work back to the agreement (a send-back), and a second dock office hand."""
    doc = json.loads((Path(NEUTRAL) / "workflows" / "yard-job.json").read_text())
    work = next(s for s in next(st for st in doc["state"] if st["id"] == "working")["work"] if s["id"] == "work")
    work["fields"][0]["outcomes"] = ["finished"]
    doc["edge"].append({"id": "rework", "label": "Send back to be agreed again", "from": "working", "to": "agreeing"})
    _approved(hub, "workflow", json.dumps(doc))
    hub.set_roles(hub.member("finn"), "una", ["yard-lead", "dock-office", "agent-sponsor"])


def _runs(hub, ref):
    return sorted(hub.db.runs.find({"workflow_id": "yard-job", "record": ref}), key=lambda r: r["created_at"])


def _job_at(hub, stage):
    """A job made by the hub's own hand in ``stage``, nothing walking it."""
    rec = hub.records.create("Job", {"resourceType": "Job", "holder": {"reference": _holder(hub)}, "what": f"Job {stage}",
                                     "stage": stage})
    return f"Job/{rec['id']}"


def _holder(hub):
    return f"Holder/{hub.records.search('Holder')[0]['id']}"


def test_a_job_that_reaches_an_end_its_type_does_not_list_as_final_is_not_walked_again(yard):  # noqa: F811
    hub, _ = yard
    _job_names(hub, f"record.stage in {ALL!r}")           # its workflow now starts in every stage, the ends too
    mel, bo = hub.member("mel"), hub.member("bo")
    holder = _holder(hub)
    job = hub.create_record(mel, "Job", {"holder": {"reference": holder}, "what": "Fit a new rudder", "stage": "estimating"})
    ref = f"Job/{job['id']}"
    run_all_local(hub, log=quiet)
    (run,) = _runs(hub, ref)
    hub.engine.complete(bo, item_for(hub, run, "estimate"), {"hours": 6, "summary": "Two coats"})
    hub.engine.decide(mel, item_for(hub, run, "agree"), "go-ahead", "Agreed on the phone")
    hub.engine.complete(bo, item_for(hub, run, "work"), {"hours": 8})
    assert hub.records.read("Job", job["id"])["stage"] == "done"
    assert [r["id"] for r in _runs(hub, ref)] == [run["id"]]      # the one run ended with the job: nothing began it again
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert not hub.db.items.find_one({"record": ref, "status": {"$in": ["open", "claimed"]}})


def test_a_type_that_starts_naming_a_workflow_picks_a_record_up_where_its_work_is_and_leaves_an_end_alone(yard):  # noqa: F811
    hub, _ = yard
    _job_names(hub, "record.stage == 'estimating'")
    working, done, dropped, estimating = (_job_at(hub, s) for s in ("working", "done", "dropped", "estimating"))
    _job_names(hub, f"record.stage in {ALL!r}")
    hub.db.set_setting(hub.WALKED, {})
    assert hub.walk_unwalked() == {"Job": 2}                       # the one at the start and the one with work in it
    assert _runs(hub, done) == [] and _runs(hub, dropped) == []   # an end has no pass to start
    assert hub.records.read(*done.split("/"))["stage"] == "done" and hub.records.read(*dropped.split("/"))["stage"] == "dropped"
    (run,) = _runs(hub, working)
    assert hub.records.read(*working.split("/"))["stage"] == "working"      # taken up where it is, not sent to the estimate
    assert hub.engine.run(run["id"])["steps"]["work"]["state"] == "active"
    assert item_for(hub, run, "work")
    (start,) = _runs(hub, estimating)
    assert hub.engine.run(start["id"])["steps"]["estimate"]["state"] in ("active", "pending", "done")
    assert hub.walk_unwalked() == {}


def test_a_send_back_to_an_earlier_status_resumes_there_and_the_person_picked_holds_the_work(yard):  # noqa: F811
    hub, _ = yard
    _job_names(hub, "record.stage in ['estimating', 'agreeing', 'working']")
    _with_a_way_back(hub)
    mel, bo, una = hub.member("mel"), hub.member("bo"), hub.member("una")
    job = hub.create_record(mel, "Job", {"holder": {"reference": _holder(hub)}, "what": "Strip the keel", "stage": "estimating"})
    ref = f"Job/{job['id']}"
    run_all_local(hub, log=quiet)
    (first,) = _runs(hub, ref)
    hub.engine.complete(bo, item_for(hub, first, "estimate"), {"hours": 6, "summary": "Two coats"})
    hub.engine.decide(mel, item_for(hub, first, "agree"), "go-ahead", "Agreed")
    hub.engine.complete(bo, item_for(hub, first, "work"), {"outcome": "rework"}, assign={"yard-job/agree": "una"})
    assert hub.records.read("Job", job["id"])["stage"] == "agreeing"
    again = [r for r in _runs(hub, ref) if r["id"] != first["id"]]
    assert hub.engine.run(first["id"])["status"] == "completed" and len(again) == 1
    (second,) = again
    assert second["status"] == "running" and second["ctx"]["run"]["previous"] == first["id"]
    assert second["steps"]["estimate"]["state"] == "skipped"        # resumed in the agreement: not screened and estimated again
    agree = hub.db.items.get(item_for(hub, second, "agree"))
    assert agree["assignee"] == "una"                                # the person picked holds the work in the new run


def test_a_released_document_revised_again_and_again_still_goes_round_one_run_a_revision(hub):
    """The document's revise loop (released, revise, draft, review, released) is not an end: each revision is the next run."""
    from conftest import M, make_doc
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve_module_code(amara, "dms")
    hub.install_module(rana, "dms")
    dms_data.build(hub)
    hub.set_roles(rana, "amara", [*amara["roles"], "document-controller"])
    amara = M(hub, "amara")
    from dmstree import MIME, office
    file = hub.add_file(rana, "Document", office("docx"), "Hand hygiene.docx", MIME["docx"])
    doc = make_doc(hub, rana, {"title": "Hand hygiene", "words": "Wash.", "keeper": "rana", "file": file})
    ref = f"Document/{doc['id']}"
    seen = []
    for round_ in range(2):
        (run,) = [r for r in hub.db.runs.find({"workflow_id": "dms-document", "record": ref, "status": "running"})]
        seen.append(run["id"])
        hub.update_record(rana, ref, {"status": "review"})
        i = item_for(hub, run, "approve")
        hub.engine.claim(amara, i)
        hub.engine.decide(amara, i, "approve")
        assert hub.records.read("Document", doc["id"])["status"] == "released"
        hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Wash longer"})   # revised: the loop's way back
        assert hub.engine.run(run["id"])["status"] == "completed"
    (last,) = [r for r in hub.db.runs.find({"workflow_id": "dms-document", "record": ref, "status": "running"})]
    assert last["id"] not in seen and last["ctx"]["run"]["previous"] == seen[-1]
    assert hub.records.read("Document", doc["id"])["revision"] == 3
