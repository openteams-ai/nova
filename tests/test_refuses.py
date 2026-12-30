"""Every way out of a state changes the state. A try that comes to nothing (an export that cannot be read, a form that is not released) refuses the answer that
took the edge, in the script's own words (``refuses``), so the work stays open and the record never goes round to where it is."""
from pathlib import Path

import pytest
import station
from conftest import M, give_workflow_to, item_for, run_on
from test_subtasks import HEAD, TYPE, edge, moves, open_work, state, status, task

from nova import states, workflows
from nova.hub import Invalid

ROOT = Path(__file__).resolve().parents[1]
DID: list = []
SEEN: list = []   # for each script: the record's state as it ran, and whose answer was being taken (this run's, another run's)
FAILS: set = set()
DECIDE = '[[state.work]]\nid = "sign"\ntitle = "Sign it off"\nkind = "gate"\nsigner = "person"\nmeaning = "I approve it"\n'


def do(aid, more=""):
    return f'[[edge.do]]\nid = "{aid}"\ntitle = "Run {aid}"\naction = "test.do"\nparams = {{ name = "{aid}" }}\n{more}'


FLOW = (HEAD + state("draft", task("piece", script=False)) + state("review", DECIDE) + state("done")
        + edge("written", "draft", "review", do("load", "refuses = true\n"))
        + edge("approve", "review", "done", do("first") + do("make", "refuses = true\n")) + edge("return", "review", "draft"))


def act_do(engine, run, step, params, actor):
    engine.hub.update_record(actor, run["record"], {"title": f"by {params['name']}"}, run_id=run["id"])
    SEEN.append((params["name"], engine.hub.records.read(*run["record"].split("/"))["status"], engine._answering(run["id"]), engine._answering("run-another")))
    if params["name"] in FAILS:
        raise ValueError(f"{params['name']}: the export cannot be read")
    DID.append(params["name"])


@pytest.fixture
def go(hub):
    def start(flow=FLOW):
        DID.clear(), FAILS.clear(), SEEN.clear()
        hub.pack.actions["test.do"] = act_do
        rana, amara = M(hub, "rana"), M(hub, "amara")
        hub.approve(amara, "type", "Writeup", hub.propose("type", rana, TYPE, "one")["version"])
        try:
            hub.approve_workflow(amara, "pieces-flow", hub.propose_workflow(rana, flow, "one")["version"])
        except Invalid as exc:
            raise AssertionError(exc.problems) from None
        give_workflow_to(hub, "pieces-flow", "workshop-technician")
        ref = f"Writeup/{hub.create_record(amara, 'Writeup', {'title': 'Hoist report'})['id']}"
        return ref, run_on(hub, ref, "pieces-flow"), amara
    return start


def title(hub, ref):
    return hub.records.read(*ref.split("/"))["title"]


def test_an_answer_refused_by_the_script_of_its_edge_keeps_nothing_and_stays_open(hub, go):
    ref, run, who = go()
    FAILS.add("load")
    events, at = hub.db.events.count({}), moves(hub, ref)
    with pytest.raises(Invalid) as refused:
        hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "a"})
    assert str(refused.value) == "load: the export cannot be read"
    assert hub.db.events.count({}) == events and moves(hub, ref) == at and title(hub, ref) == "Hoist report"      # nothing of the try is left
    assert status(hub, ref) == "draft" and open_work(hub, run) == ["piece"] and "piece" not in hub.engine.run(run["id"])["ctx"]
    FAILS.clear()
    hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "a"})
    assert status(hub, ref) == "review" and DID == ["load"] and moves(hub, ref) == at + 1
    # the record moves once the script has had its say, though the state has this one way out; and no other run's answer is refused by it
    assert SEEN == [("load", "draft", "piece", None)] * 2 and hub.engine._answering(run["id"]) is None


def test_a_refused_decision_is_not_signed_and_undoes_what_ran_before_it(hub, go):
    ref, run, who = go()
    hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "a"})
    FAILS.add("make")
    signed = hub.db.events.count({"signed": {"$ne": None}})
    with pytest.raises(Invalid, match="make: the export cannot be read"):
        hub.engine.decide(who, item_for(hub, run, "sign"), "approve", "fine")
    assert hub.db.events.count({"signed": {"$ne": None}}) == signed and status(hub, ref) == "review" and title(hub, ref) == "by load"
    st = hub.engine.run(run["id"])["steps"]
    assert open_work(hub, run) == ["sign"] and st["first"]["state"] == st["make"]["state"] == "pending"
    hub.engine.decide(who, item_for(hub, run, "sign"), "return", "not yet")              # another way out is not held by it
    assert status(hub, ref) == "draft"


def test_with_no_answer_to_refuse_it_fails_as_any_script_does(hub, go):
    ref, run, who = go()
    hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "a"})
    FAILS.update({"first", "make"})
    hub.engine.decide(who, item_for(hub, run, "sign"), "approve", "fine")                # the first one refuses nothing: it fails, and the owners are told
    assert hub.engine.run(run["id"])["steps"]["first"]["state"] == "failed" and status(hub, ref) == "review"
    FAILS.discard("first")
    hub.engine.retry(who, run["id"], "first")                                            # tried again by an owner, long after the decision
    st = hub.engine.run(run["id"])["steps"]
    assert st["first"]["state"] == "done" and st["make"]["state"] == "failed" and "cannot be read" in st["make"]["error"]
    FAILS.clear()
    hub.engine.retry(who, run["id"], "make")
    assert status(hub, ref) == "done"


