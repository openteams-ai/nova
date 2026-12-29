"""A workflow written as its record's states and the edges between them (nova/states.py): people choose the
edge, never the state; an edge's condition says whether it is offered; automations run on the edge and may divert
the record; an automated state leaves by the first edge whose condition holds."""
import pytest

from nova import workflows as wfmod

HEAD = '''id = "w"
title = "W"
record = "Reading"
'''


def parse(body):
    return wfmod.parse(HEAD + body)


def problems(body):
    with pytest.raises(wfmod.DefinitionError) as bad:
        parse(body)
    return " | ".join(bad.value.problems)


PICK = '''
[start]
to = "open"
[[state]]
id = "open"
[[state.work]]
id = "decide"
kind = "gate"
meaning = "I decided"
[[edge]]
id = "yes"
from = "open"
to = "done"
when = "input.ok == true"
[[edge.do]]
id = "tell"
action = "workshop.notice-send"
params = { role = "workshop-technician", text = "yes" }
[[edge.do]]
id = "escalate"
action = "workshop.notice-send"
when = "input.big == true"
to = "held"
params = { role = "workshop-technician", text = "big" }
[[edge]]
id = "no"
from = "open"
to = "done"
[[state]]
id = "held"
terminal = true
[[state]]
id = "done"
terminal = true
'''


def test_the_work_offers_its_edges_and_the_edge_runs_its_automations():
    wf = parse(PICK)
    d = wf.step("decide")
    assert d.outcomes == ["yes", "no"] and d.outcome_when == {"yes": "input.ok == true"}
    assert d.after == ["start--to"]
    tell = wf.step("tell")
    assert tell.on_edge == "yes" and tell.needs == ["decide"] and tell.when == "decide.outcome == 'yes'"
    esc = wf.step("escalate")
    assert esc.state == "held" and esc.after == ["decide", "tell"]  # an edge automation waits for every earlier one (it says run_anyway otherwise)
    assert arrive_after(wf) == ["decide", "tell", "escalate"]
    arrive = wf.step("yes--to")
    assert arrive.state == "done" and "not (input.big == true)" in arrive.when  # a diversion wins
    assert [x["id"] for x in wf.shape["edges"]] == ["yes", "no"]
    assert wf.shape["edges"][0]["lands"] == ["done", "held"]


def test_an_automated_state_leaves_by_the_first_edge_whose_condition_holds():
    wf = parse('''
[start]
to = "checking"
[[state]]
id = "checking"
[[state.work]]
id = "check"
kind = "automation"
action = "workshop.clock-now"
[[edge]]
id = "hot"
from = "checking"
to = "urgent"
when = "check.now > '2'"
[[edge]]
id = "cold"
from = "checking"
to = "normal"
[[state]]
id = "urgent"
terminal = true
[[state]]
id = "normal"
terminal = true
''')
    assert wf.step("check").outcomes == [] and wf.step("check").after == ["start--to"]
    assert wf.step("checking--route").route == [["hot", "check.now > '2'"], ["cold", None]]
    assert wf.step("hot--to").when == "checking--route.edge == 'hot'"
    assert wf.step("cold--to").when == "checking--route.edge == 'cold'"
    assert wf.shape["states"][0]["automated"] is True


def test_what_a_states_workflow_may_not_say():
    assert "no edge leads out" in problems('''
[start]
to = "a"
[[state]]
id = "a"
[[state.work]]
id = "w"
kind = "task"
''')
    assert "says when it diverts" in problems(PICK.replace('when = "input.big == true"\n', ""))
    assert "not as a list of [[steps]]" in problems(PICK + '[[steps]]\nid = "x"\ntitle = "x"\nkind = "task"\n')
    assert "worked by people or automated" in problems(PICK.replace(
        '[[state.work]]\nid = "decide"', '[[state.work]]\nid = "auto"\nkind = "automation"\naction = "workshop.clock-now"\n'
        '[[state.work]]\nid = "decide"'))
    assert "give edge first its when" in problems('''
[start]
to = "a"
[[state]]
id = "a"
[[state.work]]
id = "w"
kind = "automation"
action = "workshop.clock-now"
[[edge]]
id = "first"
from = "a"
to = "b"
[[edge]]
id = "second"
from = "a"
to = "b"
[[state]]
id = "b"
terminal = true
''')


def arrive_after(wf):
    return wf.step("yes--to").after


def test_an_edge_automation_may_wait_for_an_earlier_one_on_its_edge_it_does_not_read():
    """``after`` on an edge's automation: it waits for that earlier automation of the same edge (as well as for those
    whose output it reads); naming one of another edge, or a later one, is a problem."""
    waits = PICK.replace('id = "escalate"\n', 'id = "escalate"\nafter = ["tell"]\n')
    assert parse(waits).step("escalate").after == ["decide", "tell"]
    assert "not an earlier automation of edge yes" in problems(PICK.replace('id = "tell"\n', 'id = "tell"\nafter = ["escalate"]\n'))
    assert "not an earlier automation of edge yes" in problems(PICK.replace('id = "escalate"\n', 'id = "escalate"\nafter = ["decide"]\n'))
    assert "a list of earlier automations" in problems(PICK.replace('id = "escalate"\n', 'id = "escalate"\nafter = 3\n'))


