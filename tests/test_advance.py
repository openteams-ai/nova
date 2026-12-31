"""``record.advance``: a workflow finishes the open work of another record's own workflow, by the edge that leads to a
named state, with that edge's automations and checks. A record's status is its own workflow's to write (another
workflow's ``record.update`` of it is refused), so this is how one workflow closes work another walks.

The test workflow is a chore: waiting (a task with two edges, one of them to the end), working (a task with a required
answer), checking (a signed decision), finished. The type's own moves ask for hours and a reason where the edges lead
on, so a refused move can be shown.
"""

import pytest

from conftest import M, item_for, give_workflow_to, set_access, snapshot_onto
from nova import acting, web_access
from nova.fields import ONCE
from nova.following import following_of

CHORE = '''id = "Chore"
scheme = "workshop-visits"
title = "{title}"
parent = "parent"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Chore"]
rel = "parent"
[[field]]
name = "partner"
type = "reference"
target = ["Chore"]
rel = "partner"
[[field]]
name = "trail"
[[field]]
name = "hours"
type = "number"
[[field]]
name = "reason"
[[field]]
name = "status"
type = "choice"
choices = ["waiting", "working", "checking", "finished"]
[lifecycle]
field = "status"
initial = "waiting"
abandoned = { "waiting" = "waiting", "working" = "working", "checking" = "checking" }
[[lifecycle.transition]]
from = ["working"]
to = "checking"
by = "workflow"
requires = ["hours"]
[[lifecycle.transition]]
from = ["waiting"]
to = "finished"
by = "workflow"
requires = ["reason"]
'''

CHORE_FLOW = '''id = "chore-flow"
title = "Chore"
record = "Chore"
[start]
to = "waiting"
[[state]]
id = "waiting"
label = "Waiting"
[[state.work]]
id = "take"
title = "Take it up"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "took"
label = "Start it"
from = "waiting"
to = "working"
[[edge.do]]
id = "mark"
title = "Note that it started"
action = "record.update"
[edge.do.params]
set = { trail = "started" }
[[edge]]
id = "skip"
label = "Skip it"
from = "waiting"
to = "finished"
[[state]]
id = "working"
label = "Working"
[[state.work]]
id = "do"
title = "Do it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
required = true
[[edge]]
id = "did"
label = "Done"
from = "working"
to = "checking"
[[state]]
id = "checking"
label = "Checking"
[[state.work]]
id = "check"
title = "Check it"
kind = "gate"
meaning = "I checked it"
[[edge]]
id = "pass"
from = "checking"
to = "finished"
[[edge]]
id = "fail"
from = "checking"
to = "working"
[[state]]
id = "finished"
label = "Finished"
tone = "done"
terminal = true
'''

CLOSER = '''id = "{wid}"
title = "Close chores"
record = "{rtype}"
[[input]]
name = "target"
type = "string"
required = true
[start]
label = "Go"
[[start.do]]
id = "close"
title = "Advance it"
action = "record.advance"
[start.do.params]
ref = "{{input.target}}"
to = "{to}"
'''


@pytest.fixture
def chores(hub):
    snapshot_onto(hub, "advance-chores", _chore_types)
    hub._closers = 0
    return hub


def _chore_types(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    flow = 'workflow = { id = "chore-flow", when = "record.status in [\'waiting\', \'working\', \'checking\']" }'
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, CHORE.replace("{top}", ""), "chores")["version"])
    hub.approve_workflow(amara, "chore-flow", hub.propose_workflow(rana, CHORE_FLOW, "chores")["version"])
    give_workflow_to(hub, "chore-flow", "workshop-technician")   # the work was the technicians'
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, CHORE.replace("{top}", flow), "walked")["version"])


def _chore(hub, title="Sweep", **more):
    return f"Chore/{hub.create_record(M(hub, 'amara'), 'Chore', {'title': title, **more})['id']}"


def _status(hub, ref):
    return hub.records.read(*ref.split("/", 1))["status"]


def _run(hub, ref):
    return hub.db.runs.find_one({"workflow_id": "chore-flow", "record": ref, "status": "running"})


def _go(hub, ref, to, params="", wid=None, about=None):
    """Start a workflow that does only ``record.advance`` on ``ref`` to ``to`` (``params``: more of its table, in
    TOML), and give back its run. It is about ``about`` (default: ``ref`` itself): a run may move only its own
    record, one that record names, or one above it."""
    hub._closers += 1
    wid = wid or f"close-{hub._closers}"
    about = about or ref
    src = CLOSER.replace("{wid}", wid).replace("{to}", to).replace("{rtype}", about.split("/")[0]) + params
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve_workflow(amara, wid, hub.propose_workflow(rana, src, "closer")["version"])
    set_access(hub, wid, start=["workshop-technician"])
    return hub.engine.run(hub.engine.start(amara, wid, record=about, inputs={"target": ref})["id"])


