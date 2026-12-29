"""Engine behaviour that is walked on the chore of ``test_advance`` (a record with a tree field, a lifecycle its own
workflow walks, and links): what an update that clears nothing is, a record moved out from under its owner, a run that
never restarts its own workflow, what a gate's links still need, what a wait for a list of records is over and what
note goes with work handed on."""

import pytest

from conftest import M, item_for, give_workflow_to, set_access
from nova import engine as enginemod
from nova.hub import Invalid
from test_advance import CHORE, CHORE_FLOW, _chore, _go, _run, _status
from test_engine_timing import _install as _install_timing, _pat, _walk, _wf, TASK


def _install(hub, src, start=None):
    """The workflow in force, as the timing tests have it (the front desk starts it and takes the work), except that ``start``
    names the group that starts it instead."""
    try:
        wid = _install_timing(hub, src, start=start is None)
    except Invalid as bad:
        raise AssertionError(bad.problems) from None
    if start:
        set_access(hub, wid, start=[start])
    return wid


INFO = '[[field]]\nname = "info"\ntype = "object"\n'
SKIP = '[[edge]]\nid = "skip"\nlabel = "Skip it"\nfrom = "waiting"\nto = "finished"\n'
CHECK = 'id = "check"\ntitle = "Check it"\nkind = "gate"\nmeaning = "I checked it"\n'


def clearing(src):
    """The chore's workflow, whose way out by skipping also clears its trail and writes a note in its info."""
    assert SKIP in src and CHECK in src
    return src.replace(SKIP, SKIP + '[[edge.do]]\nid = "unmark"\ntitle = "Clear the trail"\naction = "record.update"\n'
                       '[edge.do.params]\nset = { trail = "" }\n'
                       '[[edge.do]]\nid = "note"\ntitle = "Note the skip"\naction = "record.update"\n'
                       '[edge.do.params]\nset = { "info.note" = "skipped" }\n') \
        .replace(CHECK, CHECK + 'requires_links = ["partner", { rel = "parent", outcomes = ["pass"] }]\n')


@pytest.fixture
def chores(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    chore = CHORE.replace('[[field]]\nname = "trail"\n', INFO + '[[field]]\nname = "trail"\n')
    flow = 'workflow = { id = "chore-flow", when = "record.status in [\'waiting\', \'working\', \'checking\']" }'
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, chore.replace("{top}", ""), "chores")["version"])
    hub.approve_workflow(amara, "chore-flow", hub.propose_workflow(rana, clearing(CHORE_FLOW), "chores")["version"])
    give_workflow_to(hub, "chore-flow", "workshop-technician")
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, chore.replace("{top}", flow), "walked")["version"])
    hub._closers = 0
    return hub


def _step(hub, run, sid):
    return hub.workflow(run["workflow_id"], run["version"])[0].step(sid)


def _skip(hub, ref):
    run = _run(hub, ref)
    item = item_for(hub, run, "take")
    amara = M(hub, "amara")
    hub.engine.claim(amara, item)
    hub.engine.complete(amara, item, {"outcome": "skip"})
    return run


# ----------------------------------------------------------------------------- an update that clears nothing
def test_an_update_that_only_clears_what_the_record_never_held_changes_nothing_and_is_not_told(chores):
    hub = chores
    amara = M(hub, "amara")
    bare, marked = _chore(hub, "Bare", reason="not needed"), _chore(hub, "Marked", reason="not needed", trail="old")
    take = _step(hub, _run(hub, bare), "take")
    # the dialog says what skipping follows with: clearing a trail the chore never had is not one of them
    follows = lambda ref: [s.id for s in hub.engine.outcome_follows(_run(hub, ref), take, "skip")]  # noqa: E731
    assert "unmark" not in follows(bare) and "note" in follows(bare)
    assert "unmark" in follows(marked) and "note" in follows(marked)   # one that clears what is held is a change
    for ref in (bare, marked):
        _skip(hub, ref)
    t, i = bare.split("/", 1)
    row = hub.records.read(t, i)
    assert row["status"] == "finished" and row["info"] == {"note": "skipped"}   # a note under a path not there yet
    done = hub.db.runs.find_one({"workflow_id": "chore-flow", "record": bare})
    assert done["ctx"]["unmark"] == {"reference": bare, "unchanged": True}
    assert done["ctx"]["note"] == {"reference": bare}
    # no version of it was written for what changed nothing: one for its note, one for its move
    comments = [v.get("comment") for v in hub.db.record_versions.find({"type": t, "id": i}, sort="version")]
    assert len(comments) == 3, comments   # made, noted, moved
    ran = lambda ref: [r["step"] for m in hub.record_activity(amara, ref) for r in m["ran"]]  # noqa: E731
    told = lambda ref: [s["title"] for st in hub.record_journey(amara, ref)["stages"] for m in st["moves"]  # noqa: E731
                        for s in m["steps"]]
    assert "unmark" not in ran(bare) and "note" in ran(bare)
    assert "Clear the trail" not in told(bare) and "Note the skip" in told(bare)
    assert hub.records.read(*marked.split("/", 1))["trail"] == ""
    assert "unmark" in ran(marked) and "Clear the trail" in told(marked)
    t, i = marked.split("/", 1)
    assert len(list(hub.db.record_versions.find({"type": t, "id": i}))) == 4   # made, cleared, noted, moved