def test_an_edge_automation_may_say_where_the_record_goes_if_it_fails():
    """``on_fail`` on an edge's automation: a step the engine runs only when that automation fails, moving the record
    to the state named; it lands there like any move (that state's work follows it)."""
    wf = parse(PICK.replace('id = "tell"\n', 'id = "tell"\non_fail = "held"\n').replace(
        '[[state]]\nid = "held"\nterminal = true\n', '[[state]]\nid = "held"\n[[state.work]]\nid = "look"\nkind = "task"\n'
        'skill = "x"\n') + '''
[[edge]]
id = "looked"
from = "held"
to = "done"
''')
    fb = wf.step("tell--failed")
    assert fb.state == "held" and fb.on_edge == "yes" and fb.after == ["tell"] and fb.needs == ["tell"]
    assert fb.when == "false"  # never on its own: the automation done, it is skipped
    assert "tell--failed" in wf.step("look").after
    assert "held" in wf.shape["edges"][0]["lands"]
    assert "on_fail 'nowhere' is not one of the workflow's states" in problems(
        PICK.replace('id = "tell"\n', 'id = "tell"\non_fail = "nowhere"\n'))


def test_an_edge_back_to_its_own_state_does_not_hold_up_its_work():
    """A state's work waits for every move that may land the record there; an edge from a state back to itself ends
    the pass, so its move is not one the work waits for (it could never come before the work)."""
    wf = parse('''
[start]
to = "open"
[[state]]
id = "open"
[[state.work]]
id = "write"
kind = "task"
[[edge]]
id = "written"
from = "open"
to = "done"
[[edge]]
id = "not-needed"
from = "open"
to = "open"
[[state]]
id = "done"
terminal = true
''')
    assert wf.step("write").after == ["start--to"]
    assert wf.shape["edges"][1]["ends_pass"] == ["open"]


ROUTED = '''id = "routed"
title = "Routed"
record = "Customer"
[start]
to = "checking"
[[state]]
id = "checking"
[[state.work]]
id = "look"
kind = "automation"
action = "context.set"
params = { looked = true }
[[edge]]
id = "local"
from = "checking"
to = "near"
when = "record.gender != 'other'"
[[edge.do]]
id = "mark"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
gender = "other"
[[edge]]
id = "away"
from = "checking"
to = "far"
[[state]]
id = "near"
terminal = true
[[state]]
id = "far"
terminal = true
'''


def test_an_automated_state_chooses_its_edge_once():
    """The edge out of an automated state is chosen once, when its work is done (``<state>--route``): the edges'
    steps read that choice, so an edge that changes what the conditions read cannot send the record down a second."""
    wf = wfmod.parse(ROUTED)
    route = wf.step("checking--route")
    assert route.after == ["look"] and route.route == [["local", "record.gender != 'other'"], ["away", None]]
    assert wf.step("mark").when == "checking--route.edge == 'local'" and "checking--route" in wf.step("mark").after
    assert wf.step("away--to").when == "checking--route.edge == 'away'"


def test_a_record_routed_on_its_own_field_goes_one_way(hub):
    from conftest import M, give_workflow_to
    p = hub.propose_workflow(M(hub, "jo"), ROUTED, "routing")
    hub.approve_workflow(M(hub, "rana"), "routed", p["version"])
    give_workflow_to(hub, "routed", "workshop-front-desk")
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "routed", record=pat)["id"])
    assert hub.records.read(*pat.split("/"))["gender"] == "other"  # the local edge changed what its condition read
    assert run["status"] == "completed" and run["at"] == "near"
    assert run["ctx"]["checking--route"] == {"edge": "local"}
    assert run["steps"]["away--to"]["state"] == "skipped" and run["steps"]["local--to"]["state"] == "done"


ACTS = '''id = "acts"
title = "Acts"
record = "Customer"
[start]
label = "Swept"
[[start.do]]
id = "note"
action = "context.set"
params = { swept = true }
[[start.do]]
id = "again"
action = "context.set"
params = { seen = "{{note.swept}}" }
'''


def test_a_workflow_that_only_acts_never_moves_its_record():
    """A sweep: ``[start]`` has automations and no ``to``, and there are no states or edges. Its automations are its
    only steps; no step moves the record, so the run ends once they are done."""
    wf = wfmod.parse(ACTS)
    assert [s.id for s in wf.steps] == ["note", "again"]
    assert not any(s.state for s in wf.steps)
    assert wf.step("again").after == ["note"]  # it reads note's output
    assert wf.shape["start"]["to"] is None and wf.shape["states"] == [] and wf.shape["edges"] == []
    # it only acts when it has nothing else: with no automations, or with states, [start] must say where to go
    assert "say which state a record enters in" in problems('[start]\nlabel = "x"\n')
    assert "say which state a record enters in" in problems(
        '[start]\n[[start.do]]\nid = "n"\naction = "context.set"\nparams = { a = 1 }\n[[state]]\nid = "a"\nterminal = true\n')