@pytest.mark.parametrize("was, now", [
    ("refuses = true\n", "refuses = false\n"), ("refuses = true\n", 'refuses = true\non_fail = "done"\n'), ("refuses = true\n", "refuses = true\nrun_anyway = true\n"),
    ("refuses = true\n", "refuses = true\nunread = true\n"), ('action = "test.do"\n', 'block = "range-check"\n'),
])
def test_refuses_is_for_an_action_that_nothing_else_is_said_of(hub, go, was, now):
    go()
    with pytest.raises(Invalid) as refused:
        hub.propose_workflow(M(hub, "rana"), FLOW.replace(was, now, 1), "a change")
    assert any("refuses is true, on an action of an edge out of" in p for p in refused.value.problems), refused.value.problems


def test_an_own_action_cannot_refuse_for_it_runs_after_the_answer_is_taken(hub, go):
    go()
    with pytest.raises(Invalid) as refused:
        hub.propose_workflow(M(hub, "rana"), FLOW.replace('action = "test.do"', 'action = "own.tidy"', 1), "a change")
    assert any("own.tidy runs after the answer is taken, so it cannot refuse it" in p for p in refused.value.problems), refused.value.problems
    assert any("there is no action 'own.tidy'" in p for p in refused.value.problems), refused.value.problems   # (asked of the name by itself)


def test_refuses_needs_an_answer_so_a_script_s_own_way_out_has_none(hub, go):
    go()
    auto = FLOW.replace(task("piece", script=False), '[[state.work]]\nid = "piece"\ntitle = "Look"\nkind = "automation"\naction = "test.do"\nparams = { name = "piece" }\n')
    with pytest.raises(Invalid) as refused:
        hub.propose_workflow(M(hub, "rana"), auto, "a change")
    assert any("refuses is true, on an action of an edge out of" in p for p in refused.value.problems), refused.value.problems


@pytest.mark.parametrize("more, says", [
    (edge("again", "review", "review"), "edge Go again: it leads back to 'Review'"),
    (edge("again", "review", "done", '[[edge.do]]\nid = "round"\nwhen = "piece.note == \'a\'"\nto = "review"\n'), "automation round: it leads back to 'Review'"),
    (edge("again", "review", "done", do("again-do", 'on_fail = "review"\n')), "when it fails, it leads back to 'Review'"),
])
def test_a_new_version_with_a_way_out_that_leads_back_to_its_state_is_refused(hub, go, more, says):
    go()
    with pytest.raises(Invalid) as refused:
        hub.propose_workflow(M(hub, "rana"), FLOW + more, "a change")
    assert any(says in p for p in refused.value.problems), refused.value.problems


def test_a_start_of_nova_reads_one_in_force_since_before(hub, go):
    go()
    old = FLOW + edge("again", "review", "review")
    assert hub.check_workflow(old, legacy=True).id == "pieces-flow"
    with pytest.raises(workflows.DefinitionError):
        hub.check_workflow(old)


def test_one_in_force_since_before_goes_round_to_its_state_as_it_did(hub, go, monkeypatch):
    """Its state is a stop inside the record's status, so the same run goes round to it. (One that is a status is walked on by a new pass:
    test_pass_after_a_failed_move.py.)"""
    monkeypatch.setattr("nova.hub.leads_back", lambda shape: [])                         # approved before the rule
    ref, run, who = go(FLOW.replace(do("make", "refuses = true\n"), do("make", 'on_fail = "review"\n')).replace('"review"', '"checking"'))
    hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "a"})
    monkeypatch.undo()
    FAILS.add("make")
    hub.engine.decide(who, item_for(hub, run, "sign"), "approve", "fine")
    now = hub.engine.run(run["id"])
    assert now["status"] == "running" and open_work(hub, run) == ["sign"] and status(hub, ref) == "draft"
    assert now["laps"][-1]["to"] == "checking" and now["laps"][-1]["steps"]["make"]["failed_over"]
    FAILS.clear()
    hub.engine.decide(who, item_for(hub, run, "sign"), "approve", "fine")
    assert hub.engine.run(run["id"])["steps"]["make"]["state"] == "done" and DID[-1] == "make"      # tried again, in the same run


def test_one_in_force_since_before_runs_on_and_its_next_version_is_held_to_the_rule(monkeypatch):
    h = station.org(monkeypatch)
    wf, row = h.workflow("station-permit")
    assert len(states.leads_back(wf.shape)) == 4                                         # kept as it was written: Check again, Use this form, and Make a new form twice
    with pytest.raises(Invalid) as refused:
        h.propose_workflow(h.member("sophie"), row["source"].replace("Permit form missing", "No permit form"), "its words")
    assert sum("the state it leaves" in p for p in refused.value.problems) == 4


def test_no_workflow_nova_ships_leads_back_to_the_state_it_leaves():
    shipped = sorted([*(ROOT / "modules").glob("*/workflows/*.json"), *(ROOT / "overlays").glob("*/workflows/*.json")])
    assert len(shipped) > 10
    for path in shipped:
        assert states.leads_back(workflows.parse(path.read_text()).shape or {}) == [], path.name