# ------------------------------------------------------------------------------- what a gate's links still need
def test_a_gate_says_what_its_record_needs_whichever_way_it_is_decided_and_what_only_some_ways_need(chores):
    hub = chores
    amara = M(hub, "amara")
    ref = _chore(hub, "Wiped", hours=2)
    run = _run(hub, ref)
    for sid in ("take", "do"):
        item = item_for(hub, run, sid)
        hub.engine.claim(amara, item)
        hub.engine.complete(amara, item, {"outcome": "took", "note": "n"} if sid == "take" else {"note": "wiped"})
    assert _status(hub, ref) == "checking"
    check = item_for(hub, hub.engine.run(run["id"]), "check")
    step = _step(hub, hub.engine.run(run["id"]), "check")
    always, by_outcome = hub.engine.links_needed(hub.engine.run(run["id"]), step)
    assert always == ["partner"] and by_outcome == {"pass": ["parent"]}
    seen = hub.engine.context(amara, check)["step"]
    hub.engine.claim(amara, check)
    with pytest.raises(Invalid, match="needs the chore to have: partner"):  # either way it ends, it needs a partner
        hub.engine.decide(amara, check, "fail", "again")
    other = _chore(hub, "Other")
    hub.update_record(amara, ref, {"partner": {"reference": other}})
    assert hub.engine.links_needed(hub.engine.run(run["id"]), step) == ([], {"pass": ["parent"]})
    with pytest.raises(Invalid, match="needs the chore to have: parent"):  # passing it needs the parent too
        hub.engine.decide(amara, check, "pass", "fine")
    hub.engine.decide(amara, check, "fail", "again")                       # failing it does not
    assert hub.engine.run(run["id"])["ctx"]["check"]["outcome"] == "fail"


# ----------------------------------------------------------------------- a record moved out from under its owner
REGROUP = '''id = "chore-regroup"
title = "Regroup a chore"
record = "Chore"
[trigger]
event = "record.updated:Chore"
[start]
label = "Go"
[[start.do]]
id = "note"
title = "Note it"
action = "record.update"
[start.do.params]
set = { trail = "regrouped" }
'''


def test_the_run_a_move_out_from_under_a_parent_started_reaches_the_places_above_it_the_record_left(chores):
    hub = chores
    amara = M(hub, "amara")
    _install(hub, REGROUP)
    grand = _chore(hub, "Grand")
    mid = _chore(hub, "Mid", parent={"reference": grand})
    new = _chore(hub, "New")
    stranger = _chore(hub, "Stranger")
    leaf = _chore(hub, "Leaf", parent={"reference": mid})
    hub.update_record(amara, leaf, {"parent": {"reference": new}})
    runs = hub.db.runs.find({"workflow_id": "chore-regroup", "record": leaf})
    (regroup,) = [r for r in runs if (r["ctx"]["run"].get("before") or {}).get("parent")]
    assert regroup["ctx"]["run"]["before"]["parent"] == {"reference": mid}   # what the change altered, as it was
    reaches = lambda run, ref: enginemod._advance_reaches(hub.engine, run, ref)  # noqa: E731
    assert reaches(regroup, leaf) and reaches(regroup, new)    # its own record, and the one it names now
    assert reaches(regroup, mid) and reaches(regroup, grand)   # the one it left, and what is above that
    assert not reaches(regroup, stranger)
    walking = _run(hub, leaf)                                  # the run the change did not start
    assert reaches(walking, new) and not reaches(walking, mid) and not reaches(walking, grand)
    # what the regroup run wrote, the chore's trail, is a change of its own: it never starts the regroup again
    assert hub.records.read(*leaf.split("/", 1))["trail"] == "regrouped"
    assert len([r for r in hub.db.runs.find({"workflow_id": "chore-regroup", "record": leaf})
                if (r["ctx"]["run"].get("before") or {}).get("trail")]) == 0
    assert hub.db.events.count({"action": "run.started", "run_id": regroup["id"]}) == 1