def test_a_run_of_a_workflow_that_only_acts_ends_once_its_automations_are_done(hub):
    from conftest import M, give_workflow_to
    p = hub.propose_workflow(M(hub, "jo"), ACTS, "sweeping")
    hub.approve_workflow(M(hub, "rana"), "acts", p["version"])
    give_workflow_to(hub, "acts", "workshop-front-desk")
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    before = hub.records.read(*pat.split("/"))
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "acts", record=pat)["id"])
    assert run["status"] == "completed" and not run.get("at")
    assert run["steps"]["note"]["state"] == "done" and run["steps"]["again"]["state"] == "done"
    assert hub.records.read(*pat.split("/")) == before  # nothing moved, nothing written


def test_the_hubs_own_workflows_are_written_as_workflows_that_only_act(hub):
    """The homes of the hub's own notices (an event no workflow took, an emergency access, a member's account, a
    change waiting for approval, a mention) are about no record type: each is a workflow that only acts, read by
    the same rules as any workflow, with the one step its notices are about. None is a list of steps."""
    from nova.credentials import ACCOUNT_SOURCE, ACCOUNT_WORKFLOW
    from nova.engine import UNHANDLED_SOURCE, UNHANDLED_WORKFLOW
    from nova.hub import APPROVAL_SOURCE, APPROVAL_WORKFLOW
    from nova.mentions import MENTION_SOURCE, MENTION_WORKFLOW
    from nova.restrictions import OVERRIDE_SOURCE, OVERRIDE_WORKFLOW
    homes = {UNHANDLED_WORKFLOW: (UNHANDLED_SOURCE, "look"), OVERRIDE_WORKFLOW: (OVERRIDE_SOURCE, "review"),
             ACCOUNT_WORKFLOW: (ACCOUNT_SOURCE, "look"), APPROVAL_WORKFLOW: (APPROVAL_SOURCE, "look"),
             MENTION_WORKFLOW: (MENTION_SOURCE, "look")}
    for wid, (source, step) in homes.items():
        assert "[[steps]]" not in source
        wf = wfmod.parse(source)  # by today's rules, as a proposal would be
        assert wf.id == wid and not wf.record and [s.id for s in wf.steps] == [step]
        assert wf.shape["start"]["to"] is None and wf.shape["states"] == [] and wf.shape["edges"] == []
        got, row = hub.workflow(wid, 0)  # what a page that shows one of its runs reads
        assert [s.id for s in got.steps] == [step] and row["version"] == 0 and row["source"] == source
    assert wfmod.acts_only_source("x", 'A "quoted" title', "It's a summary", "look", "Look") == (
        'id = "x"\ntitle = "A \\"quoted\\" title"\nsummary = "It\'s a summary"\n\n[start]\nlabel = "Told"\n\n'
        '[[start.do]]\nid = "look"\ntitle = "Look"\naction = "context.set"\n')


SAYS_WHY = '''id = "says-why"
title = "Says why"
record = "Customer"
[start]
to = "review"
[[state]]
id = "review"
[[state.work]]
id = "decide"
kind = "gate"
meaning = "I decided"
say_why = ["send-back"]
[[edge]]
id = "approve"
from = "review"
to = "done"
[[edge]]
id = "send-back"
label = "Send back to the SME"
from = "review"
to = "returned"
[[state]]
id = "done"
terminal = true
[[state]]
id = "returned"
terminal = true
'''


def test_a_refused_decision_names_the_move_by_its_label_not_its_edge_id(hub):
    """A decision ``say_why`` asks a comment of, made without one, is refused in the words of the move as people see
    it, saying what to do; a decision that is none of the gate's ways out lists them by their labels too."""
    from conftest import M, give_workflow_to, item_for
    from nova.hub import Invalid
    p = hub.propose_workflow(M(hub, "jo"), SAYS_WHY, "saying why")
    hub.approve_workflow(M(hub, "rana"), "says-why", p["version"])
    give_workflow_to(hub, "says-why", "workshop-front-desk")
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    run = hub.engine.start(M(hub, "jo"), "says-why", record=pat)
    iid = item_for(hub, run, "decide")
    with pytest.raises(Invalid) as no_why:
        hub.engine.decide(M(hub, "jo"), iid, "send-back", "  ")
    assert str(no_why.value) == "Send back to the SME needs a comment: say why."
    with pytest.raises(Invalid) as none_of:
        hub.engine.decide(M(hub, "jo"), iid, "shelve", "")
    assert str(none_of.value) == "the decision is one of: Approve, Send back to the SME"
    with pytest.raises(Invalid) as not_failed:  # a retry of a step names it by its title, not its id, too
        hub.engine.retry(M(hub, "rana"), run["id"], "decide")
    assert str(not_failed.value) == f"'{hub.workflow('says-why')[0].step('decide').title}' has not failed"
    hub.engine.decide(M(hub, "jo"), iid, "send-back", "The budget is missing")  # with its reason, it goes through
    assert hub.engine.run(run["id"])["at"] == "returned"


