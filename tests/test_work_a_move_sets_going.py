"""Whom a decision asks to choose for (``Engine.assignments_needed``, ``Engine.assignable``): the people's work an
outcome sets going, in the run and in the runs its automations start, where there is someone to choose between. Work
that nobody holds the role for waits for its role, and work an agent may take is not asked about; a workflow an
edge starts that has no work waiting where it begins asks nothing."""

import pytest

from conftest import M, set_access
from nova.hub import Invalid, member_ref

HAND_ON = '''id = "hand-on"
title = "Hand on"
record = "Customer"
[start]
to = "review"
[[state]]
id = "review"
[[state.work]]
id = "decide"
kind = "gate"
title = "Decide it"
meaning = "I decided it"
[[edge]]
id = "to-person"
from = "review"
to = "with-person"
[[edge]]
id = "to-agent"
from = "review"
to = "with-agent"
[[edge]]
id = "to-nobody"
from = "review"
to = "with-nobody"
[[edge]]
id = "to-plain"
from = "review"
to = "started-plain"
[[edge.do]]
id = "begin-plain"
title = "Start the plain one"
action = "workflow.start"
params = { workflow = "child-plain", record = "{{run.record}}" }
[[edge]]
id = "to-staffed"
from = "review"
to = "started-staffed"
[[edge.do]]
id = "begin-staffed"
title = "Start the staffed one"
action = "workflow.start"
params = { workflow = "child-staffed", record = "{{run.record}}" }
[[state]]
id = "with-person"
[[state.work]]
id = "by-person"
kind = "task"
title = "Do it by hand"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "person-done"
from = "with-person"
to = "finished"
[[state]]
id = "with-agent"
[[state.work]]
id = "by-agent"
kind = "task"
title = "Write it up"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "agent-done"
from = "with-agent"
to = "finished"
[[state]]
id = "with-nobody"
[[state.work]]
id = "by-nobody"
kind = "task"
title = "Bill it"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "nobody-done"
from = "with-nobody"
to = "finished"
[[state]]
id = "started-plain"
terminal = true
[[state]]
id = "started-staffed"
terminal = true
[[state]]
id = "finished"
terminal = true
'''
CHILD_PLAIN = '''id = "child-plain"
title = "Plain child"
record = "Customer"
[start]
label = "Go"
[[start.do]]
id = "ping"
title = "Tell the technicians"
action = "workshop.notice-send"
params = { role = "workshop-technician", text = "hello" }
'''
CHILD_STAFFED = '''id = "child-staffed"
title = "Staffed child"
record = "Customer"
[start]
to = "open"
[[state]]
id = "open"
[[state.work]]
id = "tidy"
kind = "task"
title = "Tidy up"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "tidied"
from = "open"
to = "closed"
[[state]]
id = "closed"
terminal = true
'''


# Who starts each workflow and who takes each exit: the groups that held the work's role are on the exits out of its state.
ACCESS = {"hand-on": {"start": ["workshop-front-desk"],
                      "exits": {"to-person": ["workshop-technician"], "to-agent": ["workshop-technician"],
                                "to-nobody": ["workshop-technician"], "to-plain": ["workshop-technician"],
                                "to-staffed": ["workshop-technician"], "person-done": ["workshop-assistant"],
                                "agent-done": ["workshop-billing"], "nobody-done": ["workshop-director"]}},
          "child-plain": {"start": ["workshop-front-desk"]},
          "child-staffed": {"start": ["workshop-front-desk"], "exits": {"tidied": ["workshop-assistant"]}}}


@pytest.fixture
def decision(hub):
    jo, rana = M(hub, "jo"), M(hub, "rana")
    for src in (CHILD_PLAIN, CHILD_STAFFED, HAND_ON):
        wid = src.split('"')[1]
        try:
            hub.approve_workflow(rana, wid, hub.propose_workflow(jo, src, "hand on")["version"])
        except Invalid as bad:
            raise AssertionError((wid, bad.problems)) from None
        set_access(hub, wid, **ACCESS[wid])
    pat = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    run = hub.engine.run(hub.engine.start(jo, "hand-on", record=pat)["id"])
    return hub, run, hub.workflow("hand-on")[0].step("decide")


def test_a_decision_asks_who_does_the_people_s_work_it_sets_going_where_there_is_someone_to_choose_between(decision):
    hub, run, step = decision
    amara = M(hub, "amara")
    keys = lambda outcome: [n["key"] for n in hub.engine.assignments_needed(run, step, outcome, amara)]  # noqa: E731
    assert keys("to-person") == ["hand-on/by-person"]
    (need,) = hub.engine.assignments_needed(run, step, "to-person", amara)
    assert (need["title"], need["workflow"], need["role"]) == ("Do it by hand", "Hand on", "workshop-assistant")
    assert [p["id"] for p in need["people"]] == ["noor"]
    assert keys("to-agent") == []        # an agent holds the role beside a person: it may take it, so it is not asked about
    assert keys("to-plain") == []        # the workflow it starts has no work waiting where it begins
    assert keys("to-staffed") == ["child-staffed/tidy"]   # the one it starts has: asked, in that workflow's own name


def test_work_nobody_holds_the_role_for_is_not_asked_about_and_waits_for_its_role(decision):
    hub, run, step = decision
    amara = M(hub, "amara")
    assert [n["key"] for n in hub.engine.assignments_needed(run, step, "to-nobody", amara)] == ["hand-on/by-nobody"]
    hub.authz.delete([("group:workshop-director", "member", member_ref("amara"))])    # the one who held it
    assert hub.active_holders("workshop-director") == []
    assert hub.engine.assignments_needed(run, step, "to-nobody", amara) == []
    assert hub.engine.assignable("hand-on", "Hand on", hub.workflow("hand-on")[0].step("by-nobody")) is None
