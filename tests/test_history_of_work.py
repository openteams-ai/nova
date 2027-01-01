"""A record's history tab, told in words: work its run left open (stopped with the run, no longer needed, held for a
sponsor, open since an earlier stage), why a run was cancelled, an answer an agent gave that Nova refused, and what a
workflow's move did and did not change. The made-up work is the job (``test_rules.JOB``), a visit and a parts order of
the workshop."""

import html
import re

import pytest

from conftest import M, item_for, set_access
from nova.agents.runner import AgentRunner, HttpClient
from nova.hub import Invalid
from test_journey import _visit
from test_rules import JOB, JOB_FLOW, _high_risk_reorder, _job, _own_run, _type
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture


def _walked_jobs(hub, flow: str = JOB_FLOW, job: str = JOB):
    """The Job type, walked by ``flow`` (job-flow) while it is open."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    _type(hub, job.format(top=""), "Job")
    hub.approve_workflow(amara, "job-flow", hub.propose_workflow(rana, flow, "jobs")["version"])
    _type(hub, job.format(top='workflow = { id = "job-flow", when = "record.status == \'open\'" }'), "Job")


def _history(server, hub, ref, who="amara") -> str:
    page = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", token(hub, who))[1]
    return page.split('<section id="journey"', 1)[1].split("</section>", 1)[0]


def _stage(journey: str, label: str) -> str:
    """The HTML of the stage of the history headed ``label``."""
    for part in journey.split('<li class="jr-stage')[1:]:
        if f">{label}</" in part.split("</summary>", 1)[0] or label in html.unescape(re.sub(
                r"<[^>]+>", " ", part.split("</summary>", 1)[0])):
            return part
    raise AssertionError(f"no stage {label}")


# ------------------------------------------------------------------------------------------------ stopped work
def test_work_left_open_when_its_run_was_cancelled_stays_in_the_stage_it_was_cancelled_in(hub, server):
    """The run is cancelled while its work is open (and says why); the record goes on by hand. The work is told in
    the stage it was stopped in, as not done because its work was stopped, never at the foot under the stage the
    record has since reached; the run's own line says it was cancelled and why."""
    _walked_jobs(hub)
    ref, run = _job(hub)
    amara = M(hub, "amara")
    hub.engine.cancel(amara, run["id"], "wrong shop")
    hub.update_record(amara, ref, {"status": "doing"})
    hub.update_record(amara, ref, {"status": "done", "outcome": "Fixed", "hours": 2})
    j = hub.record_journey(amara, ref)
    assert [st["label"] for st in j["stages"]] == ["Open", "Doing", "Done"]
    stopped = [(st["label"], ln["status"]) for st in j["stages"] for ln in st["lines"]
               if ln["kind"] == "work" and ln["title"] == "Do the work"]
    assert stopped == [("Open", "cancelled")]  # not at the foot, where it would read as left undone by what followed
    journey = _history(server, hub, ref)
    work = _stage(journey, "Open").split('<li class="jr-line jr-work', 1)[1].split("</li>", 1)[0]
    assert "<b>Do the work</b>" in work and "not done: its work was stopped" in work
    assert "Do the work" not in _stage(journey, "Done")
    note = html.unescape(_stage(journey, "Open"))
    assert "“Do the job” was cancelled: wrong shop" in note  # the run's line says why


WITHDRAWN_FLOW = JOB_FLOW.replace('moves = ["doing"]\n', 'moves = ["doing"]\nwhen = "record.status == \'open\'"\n', 1)