def test_a_gate_says_what_the_comment_of_an_outcome_is_for_when_it_is_not_why(hub):
    """``why_words``: the comment an outcome needs may be a receipt, not a reason; the refusal and the dialog say so."""
    from conftest import M, give_workflow_to, item_for
    from nova.hub import Invalid
    doc = SAYS_WHY.replace('say_why = ["send-back"]', 'say_why = ["approve", "send-back"]\nwhy_words = { approve = "give the receipt" }')
    p = hub.propose_workflow(M(hub, "jo"), doc.replace('id = "says-why"', 'id = "says-receipt"'), "saying what for")
    hub.approve_workflow(M(hub, "rana"), "says-receipt", p["version"])
    give_workflow_to(hub, "says-receipt", "workshop-front-desk")
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    run = hub.engine.start(M(hub, "jo"), "says-receipt", record=pat)
    iid = item_for(hub, run, "decide")
    with pytest.raises(Invalid) as no_receipt:
        hub.engine.decide(M(hub, "jo"), iid, "approve", " ")
    assert str(no_receipt.value) == "Approve needs a comment: give the receipt."
    with pytest.raises(Invalid) as no_why:   # an outcome without words of its own still says why
        hub.engine.decide(M(hub, "jo"), iid, "send-back", "")
    assert str(no_why.value) == "Send back to the SME needs a comment: say why."


GOES_ROUND = '''id = "goes-round"
title = "Goes round"
record = "Customer"
[start]
to = "drafting"
[[start.do]]
id = "opened"
action = "context.set"
params = { opened = true }
[[state]]
id = "drafting"
[[state.work]]
id = "write"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "written"
from = "drafting"
to = "checking"
[[state]]
id = "checking"
[[state.work]]
id = "check"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "checked"
from = "checking"
to = "review"
[[state]]
id = "review"
[[state.work]]
id = "decide"
kind = "gate"
meaning = "I decided"
[[edge]]
id = "approve"
from = "review"
to = "done"
[[edge]]
id = "send-back"
label = "Send back to checking"
from = "review"
to = "checking"
[[edge.do]]
id = "noted"
action = "context.set"
params = { sent_back = true }
[[state]]
id = "done"
terminal = true
'''


def test_a_send_back_to_a_stop_of_the_run_goes_round_in_the_same_run(hub):
    """A move the run makes along its own edge back round a loop to a stop (a state the record's status has no value
    for) goes round within the run: its work there is open again, with the Note of the send-back that sent it, and
    nothing before the stop (the start edge's automations, the drafting) runs again. No new run starts, however many
    times it goes round; the run keeps each time round (``laps``)."""
    from conftest import M, give_workflow_to, item_for
    p = hub.propose_workflow(M(hub, "jo"), GOES_ROUND, "going round")
    hub.approve_workflow(M(hub, "rana"), "goes-round", p["version"])
    give_workflow_to(hub, "goes-round", "workshop-front-desk")
    assert hub.workflow("goes-round")[0].shape["edges"][3]["ends_pass"] == ["checking"]
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    run = hub.engine.start(M(hub, "jo"), "goes-round", record=pat)
    hub.engine.complete(M(hub, "jo"), item_for(hub, run, "write"), {"done": True})
    for n, why in enumerate(["The setting is missing", "Say which arm"], 1):
        hub.engine.complete(M(hub, "jo"), item_for(hub, run, "check"), {"done": True})
        hub.engine.decide(M(hub, "jo"), item_for(hub, run, "decide"), "send-back", why)
        runs = hub.db.runs.find({"record": pat, "workflow_id": "goes-round"})
        assert [r["id"] for r in runs] == [run["id"]] and runs[0]["status"] == "running"   # one run, going on
        now = hub.engine.run(run["id"])
        assert now["at"] == "checking" and len(now["laps"]) == n and now["laps"][-1]["to"] == "checking"
        assert now["steps"]["write"]["state"] == "done" and now["steps"]["decide"]["state"] == "pending"
        assert now["ctx"]["noted"] == {"sent_back": True}   # what the run did is kept
        ran = [e["data"]["step"] for e in hub.db.events.find({"action": "action.ran", "run_id": run["id"]})]
        assert ran.count("opened") == 1 and ran.count("noted") == n   # the start edge's automation ran once
        assert hub.db.items.get(item_for(hub, run, "check"))["note"] == f"Note from {M(hub, 'jo')['name']}: {why}"
        with pytest.raises(AssertionError):
            item_for(hub, run, "write")   # the drafting is not done again
    hub.engine.complete(M(hub, "jo"), item_for(hub, run, "check"), {"done": True})
    hub.engine.decide(M(hub, "jo"), item_for(hub, run, "decide"), "approve", "")
    done = hub.engine.run(run["id"])
    assert done["status"] == "completed" and done["at"] == "done"
    assert hub.db.runs.count({"record": pat, "workflow_id": "goes-round"}) == 1   # and no new pass after it ends


WORKED_OUT = {"state": '"done"', "route": '[["yes", "true"]]', "needs": '["decide"]', "on_edge": '"yes"',
              "at_state": '"open"', "outcome_when": '{ yes = "true" }', "outcome_labels": '{ yes = "Yes" }',
              "outcomes": '["yes", "no"]'}