def _said(hub, run):
    """What the calling step said (its output), or its error."""
    st = run["steps"]["close"]
    return run["ctx"]["close"] if st["state"] == "done" else st


# -------------------------------------------------------------------------------------------------- the edge taken
def test_a_task_with_several_edges_is_finished_by_the_edge_that_leads_to_the_state(chores):
    hub = chores
    ref = _chore(hub)
    walked = _run(hub, ref)
    item = item_for(hub, walked, "take")
    run = _go(hub, ref, "working")
    said = _said(hub, run)
    assert said["advanced"] is True and said["code"] is None
    assert "start it" in said["why"] and said["why"].endswith("it is working")
    assert _status(hub, ref) == "working"  # its own workflow moved it, by the edge
    assert hub.records.read(*ref.split("/", 1))["trail"] == "started"  # the edge's own automations ran
    after = hub.engine.run(walked["id"])
    assert after["steps"]["take"]["state"] == "done" and after["ctx"]["take"]["outcome"] == "took"
    assert after["steps"]["do"]["state"] == "active"  # the work placed in the next state
    assert hub.db.items.get(item)["status"] == "open"  # the same item went on to it, as when a person finishes
    assert hub.engine.item(item)["step_id"] == "do"


def test_the_edge_chosen_is_the_one_that_leads_there(chores):
    hub = chores
    ref = _chore(hub, reason="not needed")
    run = _go(hub, ref, "finished")  # the other edge out of waiting: it skips the work
    assert _said(hub, run)["advanced"] is True
    after = hub.engine.run(_run_any(hub, ref)["id"])
    assert _status(hub, ref) == "finished" and after["ctx"]["take"]["outcome"] == "skip"
    assert hub.records.read(*ref.split("/", 1)).get("trail") in (None, "")  # the other edge's automations did not run


def _run_any(hub, ref):
    return hub.db.runs.find_one({"workflow_id": "chore-flow", "record": ref})


# ------------------------------------------------------------------------------------ History and the track name it
def test_history_and_the_track_say_which_workflow_did_it(chores):
    hub = chores
    ref = _chore(hub)
    walked = _run(hub, ref)
    item = item_for(hub, walked, "take")
    run = _go(hub, ref, "working", wid="close-and-say")
    actor = f"workflow:close-and-say@v{run['version']}"
    hist = next(h for h in hub.db.items.get(item)["history"] if h["step"] == "take")
    assert hist["by"] == actor and hist["outcome"] == "took" and hist["done_at"]
    done = hub.db.events.find_one({"action": "item.completed", "run_id": walked["id"], "data.step": "take"})
    assert done["actor"] == actor and done["actor_kind"] == "automation" and done["data"]["output"]["outcome"] == "took"
    took = hub.db.events.find_one({"action": "item.claimed", "run_id": walked["id"], "data.step": "take"})
    assert took["actor"] == actor and took["data"]["how"] == f"taken by {actor}"
    ctx = hub.engine.run(walked["id"])["ctx"]["take"]
    assert ctx["by"] == actor and ctx["by_kind"] == "automation"
    ran = hub.db.events.find_one({"action": "action.ran", "run_id": run["id"]})
    assert ran["data"]["output"]["advanced"] is True


def test_the_words_given_as_say_are_the_move_s_history_line_and_only_that_move_s(chores):
    hub = chores
    ref, other = _chore(hub), _chore(hub, title="Mop")
    _go(hub, ref, "working", params='say = "Moved to working: the sweep was asked for"\n')
    _go(hub, other, "working")
    t, i = ref.split("/", 1)
    said = [v.get("comment") for v in hub.db.record_versions.find({"type": t, "id": i}, sort="version")]
    assert said[-1] == "Moved to working: the sweep was asked for" and said.count(said[-1]) == 1
    t, i = other.split("/", 1)
    assert not any(v.get("comment") for v in hub.db.record_versions.find({"type": t, "id": i}))   # none given, none said
    assert hub.engine._saying == {}                                     # held only while the advance is under way


# ---------------------------------------------------------------------------------------------- the answer's fields
def test_the_work_s_fields_are_answered_by_the_answer_and_checked_as_a_person_s_is(chores):
    hub = chores
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", '[start.do.params.answer]\nnote = "Swept the yard"\n')
    assert _said(hub, run)["advanced"] is True and _status(hub, ref) == "checking"
    assert hub.engine.run(_run(hub, ref)["id"])["ctx"]["do"]["note"] == "Swept the yard"


def test_an_answer_that_does_not_pass_fails_the_calling_step_and_changes_nothing(chores):
    hub = chores
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking")  # the work's note is required: the answer has none
    st = run["steps"]["close"]
    assert st["state"] == "failed" and "Note is required" in st["error"]
    assert _status(hub, ref) == "working" and hub.engine.run(_run(hub, ref)["id"])["steps"]["do"]["state"] == "active"
    run = _go(hub, ref, "checking", '[start.do.params.answer]\nnotes = "typed wrong"\n')  # a field it has not
    assert run["steps"]["close"]["state"] == "failed" and "has no field notes" in run["steps"]["close"]["error"]
    assert _status(hub, ref) == "working"


