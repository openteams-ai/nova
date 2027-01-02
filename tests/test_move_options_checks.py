"""The ways a record may go on from where it is, with why a person may not make one (``Hub.move_options``): a move the
open step's own form makes is refused in the words of that step's dialog when the move's checks would refuse it as the
record is now; and a move its workflow makes along one edge to one of several states is one action, listed once."""

import pytest

from conftest import M, item_for
from test_advance import CHORE, CHORE_FLOW, _chore, _run

BLOCKED = ('requires = ["hours"]\n[[lifecycle.transition.check]]\nmust = "record.reason != \'blocked\'"\n'
           'message = "it is blocked: clear the trail first"\n')
DID = '[[edge]]\nid = "did"\nlabel = "Done"\nfrom = "working"\nto = "checking"\n'
SHORTCUT = ('[[edge.do]]\nid = "shortcut"\ntitle = "Go straight to finished"\naction = "record.update"\n'
            'to = "finished"\nwhen = "record.hours > 100"\n[edge.do.params]\nset = { trail = "shortcut" }\n')


def install(hub, chore, flow):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    walked = 'workflow = { id = "chore-flow", when = "record.status in [\'waiting\', \'working\', \'checking\']" }'
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, chore.replace("{top}", ""), "chores")["version"])
    hub.approve_workflow(amara, "chore-flow", hub.propose_workflow(rana, flow, "chores")["version"])
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, chore.replace("{top}", walked), "walked")["version"])
    return hub


def at_working(hub, **more):
    ref = _chore(hub, "Sweep", **more)
    amara = M(hub, "amara")
    take = item_for(hub, _run(hub, ref), "take")
    hub.engine.claim(amara, take)
    hub.engine.complete(amara, take, {"outcome": "took"})
    assert hub.records.read(*ref.split("/", 1))["status"] == "working"
    return ref


def options(hub, who, ref):
    raw = hub.records.read(*ref.split("/", 1))
    return hub.move_options(M(hub, who), hub.record_type("Chore"), ref, raw)


def test_a_move_the_open_steps_own_form_makes_is_refused_in_the_dialogs_words_when_its_checks_would_refuse_it(hub, checks_from_before):
    install(hub, CHORE.replace('requires = ["hours"]\n', BLOCKED), CHORE_FLOW)
    ref = at_working(hub, reason="blocked")
    (refused,) = [o for o in options(hub, "amara", ref) if o["t"]["to"] == "checking"]
    assert refused["why"] == "Can't do it: it is blocked: clear the trail first."   # as the step's own dialog says it
    gone = [m["why"] for m in hub.transition_screen(M(hub, "amara"), ref)["may_not"] if m["to"] == "checking"]
    assert gone == [refused["why"]]
    hub.update_record(M(hub, "amara"), ref, {"reason": ""})                           # put right: the form makes it
    assert [o for o in options(hub, "amara", ref) if o["t"]["to"] == "checking"] == []
    assert not [m for m in hub.transition_screen(M(hub, "amara"), ref)["may_not"] if m["to"] == "checking"]


def test_a_move_its_workflow_makes_along_one_edge_to_one_of_several_states_is_listed_once(hub):
    install(hub, CHORE, CHORE_FLOW.replace(DID, DID + SHORTCUT))
    ref = at_working(hub, hours=2)
    hub.engine.claim(M(hub, "amara"), item_for(hub, _run(hub, ref), "do"))
    rt = hub.record_type("Chore")
    edges = [t.get("edge") for t in rt.lifecycle["transition"] if t["from"] == ["working"]]
    assert edges.count("did") == 2                                    # two moves of the type, for the one edge
    got = options(hub, "liam", ref)                                   # amara has the work: he may not do it
    assert [o["t"]["to"] for o in got] == ["checking"]       # not "finished" as well: it is the same edge's
    assert got[0]["why"] == "'Do it' is assigned to Amara Okafor"
    assert [m["to"] for m in hub.transition_screen(M(hub, "liam"), ref)["may_not"]] == ["checking"]