@pytest.mark.parametrize("key", sorted(WORKED_OUT))
def test_what_the_workflow_works_out_is_never_written_on_work_or_on_an_automation(key):
    """Which edge a step runs on, where it moves the record, what it waits for and which outcomes it offers come
    from the states and edges. Written by hand on a state's work or an edge's automation, each is refused: a file
    that said ``on_edge`` or ``at_state`` of its own would be read by the record's history as something else."""
    said = f"{key} = {WORKED_OUT[key]}\n"
    on_work = PICK.replace('id = "decide"\n', 'id = "decide"\n' + said, 1)
    on_automation = PICK.replace('id = "tell"\n', 'id = "tell"\n' + said, 1)
    assert on_work != PICK and on_automation != PICK
    assert f"work decide: {key} is the workflow's to work out" in problems(on_work)
    assert f"automation tell: {key} is the workflow's to work out" in problems(on_automation)


def test_an_id_with_a_double_dash_is_the_workflows_own_to_make():
    """``<edge>--to``, ``<state>--route`` and ``<step>--failed`` are the steps the workflow makes itself: no state,
    work or automation is given an id with a double dash, as no edge is."""
    for old, new, where in (('id = "open"\n[[state.work]]', 'id = "op--en"\n[[state.work]]', "state op--en"),
                            ('id = "decide"', 'id = "de--cide"', "work de--cide"),
                            ('id = "tell"', 'id = "tell--to"', "automation tell--to")):
        assert old in PICK
        assert f"{where}: an id has single dashes only" in problems(PICK.replace(old, new))


def test_do_that_is_not_a_list_of_automations_is_a_problem_said_in_words():
    """A file is read from anywhere (the editor, an import): whatever stands where an edge's automations go, the
    answer is a problem in words, never an error of the hub's own."""
    from nova.states import compile_states
    for doc, where in (({"start": {"to": "a"}, "state": [{"id": "a", "terminal": True}], "edge": [{"id": "e", "from": "a", "to": "a",
                                                                                 "do": 5}]}, "edge e"),
                       ({"start": {"to": "a", "do": "x"}, "state": [{"id": "a", "terminal": True}]}, "start")):
        found: list = []
        compile_states(doc, found)
        assert any(p.startswith(f"{where}: do is a list of automations") for p in found), found
    one: list = []  # a single table where a list of them goes is that one automation
    steps, _ = compile_states({"start": {"do": {"id": "n", "action": "context.set"}}}, one)
    assert [s["id"] for s in steps] == ["n"] and not one


def test_a_key_a_workflow_does_not_have_is_refused_not_ignored():
    """A setting misspelt was dropped without a word, and the workflow ran without it (a wait with no ``until``, a
    task with no ``due``). Each table of a workflow takes the keys it has; any other is named, with the nearest."""
    for old, new, says in (
            ('title = "W"\n', 'title = "W"\nsumary = "S"\n', 'workflow: unknown key "sumary" (did you mean "summary"?)'),
            ('record = "Reading"\n', 'record = "Reading"\n[trigger]\nscedule = "daily 07:00"\n',
             'trigger: unknown key "scedule" (did you mean "schedule"?)'),
            ('[start]\nto = "open"\n', '[start]\nto = "open"\nlable = "In"\n',
             'start: unknown key "lable" (did you mean "label"?)'),
            ('meaning = "I decided"\n', 'meaning = "I decided"\ndue_in = "2d"\n',
             'state open: work decide: unknown key "due_in"'),
            ('id = "tell"\n', 'id = "tell"\nparms = { role = "workshop-technician" }\n',
             'edge yes: automation tell: unknown key "parms" (did you mean "params"?)')):
        text = (HEAD + PICK).replace(old, new, 1)
        assert text != HEAD + PICK
        with pytest.raises(wfmod.DefinitionError) as bad:
            wfmod.parse(text)
        assert any(p.startswith(says) for p in bad.value.problems), bad.value.problems
    # what the workflow works out is refused in its own words, once, not also as a key it does not know
    said = " | ".join(p for p in problems(PICK.replace('id = "decide"\n', 'id = "decide"\non_edge = "yes"\n', 1))
                      .split(" | ") if "on_edge" in p)
    assert said == "state open: work decide: on_edge is the workflow's to work out from its states and edges"
    with pytest.raises(wfmod.DefinitionError) as bad:  # a trigger that is no table is said so, not an error
        wfmod.parse('id = "w"\ntitle = "W"\ntrigger = "daily"\n[start]\n[[start.do]]\nid = "n"\naction = "context.set"\n')
    assert any(p.startswith("trigger: a table") for p in bad.value.problems)


def test_a_person_s_step_may_say_in_a_line_where_the_earlier_work_it_reads_is():
    said = PICK.replace('meaning = "I decided"', 'meaning = "I decided"\ncontext = ["record"]\n'
                        'context_note = "The draft is this record\'s own file."')
    assert parse(said).step("decide").context_note == "The draft is this record's own file."
    assert "one short line" in problems(said.replace("own file.", "own\\nfile."))
    assert "one short line" in problems(said.replace('"The draft is this record\'s own file."', '"  "'))
    assert "reads none" in problems(said.replace('context = ["record"]\n', ""))