def test_answer_and_assign_are_tables(chores):
    hub = chores
    ref = _chore(hub)
    from nova.hub import Invalid
    # written out as text, they are refused when the workflow is written (the action declares them as tables)
    for bad in ('answer = "no"\n', 'assign = "liam"\n'):
        with pytest.raises(Invalid, match="the workflow has problems") as e:
            _go(hub, ref, "working", bad)
        assert any(bad.split(" =")[0] + " is a table" in p for p in e.value.problems), e.value.problems
    # so is a value read from the run that is known to hold something else
    for name in ("answer", "assign"):
        with pytest.raises(Invalid, match="the workflow has problems") as e:
            _go(hub, ref, "working", name + ' = "{{run.record}}"\n')
        assert e.value.problems == [f"step close: record.advance: {name} takes a table of values, and {{{{run.record}}}} is a record"]
    # one that says nothing of its kind, and turns out to be text, fails the step
    run = _go(hub, ref, "working", 'answer = "{{run.start_state}}"\n')
    assert run["steps"]["close"]["state"] == "failed" and "answer is a table" in run["steps"]["close"]["error"]
    run = _go(hub, ref, "working", 'assign = "{{run.start_state}}"\n')
    assert run["steps"]["close"]["state"] == "failed" and "assign is a table" in run["steps"]["close"]["error"]
    assert _status(hub, ref) == "waiting"


def test_the_work_a_move_sets_going_is_given_to_the_person_chosen(chores):
    hub = chores
    ref = _chore(hub)
    run = _go(hub, ref, "working", '[start.do.params.assign]\n"chore-flow/do" = "liam"\n')
    assert _said(hub, run)["advanced"] is True
    item = hub.db.items.find_one({"run_id": _run(hub, ref)["id"], "kind": {"$ne": "notice"},
                                  "status": {"$in": ["open", "claimed"]}})
    assert item["step_id"] == "do" and item["assignee"] == "liam"


def test_a_pick_of_someone_who_does_not_hold_the_role_fails_the_step(chores):
    hub = chores
    ref = _chore(hub, hours=1)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", '[start.do.params.answer]\nnote = "x"\n[start.do.params.assign]\n'
                                    '"chore-flow/check" = "jo"\n')  # jo is front desk
    st = run["steps"]["close"]
    assert st["state"] == "failed" and "Technician group" in st["error"]
    assert _status(hub, ref) == "working" and hub.engine.run(_run(hub, ref)["id"])["steps"]["do"]["state"] == "active"


# ------------------------------------------------------------------------------------------ the move's own checks
def test_an_edge_whose_move_requires_a_value_fails_the_calling_step_until_it_is_there(chores):
    hub = chores
    ref = _chore(hub)  # the move to finished requires a reason; the move to checking, hours
    run = _go(hub, ref, "finished")
    st = run["steps"]["close"]
    assert st["state"] == "failed" and "reason" in st["error"].lower()
    assert _status(hub, ref) == "waiting"
    assert hub.engine.run(_run(hub, ref)["id"])["steps"]["take"]["state"] == "active"  # nothing was done
    assert hub.db.events.find_one({"action": "item.completed", "run_id": _run(hub, ref)["id"]}) is None
    hub.update_record(M(hub, "amara"), ref, {"reason": "Not needed"})
    assert _said(hub, _go(hub, ref, "finished"))["advanced"] is True
    assert _status(hub, ref) == "finished"


def test_the_requirement_of_a_one_way_edge_is_checked_before_the_work_is_taken(chores):
    hub = chores
    ref = _chore(hub)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", '[start.do.params.answer]\nnote = "done"\n')  # hours are not on the chore
    st = run["steps"]["close"]
    assert st["state"] == "failed" and "hours" in st["error"].lower()
    assert _status(hub, ref) == "working"
    walked = _run(hub, ref)
    assert walked["steps"]["do"]["state"] == "active"
    hub.update_record(M(hub, "amara"), ref, {"hours": 3})
    run = _go(hub, ref, "checking", '[start.do.params.answer]\nnote = "done"\n')
    assert _said(hub, run)["advanced"] is True and _status(hub, ref) == "checking"


# --------------------------------------------------------------------------------------- what it does not take
def test_a_decision_is_never_taken(chores):
    hub = chores
    ref = _chore(hub, hours=1)
    _go(hub, ref, "working")
    _go(hub, ref, "checking", '[start.do.params.answer]\nnote = "done"\n')
    run = _go(hub, ref, "finished")
    said = _said(hub, run)
    assert said["advanced"] is False and said["code"] == "decision" and "decision" in said["why"]
    assert _status(hub, ref) == "checking"
    assert hub.engine.run(_run(hub, ref)["id"])["steps"]["check"]["state"] == "active"  # a person's to decide
    gate = item_for(hub, _run(hub, ref), "check")
    hub.engine.claim(M(hub, "amara"), gate)
    hub.engine.decide(M(hub, "amara"), gate, "pass")
    assert _status(hub, ref) == "finished"