def test_work_the_record_moved_out_from_under_is_told_as_no_longer_needed(hub, server):
    """A step that holds only while the record is where it was is withdrawn when the record moves on by hand (it is
    nobody's to do any more): its line says it is no longer needed."""
    assert WITHDRAWN_FLOW != JOB_FLOW
    _walked_jobs(hub, WITHDRAWN_FLOW)
    ref, run = _job(hub)
    amara = M(hub, "amara")
    hub.update_record(amara, ref, {"status": "doing"})
    assert hub.engine.run(run["id"])["steps"]["work"]["state"] == "skipped"
    line = [ln for st in hub.record_journey(amara, ref)["stages"] for ln in st["lines"] if ln["kind"] == "work"]
    assert [(ln["title"], ln["status"]) for ln in line] == [("Do the work", "withdrawn")]
    work = _history(server, hub, ref).split('<li class="jr-line jr-work', 1)[1].split("</li>", 1)[0]
    assert "<b>Do the work</b>" in work and "no longer needed" in work and "jr-withdrawn" in work


def test_work_a_sponsor_has_yet_to_approve_says_it_waits_for_approval(hub, server):
    """An agent's answer to high-risk work is held for its sponsor: the history says it waits for approval, who is
    holding it, and is still there until the sponsor decides."""
    run, hold = _high_risk_reorder(hub)
    ref = hub.engine.run(run["id"])["record"]
    page = follow(server, f"/records/{ref}?tab=history&hv=stages", token(hub, "amara"))[1]
    journey = page.split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    work = [x for x in journey.split('<li class="jr-line jr-work')[1:] if "Prepare the reorder" in x][0].split("</li>")[0]
    assert "jr-held" in work and "waiting for approval" in work
    hub.engine.decide(M(hub, "amara"), hold, "approve", "fine")
    page = follow(server, f"/records/{ref}?tab=history&hv=stages", token(hub, "amara"))[1]
    journey = page.split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    assert "waiting for approval" not in journey


def test_work_open_in_an_earlier_stage_says_where_it_began_and_who_it_waits_for(hub, server):
    """A visit's last piece of work opened when the visit began, and is still open after the customer stepped out:
    in the stage the record is in now, the line says it is to do, for whom, that no one has taken it, and where it
    began."""
    run, ref = _visit(hub)
    journey = _history(server, hub, ref)
    stage = html.unescape(_stage(journey, "Customer stepped out"))
    work = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", stage.split('<li class="jr-line jr-work', 1)[1].split("</li>", 1)[0]))
    assert "End the visit : to do, for the Technician group, no one has taken it, open since In progress" in work


# ------------------------------------------------------------------------------------------------ an answer refused
def test_an_answer_an_agent_gave_that_nova_refused_is_told_under_its_work_with_why(hub, server):
    """A draft that claims a signature fails the work's check: it stays on the track and in the history under the
    work it was for, as the agent's first answer refused, with the reason; the answer taken after it is the work."""
    run, ref = _visit(hub, upto="in-progress")
    amara, scribe = M(hub, "amara"), M(hub, "scribe-agent")
    hub.engine.complete(amara, item_for(hub, run, "end"), {"transcript": "x" * 50, "visit_type": "minor", "minutes": 10})
    draft = item_for(hub, run, "draft")
    claimed = {"subjective": "Fan noise.", "plan": "Replace the bearing.\n\nElectronically signed by Amara Okafor."}
    with pytest.raises(Invalid):
        hub.engine.complete(scribe, draft, claimed)
    (ev,) = hub.db.events.find({"action": "item.answer_refused", "subject": f"item:{draft}"})
    assert ev["actor"] == "scribe-agent" and ev["data"]["attempt"] == 1
    journey = _history(server, hub, ref)
    work = [x for x in journey.split('<li class="jr-line jr-work')[1:] if "jr-refused" in x][0]
    said = html.unescape(work.split('class="jr-refused', 1)[1].split("</span>", 1)[0])
    assert "Nova refused Scribe agent’s first answer at " in said
    assert "claims a signature; drafts are signed by a technician, in the sign step" in said
    # the second refusal of the same work is its second answer
    with pytest.raises(Invalid):
        hub.engine.complete(scribe, draft, claimed)
    said = html.unescape(_history(server, hub, ref))
    assert "Nova refused Scribe agent’s second answer at " in said
    # a person's refused answer is not one of these: it is told to them, not kept
    assert len(list(hub.db.events.find({"action": "item.answer_refused", "subject": f"item:{draft}"}))) == 2
    # one with no reasons and no one named still reads as a refusal, in the hub's words
    from nova.web.server import App
    app = App(hub, dev=False)
    out = html.unescape(app._refusal_html({"at": "2026-12-01T10:00:00Z", "attempt": 3}))
    assert out.startswith('<span class="jr-refused muted small">Nova refused the agent’s third answer at ')
    assert out.endswith("it did not pass Nova's checks</span>")