SIDE_BY_SIDE = '''
[start]
to = "look"
[[state]]
id = "look"
[[state.work]]
id = "survey"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[state.work]]
id = "quote"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
%s
[[edge]]
id = "on"
from = "look"
to = "next"
label = "Send it on"
[[state]]
id = "next"
[[state.work]]
id = "sign"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "fin"
from = "next"
to = "done"
label = "Sign it off"
[[state]]
id = "done"
terminal = true
'''


def test_no_one_task_of_a_state_with_several_pieces_of_work_moves_the_record():
    """A state's only task is its edge's move; where there is more work (two tasks, or a task once per person beside
    another) each task is plain "Done", and the edge's own move waits for all of it."""
    wf = parse(SIDE_BY_SIDE % "")
    for sid in ("survey", "quote"):
        w = wf.step(sid)
        assert not w.state and not w.on_edge and not w.edge_label
    assert wf.step("on--to").needs == ["survey", "quote"] and wf.step("on--to").state == "next"
    alone = wf.step("sign")  # a state's only task is still the move along its edge
    assert alone.state == "done" and alone.on_edge == "fin" and alone.edge_label == "Sign it off"
    each = parse(SIDE_BY_SIDE.replace('id = "quote"\nkind = "task"', 'id = "quote"\nkind = "task"\nfor_each = "{{input.who}}"')
                 % "").step("survey")
    assert not each.state and not each.edge_label
    one = parse(SIDE_BY_SIDE.replace('''[[state.work]]
id = "quote"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
''', "") % "")
    assert one.step("survey").state == "next" and one.step("survey").edge_label == "Send it on"


def _cycle(order):
    """a goes to b or c, both go to d, and d goes back to a: written with the states in the order given."""
    task = ('[[state.work]]\nid = "t-%s"\nkind = "task"\n[[state.work.fields]]\nname = "done"\n'
            'type = "boolean"\n')
    states = {s: f'[[state]]\nid = "{s}"\n' + task % s for s in "abcd"}
    edges = ('[[edge]]\nid = "a-b"\nfrom = "a"\nto = "b"\n[[edge]]\nid = "a-c"\nfrom = "a"\nto = "c"\n'
             '[[edge]]\nid = "b-d"\nfrom = "b"\nto = "d"\n[[edge]]\nid = "c-d"\nfrom = "c"\nto = "d"\n'
             '[[edge]]\nid = "d-a"\nfrom = "d"\nto = "a"\n')
    wf = parse('[start]\nto = "a"\n' + "".join(states[s] for s in order) + edges)
    return {e["id"]: e["ends_pass"] for e in wf.shape["edges"]}


def test_only_the_edge_that_closes_a_cycle_is_a_loop_not_one_entering_it_from_a_side_branch():
    """a to b or c, both to d, d back to a: d to a is the loop; c to d joins the branches and is a way forward
    (the work at d waits for it), whatever order the states are written in."""
    for order in ("abcd", "dcba", "cdab"):
        ends = _cycle(order)
        assert ends == {"a-b": [], "a-c": [], "b-d": [], "c-d": [], "d-a": ["a"]}, order


def test_a_task_beside_other_work_does_not_move_the_record_even_where_it_says_it_moves_it():
    """``moves`` makes a state's only task that move; where the state has other work, the edge's own move waits for
    all of it, and finishing one task leaves the record where it is."""
    both = SIDE_BY_SIDE.replace('id = "survey"\nkind = "task"', 'id = "survey"\nkind = "task"\nmoves = ["next"]') % ""
    assert not parse(both).step("survey").state
    one = both.replace('''[[state.work]]
id = "quote"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
''', "")
    assert parse(one).step("survey").state == "next"   # alone, it is that move


def test_a_problem_names_its_state_and_its_work_by_title_not_by_id():
    """The editor says "Open for review: work Decide ..." for a state labelled so, never state-1: work work-1."""
    text = (HEAD + PICK).replace('id = "open"\n[[state.work]]', 'id = "open"\nlabel = "Open for review"\n[[state.work]]', 1) \
        .replace('id = "decide"\n', 'id = "decide"\ntitle = "Decide"\non_edge = "yes"\n', 1) \
        .replace('id = "tell"\n', 'id = "tell"\ntitle = "Tell the physician"\nparms = 1\n', 1)
    with pytest.raises(wfmod.DefinitionError) as bad:
        wfmod.parse(text)
    said = bad.value.problems
    assert any(p.startswith("state Open for review: work Decide: on_edge is the workflow's to work out") for p in said), said
    assert any(p.startswith("edge yes: automation Tell the physician: unknown key") for p in said), said
    assert not any("state open" in p or "work decide" in p or "automation tell" in p for p in said), said


def _shape(start, states, edges):
    """A workflow's shape as the strip reads it: ``states`` (id, tone), ``edges`` (id, from, to, whether it has a when)."""
    return {"start": {"to": start}, "states": [{"id": i, "tone": t} for i, t in states],
            "edges": [{"id": i, "from": f, "to": t, "do": [], **({"when": "x"} if w else {})} for i, f, t, w in edges]}