def test_work_that_decides_on_what_an_agent_wrote_from_outside_words_is_never_taken(chores, monkeypatch):
    """The rule itself is ``web_access.decides_on_draft`` (tests/test_web_work.py); here the engine asks it, before
    anything is taken, and answers ``advanced`` false rather than an error."""
    hub = chores
    ref = _chore(hub)
    monkeypatch.setattr(web_access, "decides_on_draft", lambda wf, step, roles, pack: step.id == "take")
    said = _said(hub, _go(hub, ref, "working"))
    assert said["advanced"] is False and said["code"] == "draft-decision"
    assert "'Take it up' decides on what an agent wrote from outside words" in said["why"]
    assert said["why"].endswith("a person does it")
    assert _status(hub, ref) == "waiting"
    assert hub.engine.run(_run(hub, ref)["id"])["steps"]["take"]["state"] == "active"
    monkeypatch.undo()
    assert _said(hub, _go(hub, ref, "working"))["advanced"] is True  # the same work, once it decides on no draft


def test_no_open_work_a_record_already_there_and_no_edge_are_not_errors(chores):
    hub = chores
    ref = _chore(hub, hours=1)
    said = _said(hub, _go(hub, ref, "waiting"))
    assert said["advanced"] is False and said["why"].startswith("already")  # it is waiting now
    assert said["code"] == "already"
    said = _said(hub, _go(hub, ref, "checking"))
    assert said["advanced"] is False and said["why"].startswith("no edge there")  # no edge from waiting leads there
    assert said["code"] == "no-edge"
    assert _status(hub, ref) == "waiting"
    done = _chore(hub, reason="r")
    _go(hub, done, "finished")
    assert _status(hub, done) == "finished"
    run = _go(hub, done, "working")  # its work is over: nothing is open
    assert _said(hub, run) == {"advanced": False, "why": "no open work", "code": "no-work"}
    assert run["status"] == "completed"
    run = _go(hub, "Customer/" + hub.records.search("Customer", limit=1)[0]["id"], "working")
    assert _said(hub, run) == {"advanced": False, "why": "no open work", "code": "no-work"}  # no workflow of its own


def test_a_workflow_does_not_advance_what_it_is_walking_itself(chores):
    hub = chores
    ref = _chore(hub)
    walked = _run(hub, ref)
    run = {"id": walked["id"], "steps": {}, "ctx": {}, "record": ref}
    from nova import engine as engmod
    step = hub.workflow("chore-flow")[0].step("take")
    with pytest.raises(ValueError, match="does not finish its own work"):
        engmod.act_record_advance(hub.engine, run, step, {"ref": ref, "to": "working"}, hub.engine.automation_actor(walked))


# ------------------------------------------------------------------------------------------------ taken from a person
def test_work_a_person_had_claimed_is_still_taken(chores):
    hub = chores
    amara = M(hub, "amara")
    ref = _chore(hub)
    walked = _run(hub, ref)
    item = item_for(hub, walked, "take")
    hub.engine.claim(amara, item)
    run = _go(hub, ref, "working", wid="close-claimed")
    assert _said(hub, run)["advanced"] is True and _status(hub, ref) == "working"
    actor = f"workflow:close-claimed@v{run['version']}"
    took = hub.db.events.find_one({"action": "item.claimed", "run_id": walked["id"], "data.step": "take",
                                   "actor": actor})
    assert took["data"]["from"] == "amara"  # the track says whose it was
    hist = next(h for h in hub.db.items.get(item)["history"] if h["step"] == "take")
    assert hist["by"] == actor
    assert hub.engine.item(item)["claimed_by"] != "amara"  # at the next work, nobody holds it


# --------------------------------------------------------------------------------------------- followers are told
def test_the_people_following_the_record_are_told_as_when_a_person_finishes_the_task(chores):
    hub = chores
    ref = _chore(hub)
    liam = M(hub, "liam")
    following_of(hub).follow(liam, ref)
    _go(hub, ref, "working")
    told = hub.db.items.find_one({"kind": "notice", "assignee": "liam", "output.follows": ref})
    assert told and told["status"] == "open"
    assert hub.db.events.find_one({"action": "follow.told", "subject": ref})


# ------------------------------------------------------------------------------- a guard on the work's answer is run
def _new_version(hub, src, why):
    hub.approve_workflow(M(hub, "amara"), "chore-flow", hub.propose_workflow(M(hub, "rana"), src, why)["version"])