# ------------------------------------------------------------------------ a wait for a list of records to close
CRATE = '''id = "Crate"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["open", "shut"]
[lifecycle]
terminal = ["shut"]
field = "status"
initial = "open"
[[lifecycle.transition]]
from = ["open"]
to = "shut"
'''
TIDY = _wf("tidy-up", _walk(("all", 'kind = "wait"\nfor_each = "{{input.crates}}"\nuntil = "each_closed"\n'), ("report", TASK)),
           inputs='[[input]]\nname = "crates"\ntype = "list"\n')


@pytest.fixture
def crates(hub):
    hub.approve(M(hub, "amara"), "type", "Crate", hub.propose("type", M(hub, "rana"), CRATE, "crates")["version"])
    return hub


def _crate(hub, title):
    return f"Crate/{hub.create_record(M(hub, 'amara'), 'Crate', {'title': title})['id']}"


def test_a_wait_for_each_of_a_list_of_records_is_over_when_each_is_closed_and_no_one_is_told_while_it_waits(crates):
    hub = crates
    amara = M(hub, "amara")
    a, b = _crate(hub, "A"), _crate(hub, "B")
    run = hub.engine.start(M(hub, "jo"), _install(hub, TIDY), record=_pat(hub), inputs={"crates": [a, b]})
    assert hub.engine.run(run["id"])["steps"]["all"]["state"] == "waiting"
    assert not list(hub.db.items.find({"run_id": run["id"], "kind": "notice"}))   # a wait names no group: it tells no one
    hub.move_record(amara, a, "shut")
    assert hub.engine.run(run["id"])["steps"]["all"]["state"] == "waiting"   # one is shut, the other is open still
    hub.move_record(amara, b, "shut")
    after = hub.engine.run(run["id"])
    assert after["steps"]["all"]["state"] == "done" and after["ctx"]["all"]["waited_for"] == [a, b]
    assert after["steps"]["report"]["state"] == "active"
    # the page of the record the wait is on says what ended it: the move of the last record, and who made it
    (moved,) = [m for m in hub.record_activity(amara, _pat(hub)) if m["run"] == run["id"] and m["edge"] == "all-done"]
    assert moved["set_off"] == {"wait": "All", "timed_out": False, "time": False, "ref": b, "readable": True,
                                "change": "transitioned", "to": "shut", "by": "amara", "via": None, "workflow": None}


def test_a_wait_and_a_step_for_each_over_no_records_at_all_are_over_at_once_and_do_nothing(hub):
    def flow(wid, each):
        return _install(hub, _wf(wid, _walk(("all", 'kind = "wait"\nfor_each = "{{input.crates}}"\nuntil = "each_closed"\n'),
                                            ("send", 'kind = "automation"\naction = "workshop.notice-send"\n'
                                                     f'for_each = "{each}"\n'
                                                     '[state.work.params]\nrole = "workshop-technician"\n'
                                                     'text = "tidy {{each}}"\n')),
                                 inputs='[[input]]\nname = "crates"\ntype = "list"\n'))
    # the list never given, given empty, or read from an output the earlier step never made (nothing at all)
    for wid, each, given in (("nothing-given", "{{input.crates}}", {}), ("nothing-empty", "{{input.crates}}", {"crates": []}),
                             ("nothing-made", "{{all.nothing}}", {"crates": []})):
        run = hub.engine.start(M(hub, "jo"), flow(wid, each), record=_pat(hub), inputs=given)
        after = hub.engine.run(run["id"])
        assert after["steps"]["all"]["state"] == "done" and after["ctx"]["all"]["waited_for"] == [], wid
        assert after["steps"]["send"]["state"] == "done" and after["ctx"]["send"] == {"each": [], "passed_over": []}, wid