def test_the_main_course_does_not_turn_aside_to_an_end_a_record_is_put_aside_at():
    """A state whose ways on are all offered always, but whose first leads only to a side end (``aside``: the states its type
    puts a record aside in, whatever their colour), goes on by the first way that leads to a proper end, though that one has a ``when``; a state that has only side ends
    keeps its first way, and a workflow with only side ends keeps every way (nova/states.py ``stage_path``)."""
    from nova.states import stage_path
    shape = _shape("received", [("received", "active"), ("sorting", "waiting"), ("repair", "attention"), ("scrapped", "ended"),
                                ("returned", "done"), ("closed", "done")],
                   [("sort", "received", "sorting", False), ("fix", "sorting", "repair", False), ("done", "sorting", "returned", True),
                    ("scrap", "repair", "scrapped", False), ("scrap-it", "sorting", "scrapped", True),
                    ("retry", "repair", "sorting", False), ("close", "returned", "closed", False)])
    aside = ["scrapped"]
    assert stage_path(shape, aside=aside) == ["received", "sorting", "returned", "closed"]         # not "repair", "scrapped"
    assert stage_path(shape, "repair", aside) == ["received", "sorting", "repair", "scrapped"]  # at repair, the only way on is where it goes
    assert stage_path(shape, "scrapped", aside) == ["received", "sorting", "scrapped"]
    assert stage_path(shape) == ["received", "sorting", "repair", "scrapped"]                      # its colour alone says nothing
    # the same, but no end that is not a side one: the first way on is the course, as the author wrote it
    only = _shape("received", [("received", "active"), ("sorting", "waiting"), ("scrapped", "ended"), ("lost", "ended")],
                  [("sort", "received", "sorting", False), ("scrap", "sorting", "scrapped", False), ("lose", "sorting", "lost", False)])
    assert stage_path(only, aside=["scrapped", "lost"]) == ["received", "sorting", "scrapped"]
    # a way with no tone anywhere is as before: the first one that is always offered
    plain = _shape("a", [("a", None), ("b", None), ("c", None)], [("ab", "a", "b", False), ("ac", "a", "c", True)])
    assert stage_path(plain) == ["a", "b"]


def _order_workflow() -> dict:
    """An invented order for a printed map: a sheet set is looked up (or one is picked when there is none), drawn chunk by
    chunk, finished, approved twice, released and sent away for the customer's answer; it can be withdrawn along the way."""
    auto = lambda i: {"id": i, "kind": "automation", "action": "workshop.clock-now"}   # noqa: E731
    task = lambda i: {"id": i, "kind": "task", "skill": "x"}                             # noqa: E731
    gate = lambda i: {"id": i, "kind": "gate", "meaning": "I approve this map"}          # noqa: E731
    states = [("looking", "waiting", auto("find")), ("no-sheets", "attention", task("pick")), ("drawing", "active", task("draw")),
              ("next", "waiting", auto("left")), ("finishing", "active", task("finish")), ("review", "attention", gate("check")),
              ("control", "attention", gate("control")), ("approved", "active", auto("release")),
              ("released", "attention", task("send")), ("away", "waiting", task("answer")), ("taken", "done", None),
              ("refused", "done", None), ("withdrawn-after", "done", None), ("withdrawn", "done", None)]
    edges = [("missing", "looking", "no-sheets", "find.found == false"), ("found", "looking", "drawing", None),
             ("check-again", "no-sheets", "drawing", None), ("use-this", "no-sheets", "drawing", None),
             ("new-sheets", "no-sheets", "no-sheets", None), ("withdraw-missing", "no-sheets", "withdrawn", None),
             ("drawn", "drawing", "next", None), ("more", "next", "drawing", "left.next"), ("done", "next", "finishing", None),
             ("to-review", "finishing", "review", None), ("withdraw", "finishing", "withdrawn", None),
             ("approve", "review", "control", None), ("send-back", "review", "finishing", None),
             ("withdraw-review", "review", "withdrawn", None), ("approve-release", "control", "approved", None),
             ("return", "control", "finishing", None), ("withdraw-control", "control", "withdrawn", None),
             ("release-ok", "approved", "released", None), ("sent", "released", "away", None),
             ("withdraw-sent", "released", "withdrawn-after", None), ("accept", "away", "taken", None),
             ("reject", "away", "refused", None), ("withdraw-away", "away", "withdrawn-after", None)]
    return {"id": "order-map", "title": "Printed map order", "record": "SheetOrder", "start": {"to": "looking", "label": "Order made"},
            "state": [{"id": i, "tone": tone, **({"work": [work]} if work else {})} for i, tone, work in states],
            "edge": [{"id": i, "from": f, "to": t, "label": i.replace("-", " ").capitalize(), **({"when": when} if when else {})}
                     for i, f, t, when in edges]}


MAP_COURSE = ["looking", "drawing", "next", "finishing", "review", "control", "approved", "released", "away", "taken"]