# ------------------------------------------------------------------------------------------------ what a move did
JOB_WITH_SHEET = JOB.replace('[[signature]]', '[[field]]\nname = "sheet"\nlabel = "Sheet"\nby = "workflow"\n[[signature]]', 1)
FLOW_THAT_STAMPS = JOB_FLOW.replace('[[edge]]\nid = "finished"\nfrom = "open"\nto = "done"\n',
                                    '''[[edge]]
id = "finished"
from = "open"
to = "done"
[[edge.do]]
id = "clear"
title = "Clear the sheet"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
sheet = ""
[[edge.do]]
id = "stamp"
title = "Stamp the sheet"
action = "record.update"
after = ["clear"]
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
sheet = "Closed"
''', 1)


def test_a_move_by_hand_that_did_a_task_carries_what_the_workflow_ran_after_it_and_not_a_change_that_changed_nothing(hub):
    """Finishing the job by hand does its task and the edge's automations follow: they are told under that move. An
    automation that only cleared what the record never held changed nothing and is not told. The workflow's version is one in
    force from before a record moved once its way's automations have run, which keeps its order: the task's move is made first,
    by hand too (the order of a newer version: ``test_way_order``)."""
    assert "Stamp the sheet" in FLOW_THAT_STAMPS
    _walked_jobs(hub, FLOW_THAT_STAMPS, JOB_WITH_SHEET)
    hub.db.workflow_versions.update({"workflow_id": "job-flow"}, {"$unset": {"moves_after": ""}}, many=True)
    hub._defs_reset()
    ref, run = _job(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.move_record(amara, ref, "doing")
    hub.move_record(liam, ref, "done", {"outcome": "New seal fitted", "hours": 3})
    assert hub.records.read(*ref.split("/"))["sheet"] == "Closed"
    j = hub.record_journey(amara, ref)
    finish = [m for st in j["stages"] for m in st["moves"] if m["label"] == "Finish"][0]
    assert finish["how"] == "hand" and finish["by"]["name"] == liam["name"]
    (then,) = finish["then"]
    assert [s["title"] for s in then["steps"]] == ["Stamp the sheet", "Move to done"]  # not the clearing that changed nothing
    assert [ln["title"] for st in j["stages"] for ln in st["lines"] if ln["kind"] == "work" and ln["via_move"]] == [
        "Do the work"]


# ------------------------------------------------------------------------------------------------ what ended a wait
CRATE = '''id = "Crate"
key = "CRT"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
'''
PARCEL = '''id = "Parcel"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
[[field]]
name = "crate"
type = "reference"
target = ["Crate"]
rel = "packed_in"
[[field]]
name = "mark"
[[field]]
name = "status"
type = "choice"
choices = ["packed", "checked"]
[lifecycle]
terminal = ["checked"]
field = "status"
initial = "packed"
[[lifecycle.transition]]
from = ["packed"]
to = "checked"
label = "Check it"
'''
CLOSER = '''id = "Closer"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
[[field]]
name = "parcel"
type = "reference"
target = ["Parcel"]
'''
SEAL = '''id = "seal-crate"
title = "Seal the crate"
record = "Crate"
[start]
to = "sealing"
[[state]]
id = "sealing"
[[state.work]]
id = "all-checked"
title = "Wait until every parcel is checked"
kind = "wait"
for_each = "{{linked.Parcel.crate}}"
until = "each_record.status == 'checked' or each_record.mark == 'done'"
[[edge]]
id = "sealed"
from = "sealing"
to = "sealed"
[[state]]
id = "sealed"
terminal = true
'''
CLOSE = '''id = "close-parcel"
title = "Close a parcel"
record = "Closer"
[start]
label = "Asked for"
[[start.do]]
id = "mark"
title = "Mark the parcel done"
action = "record.update"
[start.do.params]
ref = "{{record.parcel.reference}}"
[start.do.params.set]
mark = "done"
'''


def _crate(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for src, tid in ((CRATE, "Crate"), (PARCEL, "Parcel"), (CLOSER, "Closer")):
        _type(hub, src, tid)
    for src, wid in ((SEAL, "seal-crate"), (CLOSE, "close-parcel")):
        hub.approve_workflow(amara, wid, hub.propose_workflow(rana, src, wid)["version"])
        set_access(hub, wid, start=["workshop-technician"])   # its Start list: the technicians
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'name': 'Spares'})['id']}"
    parcel = f"Parcel/{hub.create_record(amara, 'Parcel', {'name': 'Gaskets', 'crate': {'reference': crate}})['id']}"
    hub.engine.start(amara, "seal-crate", record=crate)
    return crate, parcel