@pytest.fixture
def guarded(chores):
    """The chore flow with a skill on its ``do`` work (``workshop-reading-triage``, whose guard each test replaces), so the answer
    to that work has a guard to pass. Records made after this walk the new version."""
    src = CHORE_FLOW.replace('id = "do"\ntitle = "Do it"\nkind = "task"\n', 'id = "do"\ntitle = "Do it"\nkind = "task"\nskill = "workshop-reading-triage"\n')
    assert src != CHORE_FLOW
    snapshot_onto(chores, "advance-guarded", lambda hub: _new_version(hub, src, "skilled"))
    return chores


ANSWER = '[start.do.params.answer]\nnote = "Swept the yard"\n'


def test_a_guard_that_passes_for_an_automation_lets_the_work_be_taken(guarded, monkeypatch):
    hub = guarded
    seen = []

    def guard(values, ctxview):
        seen.append((values, ctxview))
        return []
    monkeypatch.setitem(hub.pack.guards, "workshop-reading-triage", guard)
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", ANSWER)
    assert _said(hub, run)["advanced"] is True and _status(hub, ref) == "checking"
    values, view = seen[0]  # run as a person's answer is checked: the answer, the view, and who answers
    assert values["note"] == "Swept the yard"
    assert view["by"] == {"id": f"workflow:{run['workflow_id']}@v{run['version']}", "kind": "automation"}
    assert view["step"]["id"] == "do" and view["run"]["record"] == ref and "context" in view and "fields" in view


def test_a_guard_that_refuses_fails_the_calling_step_in_its_words_and_changes_nothing(guarded, monkeypatch):
    hub = guarded
    monkeypatch.setitem(hub.pack.guards, "workshop-reading-triage", lambda values, ctxview: ["the note must name the room swept"])
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", ANSWER)
    st = run["steps"]["close"]
    assert st["state"] == "failed" and "does not pass the step's checks" in st["error"]
    assert "the note must name the room swept" in st["error"]
    assert _status(hub, ref) == "working" and hub.engine.run(_run(hub, ref)["id"])["steps"]["do"]["state"] == "active"


def test_a_workflow_s_own_answer_is_not_refused_for_a_problem_to_be_fixed_if_possible(guarded, monkeypatch):
    hub = guarded  # no one can be asked to fix it, so the calling step does not fail for it
    monkeypatch.setitem(hub.pack.guards, "workshop-reading-triage", lambda values, ctxview: [ONCE + "the note reads badly"])
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", ANSWER)
    assert _said(hub, run)["advanced"] is True and _status(hub, ref) == "checking"


def test_a_model_acting_for_a_person_is_not_refused_for_one_either(guarded, monkeypatch):
    hub = guarded  # it is the person, not an agent: nothing on the track would say it had been told
    monkeypatch.setitem(hub.pack.guards, "workshop-reading-triage", lambda values, ctxview: [ONCE + "the note reads badly"])
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    item = item_for(hub, _run(hub, ref), "do")
    with acting.acting_for(hub, M(hub, "amara"), "assistant") as held:
        hub.engine.complete(held, item, {"note": "Swept the yard"})
    assert _status(hub, ref) == "checking"


def test_a_guard_whose_code_is_not_running_leaves_the_work_not_taken(guarded, monkeypatch):
    hub = guarded
    monkeypatch.setattr(hub.pack, "guards", {})  # not loaded: its code waits for review
    monkeypatch.setattr(hub, "code_not_running", lambda kind, did: "its module is not running" if did == "workshop-reading-triage" else None)
    ref = _chore(hub, hours=2)
    _go(hub, ref, "working")
    run = _go(hub, ref, "checking", ANSWER)
    said = _said(hub, run)
    assert said["advanced"] is False and said["code"] == "not-running"
    assert "cannot be checked now" in said["why"] and "its module is not running" in said["why"]
    assert _status(hub, ref) == "working" and hub.engine.run(_run(hub, ref)["id"])["steps"]["do"]["state"] == "active"


# ----------------------------------------------------------------------------- another workflow's plain write stays refused
def test_another_workflow_still_cannot_write_the_status_by_record_update(chores):
    hub = chores
    ref = _chore(hub)
    wid = "writes-status"
    src = CLOSER.replace("{wid}", wid).replace("record.advance", "record.update").replace('record = "{rtype}"\n', "").replace(
        'to = "{to}"\n', '[start.do.params.set]\nstatus = "working"\n')  # about no record: it names ``ref``
    hub.approve_workflow(M(hub, "amara"), wid, hub.propose_workflow(M(hub, "rana"), src, "plain")["version"])
    set_access(hub, wid, start=["workshop-technician"])
    run = hub.engine.run(hub.engine.start(M(hub, "amara"), wid, inputs={"target": ref})["id"])
    assert run["steps"]["close"]["state"] == "failed" and "only its own workflow" in run["steps"]["close"]["error"]
    assert _status(hub, ref) == "waiting"