def test_a_strip_draws_the_way_on_from_a_state_only_the_start_sends_a_record_to():
    """An automation of the start may land the record in a state no other leads to (nothing was found, so it waits for a person): the strip draws it from
    there on by the main course, not as a last stage after the whole of it."""
    from nova.states import stage_path
    shape = _shape("writing", [("missing", "attention"), ("writing", "active"), ("reading", "waiting"), ("closed", "done")],
                   [("found", "missing", "writing", False), ("written", "writing", "reading", False), ("close", "reading", "closed", False)])
    assert stage_path(shape, "missing") == ["writing", "reading", "closed", "missing"]      # nothing says how it could come there
    shape["start"] = {**shape["start"], "lands": ["writing", "missing"]}
    assert stage_path(shape, "missing") == ["missing", "writing", "reading", "closed"]
    assert stage_path(shape) == stage_path(shape, "reading") == ["writing", "reading", "closed"]


def test_a_strip_goes_through_release_to_the_answer_and_not_down_a_branch():
    """The workflow strip, from where the work is done, passes Released and ends at the customer's answer, not at Withdrawn:
    its way back and its withdrawals are branches, not the course."""
    from nova.states import compile_states, stage_path
    shape = compile_states(_order_workflow(), [])[1]
    course = stage_path(shape, "finishing")
    assert course == MAP_COURSE
    assert stage_path(shape, "withdrawn")[-1] == "withdrawn" and "review" not in stage_path(shape, "withdrawn")
    assert stage_path(shape, "withdrawn-after")[-3:] == ["approved", "released", "withdrawn-after"]
    assert stage_path(shape, "refused")[-3:] == ["released", "away", "refused"]


def test_a_state_the_record_never_waits_in_is_one_whose_work_is_all_automations_and_no_person_moves_into():
    """The strip leaves out a state that only automations work, which sends the record on at once (nova/states.py
    ``passes_through``); not where the record starts, an end, or a state a person's own move leads into."""
    from nova.states import passes_through
    wf = parse('''
[start]
to = "first"
[[state]]
id = "first"
[[state.work]]
id = "a1"
kind = "automation"
action = "workshop.clock-now"
[[state]]
id = "wait"
[[state.work]]
id = "w"
kind = "wait"
for = "1h"
[[state]]
id = "sorting"
[[state.work]]
id = "a2"
kind = "automation"
action = "workshop.clock-now"
[[state]]
id = "ask"
[[state.work]]
id = "q"
kind = "task"
skill = "x"
[[state]]
id = "after"
[[state.work]]
id = "a3"
kind = "automation"
action = "workshop.clock-now"
[[state]]
id = "end"
terminal = true
[[state]]
id = "done"
tone = "done"
[[state.work]]
id = "a4"
kind = "automation"
action = "workshop.clock-now"
[[edge]]
id = "e1"
from = "first"
to = "wait"
[[edge]]
id = "e2"
from = "wait"
to = "sorting"
[[edge]]
id = "e3"
from = "sorting"
to = "ask"
[[edge]]
id = "e4"
from = "ask"
to = "after"
[[edge]]
id = "e5"
from = "after"
to = "done"
[[edge]]
id = "e6"
from = "done"
to = "end"
''')
    assert passes_through(wf, "sorting")                         # automations only, entered by waiting: it is never held
    assert not passes_through(wf, "first")                       # where the record starts
    assert not passes_through(wf, "wait") and not passes_through(wf, "ask")     # a wait holds it, a person's task holds it
    assert not passes_through(wf, "after")                       # a person's task leads into it: that move is shown beside it
    assert not passes_through(wf, "end")                         # no edge leaves it
    assert passes_through(wf, "done")                            # an edge leaves it: its colour makes no end of it (#602)


def test_a_type_with_no_workflow_has_no_state_it_passes_through():
    """A record whose type moves by its own moves only (no workflow) draws every state of its lifecycle: nothing to leave out,
    and nothing to fail on (the strip asked a workflow that is not there)."""
    from nova.states import passes_through
    assert passes_through(None, "draft") is False


def test_a_strip_runs_the_whole_course_while_a_loop_is_still_going():
    """The workflow leaves ``next`` by ``more`` (back to drawing) while a chunk is left and by ``done`` otherwise; ``done``
    has no condition (the first edge whose condition holds is the way out, and ``more`` is written first), so the strip,
    which follows only the edges always offered, draws the course from Drawing to the customer's answer."""
    from nova import expr
    from nova.states import compile_states, stage_path
    steps, shape = compile_states(_order_workflow(), [])
    assert stage_path(shape, "drawing") == MAP_COURSE            # an order still being drawn shows the whole course
    assert stage_path(shape, "next") == MAP_COURSE
    assert stage_path(shape) == MAP_COURSE
    edges = {e["id"]: e for e in shape["edges"]}
    assert (edges["more"]["from"], edges["more"]["to"]) == ("next", "drawing")   # the loop goes back to drawing
    assert not edges["done"].get("when") and edges["done"]["to"] == "finishing"
    route = next(s["route"] for s in steps if s.get("id") == "next--route")

    def chosen(left):
        """The edge the engine's route step picks: the first whose condition holds (nova/engine.py)."""
        return next(e for e, c in route if expr.holds(c, {"left": {"next": left}}))
    assert chosen(True) == "more"      # a chunk is left: another pass
    assert chosen(False) == "done"     # nothing left: on to finishing