def _said(hub, ref, who="amara") -> str:
    from nova.web.server import App
    return html.unescape(App(hub, dev=False)._activity_html(M(hub, who), ref, "/x"))


def test_a_wait_ended_by_another_record_moving_names_that_record_where_it_went_and_who_moved_it(hub):
    crate, parcel = _crate(hub)
    amara = M(hub, "amara")
    hub.move_record(amara, parcel, "checked")
    assert hub.engine.run(hub.engine.runs(record=crate)[0]["id"])["status"] == "completed"
    last = hub.record_activity(amara, crate)[-1]
    assert last["set_off"]["ref"] == parcel and last["set_off"]["change"] == "transitioned"
    assert last["set_off"]["to"] == "checked" and last["set_off"]["by"] == "amara"
    block = _said(hub, crate)
    assert "Moved on by itself" in block
    said = re.search(r"“Wait until every parcel is checked” was over when (.*?)\.</p>", block).group(1)
    text = re.sub(r"<[^>]+>", "", said)  # (its key and the mover's initials come with the words)
    assert "Gaskets moved to Checked, by " in text and text.endswith("Amara Okafor")
    assert f'href="/records/{parcel}"' in said
    # one the member may not read is named by its kind alone, and not said to have moved to anywhere
    jo = _said(hub, crate, "jo")  # the front desk reads the crate, not what is kept with the service
    assert "Gaskets" not in jo and "a parcel you may not open" in jo


def test_a_wait_ended_by_the_work_on_another_record_names_that_work(hub):
    """A parcel marked by an automation of another record's run (a closer's) ends the crate's wait: it is told as
    changed by the work on that other record, never as if a person had."""
    crate, parcel = _crate(hub)
    amara = M(hub, "amara")
    closer = f"Closer/{hub.create_record(amara, 'Closer', {'name': 'Close it', 'parcel': {'reference': parcel}})['id']}"
    hub.engine.start(amara, "close-parcel", record=closer)
    assert hub.records.read(*parcel.split("/"))["mark"] == "done"
    last = hub.record_activity(amara, crate)[-1]
    assert (last["set_off"]["ref"], last["set_off"]["change"], last["set_off"]["by"], last["set_off"]["via"]) == (
        parcel, "updated", None, closer)
    said = re.search(r"“Wait until every parcel is checked” was over when (.*?)\.</p>", _said(hub, crate)).group(1)
    text = re.sub(r"<[^>]+>", "", said)
    assert "Gaskets was changed by the work on " in text and text.endswith("Close it")
    assert f'href="/records/{closer}"' in said and f'href="/records/{parcel}"' in said