# ------------------------------------------------------------------------- the codes: a caller tests these, not words
def test_the_codes_of_a_refusal_are_the_same_whatever_the_words(chores):
    hub = chores
    ref = _chore(hub, hours=1)
    codes = {}
    codes["already"] = _said(hub, _go(hub, ref, "waiting"))
    codes["no-edge"] = _said(hub, _go(hub, ref, "checking"))
    done = _chore(hub, reason="r")
    _go(hub, done, "finished")
    codes["no-work"] = _said(hub, _go(hub, done, "working"))
    ok = _said(hub, _go(hub, ref, "working"))
    assert ok["advanced"] is True and ok["code"] is None
    for code, said in codes.items():
        assert said["advanced"] is False and said["code"] == code and said["why"]


def test_a_signed_move_has_its_code_too(chores, monkeypatch):
    hub = chores
    ref = _chore(hub)
    monkeypatch.setattr(hub.engine, "_signed_move", lambda wrun, move: ("chore", "working", "I started it"))
    said = _said(hub, _go(hub, ref, "working"))
    assert said["advanced"] is False and said["code"] == "signed" and "signed" in said["why"]


# ------------------------------------------------------------------ whose work it was: ``not_by`` survives an advance
@pytest.fixture
def barred(chores):
    """The chore flow where ``do`` may not be done by whoever did ``take``. Chores made after this walk the new version."""
    src = CHORE_FLOW.replace('id = "do"\ntitle = "Do it"\nkind = "task"\n', 'id = "do"\ntitle = "Do it"\nkind = "task"\nnot_by = ["take"]\n')
    assert src != CHORE_FLOW
    snapshot_onto(chores, "advance-barred", lambda hub: _new_version(hub, src, "barred"))
    return chores


@pytest.mark.parametrize("how", ["claimed", "assigned"])
def test_whoever_held_the_work_an_advance_finished_is_still_barred_from_the_work_after_it(barred, how):
    hub = barred
    amara, liam = M(hub, "amara"), M(hub, "liam")
    ref = _chore(hub)
    walked = _run(hub, ref)
    take = item_for(hub, walked, "take")
    if how == "claimed":
        hub.engine.claim(amara, take)
    else:
        hub.db.items.set(take, {"assignee": "amara"})
    run = _go(hub, ref, "working", wid="close-for-her")
    actor = f"workflow:close-for-her@v{run['version']}"
    assert _said(hub, run)["advanced"] is True
    entry = next(h for h in hub.db.items.get(take)["history"] if h["step"] == "take")
    assert entry["by"] == actor and entry["holder"] == "amara"  # the workflow did it; whose it was is kept beside
    do = item_for(hub, hub.engine.run(walked["id"]), "do")
    ok, why = hub.engine.eligibility(amara, hub.engine.item(do))
    assert not ok and "Take it up" in why  # by eligibility, saying which work it was
    with pytest.raises(Exception, match="may not take"):
        hub.engine.claim(amara, do)
    with pytest.raises(Exception, match="may not take"):  # and at completion
        hub.engine.complete(amara, do, {"note": "Swept"})
    assert hub.engine.eligibility(liam, hub.engine.item(do))[0]  # anyone else is let through
    assert hub.engine._did(hub.engine.run(walked["id"]), "take", "amara")
    assert not hub.engine._did(hub.engine.run(walked["id"]), "take", "liam")


def test_the_holder_is_not_shown_as_the_one_who_did_it(barred):
    hub = barred
    amara = M(hub, "amara")
    ref = _chore(hub)
    walked = _run(hub, ref)
    take = item_for(hub, walked, "take")
    hub.engine.claim(amara, take)
    run = _go(hub, ref, "working", wid="close-and-name")
    actor = f"workflow:close-and-name@v{run['version']}"
    after = hub.engine.run(walked["id"])
    assert after["ctx"]["take"]["by"] == actor and "holder" not in after["ctx"]["take"]  # the step's answer: the workflow
    done = hub.db.events.find_one({"action": "item.completed", "run_id": walked["id"], "data.step": "take"})
    assert done["actor"] == actor  # the track too
    works = [ln for st in hub.record_journey(amara, ref)["stages"] for ln in st["lines"]
             if ln["kind"] == "work" and ln["title"] == "Take it up"]
    assert works and all(w["by"]["id"] != "amara" for w in works)  # the journey does not name the holder as the doer


# ------------------------------------------------------------- a refused pick leaves nothing on the track
def test_a_pick_that_is_refused_leaves_nothing_of_the_move_on_the_track(chores):
    """The picks are checked before ``item.claimed`` is written: a caller with no savepoint of its own
    would otherwise leave an orphan event on the work's track at every refusal."""
    from nova import engine as engmod
    hub = chores
    ref = _chore(hub, hours=1)
    _go(hub, ref, "working")
    walked = _run(hub, ref)
    caller = _go(hub, ref, "working", wid="the-caller")  # a run about the chore, whose step is the one that calls
    actor = hub.engine.automation_actor(caller)
    step = hub.workflow("the-caller")[0].step("close")
    before = hub.db.events.count({"run_id": walked["id"], "action": "item.claimed"})
    with pytest.raises(Exception, match="is in the Technician group"):  # jo is front desk: not for the work the move sets going
        engmod.act_record_advance(hub.engine, caller, step, {
            "ref": ref, "to": "checking", "answer": {"note": "x"}, "assign": {"chore-flow/check": "jo"}}, actor)
    assert hub.db.events.count({"run_id": walked["id"], "action": "item.claimed"}) == before
    assert hub.db.events.find_one({"run_id": walked["id"], "actor": actor["id"]}) is None
    assert _status(hub, ref) == "working" and hub.engine.run(walked["id"])["steps"]["do"]["state"] == "active"