# ------------------------------------------------------ a wait another run's change to another record ends
PING = '''id = "chore-ping"
title = "Ping a chore"
record = "Chore"
[[input]]
name = "target"
type = "string"
required = true
[start]
label = "Go"
[[start.do]]
id = "ping"
title = "Ping it"
action = "record.update"
[start.do.params]
ref = "{{input.target}}"
set = { trail = "pinged" }
'''


def test_a_wait_ended_by_another_runs_work_on_another_record_names_that_run_and_the_record_it_was_for(chores):
    hub = chores
    amara = M(hub, "amara")
    _install(hub, PING, start="workshop-technician")   # amara starts it
    near, far = _chore(hub, "Near"), _chore(hub, "Far")
    watch = _wf("watch", _walk(("seen", 'kind = "wait"\nfor_each = "{{input.chores}}"\n'
                                       'until = "each_record.trail == \'pinged\'"\n'), ("report", TASK)),
                inputs='[[input]]\nname = "chores"\ntype = "list"\n')
    run = hub.engine.start(M(hub, "jo"), _install(hub, watch), record=_pat(hub), inputs={"chores": [far]})
    assert hub.engine.run(run["id"])["steps"]["seen"]["state"] == "waiting"
    pinger = hub.engine.run(hub.engine.start(amara, "chore-ping", record=near, inputs={"target": far})["id"])
    assert hub.engine.run(run["id"])["steps"]["seen"]["state"] == "done"
    (moved,) = [m for m in hub.record_activity(amara, _pat(hub)) if m["run"] == run["id"] and m["edge"] == "seen-done"]
    # an automation made the change, so no one is named: the work that did, and the record it was on, are
    assert moved["set_off"] == {"wait": "Seen", "timed_out": False, "time": False, "ref": far, "readable": True,
                                "change": "updated", "to": None, "by": None, "via": near, "workflow": "Ping a chore"}
    assert pinger["steps"]["ping"]["state"] == "done"


# ---------------------------------------------------------------------------------- work handed on, and taken
def test_the_note_on_a_decision_goes_with_the_work_it_sends_back_under_the_name_of_whoever_made_it(chores):
    hub = chores
    ref = _chore(hub, "Hall", hours=1)
    run = _run(hub, ref)
    amara = M(hub, "amara")
    for sid, answer in (("take", {"outcome": "took", "note": "n"}), ("do", {"note": "wiped"})):
        item = item_for(hub, run, sid)
        hub.engine.claim(amara, item)
        hub.engine.complete(amara, item, answer)
    check = item_for(hub, run, "check")
    hub.engine.claim(amara, check)
    hub.update_record(amara, ref, {"partner": {"reference": _chore(hub, "Other")}})   # what the gate asks of it
    hub.engine.decide(amara, check, "fail", "Wipe it again, the corners too")
    # sent back, the chore is in "working", a state with work of its own: the next pass takes it up there, and its
    # first work (Do it, not Take it up) has the note
    again = _run(hub, ref)
    assert again["id"] != run["id"] and again["ctx"]["run"]["previous"] == run["id"]
    (first,) = [i for i in hub.db.items.find({"run_id": again["id"], "step_id": "do"})]
    assert first["note"] == "Note from Amara Okafor: Wipe it again, the corners too"
    seq = hub.db.events.find_one({"action": "gate.decided", "subject": f"item:{check}"})["seq"]
    assert hub.engine.hand_note(seq) == "Note from Amara Okafor: Wipe it again, the corners too"
    assert hub.engine.hand_note(None) == "" and hub.engine.hand_note(10 ** 9) == ""
    # whoever made the move may be gone by the time it is read again: their id still says who
    hub.db.members.delete({"id": "amara"})
    assert hub.engine.hand_note(seq) == "Note from amara: Wipe it again, the corners too"


def test_taking_work_again_is_the_same_taking_and_is_told_once(chores):
    hub = chores
    ref = _chore(hub, "Hall")
    item = item_for(hub, _run(hub, ref), "take")
    amara = M(hub, "amara")
    first = hub.engine.claim(amara, item)
    again = hub.engine.claim(amara, item)
    assert first["status"] == again["status"] == "claimed" and again["claimed_by"] == "amara"
    assert hub.db.events.count({"action": "item.claimed", "subject": f"item:{item}"}) == 1