# ---------------------------------------------------------------------- the chain reads from the calling run
def test_the_events_of_the_move_are_caused_by_the_calling_run(chores):
    hub = chores
    ref = _chore(hub)
    walked = _run(hub, ref)
    run = _go(hub, ref, "working", wid="close-and-chain")
    took = hub.db.events.find_one({"action": "item.claimed", "run_id": walked["id"], "data.step": "take",
                                   "actor": f"workflow:close-and-chain@v{run['version']}"})
    done = hub.db.events.find_one({"action": "item.completed", "run_id": walked["id"], "data.step": "take"})
    assert took["cause"] == run["root_event"] and done["cause"] == run["root_event"]
    assert hub.db.events.get(run["root_event"])["run_id"] == run["id"]  # the calling run's own first event


# ------------------------------------------------------------------ which record a run may advance
def test_a_run_advances_only_its_own_record_one_it_names_and_the_ones_above_it(chores):
    hub = chores
    amara = M(hub, "amara")
    top = _chore(hub, "Top", reason="r")
    mid = _chore(hub, "Middle", parent={"reference": top})
    leaf = _chore(hub, "Leaf", parent={"reference": mid}, partner={"reference": _chore(hub, "Friend")})
    friend = hub.records.read(*leaf.split("/", 1))["partner"]["reference"]
    # its own record, and a record one of its fields names (here the friend: a plain reference)
    assert _said(hub, _go(hub, friend, "working", about=leaf))["advanced"] is True
    assert _status(hub, friend) == "working"
    assert _said(hub, _go(hub, leaf, "working"))["advanced"] is True
    # above it, at any level: its parent and the parent's parent
    assert _said(hub, _go(hub, mid, "working", about=leaf))["advanced"] is True
    assert _said(hub, _go(hub, top, "finished", about=leaf))["advanced"] is True
    assert _status(hub, mid) == "working" and _status(hub, top) == "finished"
    # but not below it: a parent does not move its children
    kid = _chore(hub, "Kid", parent={"reference": top})
    run = _go(hub, kid, "working", about=top)
    assert run["steps"]["close"]["state"] == "failed" and _status(hub, kid) == "waiting"


def test_any_other_record_is_refused_in_the_same_words_whether_it_is_there_or_not(chores):
    hub = chores
    mine, stranger = _chore(hub, "Mine"), _chore(hub, "Stranger")
    walked = _run(hub, stranger)
    refused = _go(hub, stranger, "working", about=mine)
    absent = _go(hub, "Chore/not-there", "working", about=mine)
    said, said_absent = refused["steps"]["close"], absent["steps"]["close"]
    assert said["state"] == "failed" and said_absent["state"] == "failed"
    assert "may move only the record it is about" in said["error"]
    assert said["error"].replace(stranger, "REF") == said_absent["error"].replace("Chore/not-there", "REF")
    assert _status(hub, stranger) == "waiting" and hub.engine.run(walked["id"])["steps"]["take"]["state"] == "active"
    assert hub.db.events.find_one({"action": "item.completed", "run_id": walked["id"]}) is None


def test_a_run_about_no_record_advances_none(chores):
    from nova import engine as engmod
    from nova.hub import Invalid
    hub = chores
    ref = _chore(hub)
    run = {"id": "run-none", "steps": {}, "ctx": {}, "record": None}
    step = hub.workflow("chore-flow")[0].step("take")
    with pytest.raises(Invalid, match="may move only the record it is about"):
        engmod.act_record_advance(hub.engine, run, step, {"ref": ref, "to": "working"}, hub.engine.CLOCK_ACTOR)


# ----------------------------------------------- a notice about a record is done once its workflow ends or completes it
def test_a_notice_about_a_record_closes_when_it_reaches_a_state_its_workflow_marks_done(chores):
    """The chore has no ``final`` state, as a plain task has none; its workflow marks Finished as done."""
    hub = chores
    ref = _chore(hub, reason="r")
    walked = _run(hub, ref)
    told = hub.engine.alert(walked, hub.workflow("chore-flow")[0].step("take"), "Something to see to about this chore",
                            assignee="amara", about=ref)
    assert told and hub.db.items.get(told[0])["status"] == "open"
    other = _chore(hub, reason="r")
    _go(hub, other, "finished")
    assert hub.db.items.get(told[0])["status"] == "open"  # another chore's end is no end of this one
    assert _said(hub, _go(hub, ref, "finished"))["advanced"] is True  # waiting to finished, which its workflow marks done
    assert hub.db.items.get(told[0])["status"] == "done"
    closed = hub.db.events.find_one({"action": "notice.closed", "subject": f"item:{told[0]}"})
    assert closed and "finished" in closed["data"]["why"]


# ------------------------------------------------------------------------------ acting once the record's run has settled
def test_a_step_may_wait_for_the_run_moving_the_record_to_settle_and_acts_then_only_if_it_did(chores):
    hub = chores
    ref = _chore(hub)
    rid = _run(hub, ref)["id"]
    done = []
    assert hub.engine.after_advancing(ref, lambda: done.append(1)) is False and done == []  # nothing is moving it
    hub.engine._advancing.add(rid)  # its own run is moving it now
    assert hub.engine.after_advancing(ref, lambda: done.append("a")) is True and done == []
    hub.engine._advancing.discard(rid)
    hub.engine.advance(rid, None)  # settles: what waited is done once, after
    assert done == ["a"] and hub.engine._settling == {}
    hub.engine.advance(rid, None)
    assert done == ["a"]  # not again
    hub.engine._advancing.add(rid)
    assert hub.engine.after_advancing(ref, lambda: done.append("b")) is True
    hub.engine._advancing.discard(rid)
    real, hub.engine._advance = hub.engine._advance, lambda *a: (_ for _ in ()).throw(RuntimeError("it broke"))
    try:
        with pytest.raises(RuntimeError):
            hub.engine.advance(rid, None)
    finally:
        hub.engine._advance = real
    assert done == ["a"] and hub.engine._settling == {}  # a run that failed to settle did nothing, and left nothing waiting


def test_a_callback_that_waited_for_a_run_to_settle_and_failed_is_noted_and_the_rest_still_run(chores):
    """What waits on ``after_advancing`` is isolated: one that raises (a ``Denied``, say) does not drop the ones after it
    and does not turn the move of the run that settled into an error; the track says it (``trigger.failed``)."""
    from nova.hub import Invalid
    hub = chores
    ref = _chore(hub)
    rid = _run(hub, ref)["id"]
    done = []

    def breaks():
        raise Invalid("nobody may do that")

    hub.engine._advancing.add(rid)
    for later in (lambda: done.append("a"), breaks, lambda: done.append("c")):
        assert hub.engine.after_advancing(ref, later) is True
    hub.engine._advancing.discard(rid)
    hub.engine.advance(rid, None)  # does not raise
    assert done == ["a", "c"] and hub.engine._settling == {}
    failed = hub.db.events.find({"action": "trigger.failed", "run_id": rid})
    assert len(failed) == 1 and "what waited for it to settle: nobody may do that" in failed[0]["data"]["error"]


# ------------------------------------------------------------------------------ who made a change (event.by_workflow)
def test_a_change_made_while_a_record_is_advanced_is_the_asking_workflow_s_only_for_that_record(chores):
    """The advanced record's own events say the workflow that asked; another record that its workflow changes on the way
    (its edge's automation) is changed by that workflow, whoever asked."""
    hub = chores
    other = _chore(hub, "Other")
    flow = CHORE_FLOW.replace(
        'id = "skip"\nlabel = "Skip it"\nfrom = "waiting"\nto = "finished"\n',
        'id = "skip"\nlabel = "Skip it"\nfrom = "waiting"\nto = "finished"\n[[edge.do]]\nid = "touch"\n'
        'title = "Touch the other"\naction = "record.update"\n[edge.do.params]\n'
        f'ref = "{other}"\nset = {{ trail = "touched" }}\n')
    assert flow != CHORE_FLOW
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve_workflow(amara, "chore-flow", hub.propose_workflow(rana, flow, "touches another")["version"])
    ref = _chore(hub, "Sweep", reason="r")
    listener = ('id = "listens"\ntitle = "Listens"\n[trigger]\nevent = "record.updated:Chore"\n[start]\nlabel = "Heard"\n'
                '[[start.do]]\nid = "x"\ntitle = "X"\naction = "context.set"\n')
    hub.approve_workflow(amara, "listens", hub.propose_workflow(rana, listener, "listens")["version"])
    seen, real = [], hub.engine._starts_on

    def watching(wf, event_type, ctx):
        if wf.id == "listens":
            seen.append((ctx["event"]["ref"], ctx["event"]["by_workflow"]))
        return real(wf, event_type, ctx)

    hub.engine._starts_on = watching
    assert _said(hub, _go(hub, ref, "finished"))["advanced"] is True
    assert hub.records.read(*other.split("/", 1))["trail"] == "touched"
    assert (ref, "close-1") in seen  # its own move: the workflow that asked
    assert (other, "chore-flow") in seen and (other, "close-1") not in seen  # what its workflow changed beside it
    assert hub.engine._advanced_by is None
