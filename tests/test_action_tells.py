"""What an action says and does about other records (#770, nova/action_says.py): comments on them, notices to a named group or person, moves of
them, and the references of what it made. The audits are those of tests/test_reach_core.py (Acme is limited to its people, Cove is open); the
moves are of the yard's jobs (tests/gates_yard.py), walked by their own workflow."""
import json
from datetime import timedelta

import pytest

from builders import agent_writes as agents
from builders.agent_writes import AGENT, drafted, drafting
from conftest import M, off_the_list, set_access
from gates_yard import a_yard, job_flow, job_type
from nova import action_says, actions, agent_writes, asks
from nova import workflows as wfmod
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_action_asks import CLOCK, act
from test_action_changes import CHORE
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _in_force, _world

OWNED = CHORE.replace('name = "sheet"\ntype = "attachment"', 'name = "owner"\ntype = "member"')
NOTHING_THERE = "or one that is not there"


def saying(answer: dict, **over):
    """An action on an audit that reads its title, asks for chores and answers ``answer``."""
    code = ("def run(input, nova):\n    found = nova.records.find('Chore', sort='title')\n"
            f"    return {answer!r}\n")
    doc = {"id": "say", "title": "Say it", "record": "Audit", "reads": ["title"], "asks": {"Chore": ["title", "owner"]},
           "writes": {"comments": ["Chore", "Audit"], "tells": {"groups": ["workshop-assistant"], "people": ["owner"]}}, "code": code}
    doc.update(over)
    return json.dumps(doc)


def flow(wid, writes=("Chore", "Audit"), record="Audit", aid="say", then=(), **step):
    first = {"id": "say", "title": "Say", "action": f"own.{aid}", "on_fail": "failed", "reads": ["Chore"], "writes": list(writes), **step}
    return json.dumps({"id": wid, "title": "Say", "record": record, "trigger": {}, "start": {"to": "done", "do": [first, *then]},
                       "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]})


@pytest.fixture
def world(hub):
    refs = _world(hub)
    _in_force(hub, OWNED)
    amara = M(hub, "amara")
    for k, who in (("sweep", "noor"), ("paint", "liam")):
        refs[k] = f"Chore/{hub.create_record(amara, 'Chore', {'title': k.capitalize(), 'owner': who})['id']}"
    return hub, refs


def ran(hub, refs, answer, who="amara", on="audit_cove", source=None, **step):
    """The step of a run that ``who`` (None: the clock) set going with this answer."""
    approved(hub, source or saying(answer))
    wid = f"say-{len(hub.db.workflow_versions.distinct('workflow_id'))}"
    in_force(hub, flow(wid, **step))
    set_access(hub, wid, start=M(hub, "liam")["roles"])
    run = hub.engine.start(M(hub, who) if who else CLOCK, wid, record=refs[on], via_automation=not who)
    run = hub.engine.run(run["id"])
    return run, run["steps"]["say"]


def comments(hub, ref):
    return hub.db.live_comments.find({"ref": ref})


def told(hub, run):
    return sorted(i["assignee"] for i in hub.db.items.find({"run_id": run["id"], "kind": "notice"}) if (i.get("output") or {}).get("about"))


def rec(hub, ref):
    return hub.records.read(*ref.split("/", 1))


# ------------------------------------------------------------------------------------------------------ what the approver reads
def test_the_approver_reads_each_in_words_and_signs_it():
    a = actions.parse(saying({}, writes={"comments": ["Chore"], "tells": {"groups": ["boss"], "people": ["owner"]}, "move": {"Job": ["checking"]}}))
    words = a.writes_in_words()
    for said in ("comments on any Chore its step lets it", "tells the people in boss", "tells the people named in owner", "moves any Job its step lets it to checking"):
        assert said in words
    assert a.declared_writes() == {"set": [], "create": [], "comment": False, "comments": ["Chore"], "tells": {"groups": ["boss"], "people": ["owner"]},
                                   "move": {"Job": ["checking"]}}


def test_what_the_definition_may_not_name_is_refused(world):
    hub, refs = world
    for writes, word in (({"comments": ["Nothing"]}, "no record type 'Nothing'"), ({"tells": {"groups": ["nobody-here"]}}, "no group 'nobody-here'"),
                         ({"tells": {"people": ["title"]}}, "'title' is no person field"), ({"move": {"Chore": ["gone"]}}, "no state 'gone'"),
                         ({"move": {"Chore": []}}, "name the states"), ({"tells": {"everyone": True}}, "writes.tells")):
        a_problem(problems(hub, saying({}, writes=writes)), word)
    a_problem(problems(hub, saying({"moves": [{"ref": "Chore/x", "to": "closed"}]}, writes={"comments": ["Chore"]})), "writes.move does not allow")


def test_the_record_itself_is_held_to_what_the_step_names(world):
    hub, refs = world
    block = actions.OwnBlock(actions.parse(saying({})), 1)
    step = wfmod.Step(id="say", title="Say", kind="automation", action="own.say", writes=["Audit"])   # (no chores)
    block.asks = asks.Asks(hub, block, step, refs["audit_cove"], CLOCK, act(hub, "amara"))
    says = action_says.Says(hub.engine, {"record": refs["audit_cove"]}, step, block, note=None, mark=None, outside=False, cause=None)
    with pytest.raises(ValueError, match="does not name"):
        says._record(refs["sweep"], "comment on", "comment on", "comment")
    assert says._record(refs["audit_cove"], "comment on", "comment on", "comment") == refs["audit_cove"]


def test_whoever_set_it_going_and_may_not_comment_does_not_by_an_action(world, monkeypatch):
    hub, refs = world
    asked = hub.require_listed

    def listed(member, action, what, words, **over):
        if action == "comment":
            raise Denied("not listed")
        return asked(member, action, what, words, **over)
    monkeypatch.setattr(hub, "require_listed", listed)
    run, st = ran(hub, refs, {"comments": [{"ref": refs["sweep"], "body": "Hi"}]})
    assert st["state"] == "failed" and NOTHING_THERE in st["error"] and not comments(hub, refs["sweep"]), st


def test_whoever_set_it_going_and_may_not_move_does_not_by_an_action(yard, monkeypatch):
    job = a_job(yard)
    asked = yard.may
    monkeypatch.setattr(yard, "may", lambda member, action, what, **over: False if action == "move" else asked(member, action, what, **over))
    st = moved(yard, job)
    assert st["state"] == "failed" and NOTHING_THERE in st["error"] and rec(yard, job)["stage"] == "asked", st


def test_the_step_names_the_types_it_comments_on(world):
    hub, refs = world
    approved(hub, saying({}))
    with pytest.raises(Invalid) as e:
        in_force(hub, flow("say-none", writes=("Audit",)))
    a_problem(e.value.problems, "comments on")


# ------------------------------------------------------------------------------------------------------ comments
@pytest.mark.parametrize("who", ["amara", None])
def test_it_comments_on_other_records_in_nobodys_name_and_mentions_nobody(world, who):
    hub, refs = world
    run, st = ran(hub, refs, {"comments": [{"ref": refs["sweep"], "body": "@liam look"}, {"ref": refs["paint"], "body": "Done"}]}, who)
    assert st["state"] == "done", st
    (one,) = comments(hub, refs["sweep"])
    assert (one["body"], one["mentions"], one["run"]) == ("@liam look", [], run["id"])
    assert one["by"] == hub.engine.automation_actor(run)["id"] and len(comments(hub, refs["paint"])) == 1


def test_a_record_whoever_set_it_going_may_not_open_reads_as_one_that_is_not_there(world):
    hub, refs = world
    said = []
    for ref in (refs["audit_acme"], "Audit/nobody-1"):
        run, st = ran(hub, refs, {"comments": [{"ref": ref, "body": "Hello"}]}, "liam")
        assert st["state"] == "failed" and NOTHING_THERE in st["error"], st
        said.append(st["error"])
    assert said[0] == said[1] and not comments(hub, refs["audit_acme"])


def test_what_was_read_under_a_limit_is_not_commented_outside_it_and_one_refused_keeps_nothing(world):
    hub, refs = world
    run, st = ran(hub, refs, {"comments": [{"ref": refs["audit_acme"], "body": "Fine"}, {"ref": refs["sweep"], "body": "From Acme"}]}, on="audit_acme")
    assert st["state"] == "failed" and "limited to some people" in st["error"], st
    assert not comments(hub, refs["sweep"]) and not comments(hub, refs["audit_acme"])


def test_a_type_the_definition_does_not_name_is_refused(world):
    hub, refs = world
    run, st = ran(hub, refs, {"comments": [{"ref": refs["plain"], "body": "Hi"}]})
    assert st["state"] == "failed" and "did not declare" in st["error"], st


def test_an_unread_record_is_marked_and_a_closed_one_takes_no_agents_words(world):
    hub, refs = world
    agent_writes.mark(hub, refs["audit_cove"], by="Scribe", step="Write", run="r-0", fields=["title"], words=False)
    run, st = ran(hub, refs, {"comments": [{"ref": refs["sweep"], "body": "Seen"}]})
    assert st["state"] == "done" and agent_writes.mark_of(rec(hub, refs["sweep"]))["by"] == "Scribe", st
    hub.update_record(M(hub, "amara"), refs["paint"], {"status": "closed", "verdict": "Fine"}, _moved=True)
    run, st = ran(hub, refs, {"comments": [{"ref": refs["paint"], "body": "Seen"}]})
    assert st["state"] == "failed" and "only into a draft" in st["error"], st


# ------------------------------------------------------------------------------------------------------ notices
def test_a_group_and_a_person_named_in_a_field_are_told_of_a_record(world):
    hub, refs = world
    run, st = ran(hub, refs, {"notices": [{"to": {"person": "noor"}, "text": ["Yours: ", {"key": refs["sweep"]}], "ref": refs["sweep"]}]})
    assert st["state"] == "done" and told(hub, run) == ["noor"], st
    run, st = ran(hub, refs, {"notices": [{"to": {"group": "workshop-assistant"}, "text": "Look", "ref": refs["audit_cove"]}]})
    assert st["state"] == "done" and told(hub, run) == sorted(m["id"] for m in hub.active_holders("workshop-assistant", persons_only=True)), st


def test_a_person_who_may_not_open_it_is_left_out_and_only_how_many_is_said(world):
    hub, refs = world
    run, st = ran(hub, refs, {"notices": [{"to": {"person": "liam"}, "text": "Look", "ref": refs["audit_acme"]},
                                          {"to": {"person": "noor"}, "text": "Look", "ref": refs["audit_acme"]}]},
                  on="audit_acme", source=saying({"notices": [{"to": {"person": "liam"}, "text": "Look", "ref": refs["audit_acme"]},
                                                              {"to": {"person": "noor"}, "text": "Look", "ref": refs["audit_acme"]}]},
                                                 asks={"Chore": ["title", "owner"]}))
    assert st["state"] == "done" and told(hub, run) == ["noor"], st   # noor is let in by their group; liam is not in Acme
    assert run["ctx"]["say"]["summary"] == "1 person was not told"


@pytest.mark.parametrize("notice, word", [
    ({"to": {"person": "amara"}}, "in no person field it read"),
    ({"to": {"group": "somebody"}}, "did not declare"),
    ({"ref": "plain"}, "not given"),
    ({"text": ["See ", {"key": "plain"}]}, "not given"),
])
def test_a_notice_names_only_what_was_read_and_given(world, notice, word):
    hub, refs = world
    said = {"to": {"person": "noor"}, "text": "Look", "ref": refs["sweep"], **notice}
    if said["ref"] == "plain":
        said["ref"] = refs["plain"]
    if isinstance(said["text"], list):
        said["text"] = ["See ", {"key": refs["plain"]}]
    run, st = ran(hub, refs, {"notices": [said]})
    assert st["state"] == "failed" and word in st["error"] and not told(hub, run), st


def test_at_most_twenty(world):
    hub, refs = world
    run, st = ran(hub, refs, {"comments": [{"ref": refs["sweep"], "body": "x"}] * 21})
    assert st["state"] == "failed" and "at most 20" in st["error"] and not comments(hub, refs["sweep"]), st


# ------------------------------------------------------------------------------------------------------ what it made
def test_a_later_step_is_given_the_references_of_what_it_made_in_their_order(world):
    hub, refs = world
    made = [{"type": "Chore", "data": {"title": t}} for t in ("One", "Two")]
    run, st = ran(hub, refs, {"create": made}, writes=("Chore",),
                  source=saying({"create": made}, writes={"create": ["Chore"]}),
                  then=[{"id": "note", "title": "Note", "action": "record.update", "params": {"set": {"title": "Made {{say.made}}"}}}])
    assert st["state"] == "done", st
    assert [rec(hub, r)["title"] for r in run["ctx"]["say"]["made"]] == ["One", "Two"]
    assert all(r in str(rec(hub, refs["audit_cove"])["title"]) for r in run["ctx"]["say"]["made"])


# ------------------------------------------------------------------------------------------------------ moves
def the_yard(doc):
    doc["access"]["workflows"]["move-it"] = {"start": ["yard-lead"]}


def moving(to="checking", states=("checking", "working", "done")):
    code = f"def run(input):\n    return {{'moves': [{{'ref': input['params']['ref'], 'to': {to!r}}}]}}\n"
    return json.dumps({"id": "move", "title": "Move it", "record": "Job", "params": [{"name": "ref", "type": "string"}],
                       "writes": {"move": {"Job": list(states)}}, "code": code})


def move_flow(**step):
    first = {"id": "go", "title": "Go", "action": "own.move", "on_fail": "failed", "writes": ["Job"], "params": {"ref": "{{input.ref}}"}, **step}
    return {"id": "move-it", "title": "Move it", "record": "Job", "input": [{"name": "ref", "type": "string"}], "trigger": {}, "start": {"to": "done", "do": [first]},
            "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    lifecycle = {**job_type()["lifecycle"], "transition": [{"from": ["asked"], "to": "checking"}, {"from": ["checking"], "to": "working"},
                                                          {"from": ["working"], "to": "done", "sign": "Passed"},
                                                          {"from": ["checking"], "to": "done"}, {"from": ["asked"], "to": "working"}]}
    job = job_type(lifecycle=lifecycle, workflow={"id": "yard-job", "when": "record.stage == 'asked' and record.paint != 'blue'"},
                   signature=[{"meaning": "Passed", "states": ["working"], "roles": ["yard-lead"]}])
    return a_yard(tmp_path_factory.getbasetemp() / "tells", monkeypatch, key="action-tells", job=job, edit=the_yard)


def yard_use(hub, flow_doc):
    out = hub.propose_workflow(M(hub, "una"), json.dumps(flow_doc))
    hub.approve_workflow(M(hub, "finn"), flow_doc["id"], out["version"])


def beside(hub, job):
    """Another job of the same berth holder: a run moving a job is about whom the job is about."""
    return a_job(hub, rec(hub, job)["holder"]["reference"])


def moved(hub, job, to="checking", **source):
    """A run that moves ``job`` (a reference), set going by the yard lead."""
    aid = hub.propose_action(M(hub, "una"), moving(to, **source))["version"]
    hub.approve_action(M(hub, "finn"), "move", aid)
    yard_use(hub, move_flow())
    run = hub.engine.start(M(hub, "una"), "move-it", record=beside(hub, job), inputs={"ref": job})
    return hub.engine.run(run["id"])["steps"]["go"]


def a_job(hub, holder=None, **data):
    mel = M(hub, "mel")
    if holder is None:
        holder = f"Holder/{hub.create_record(mel, 'Holder', {'name': 'Ida Rafuse', 'berth': 'C14', 'phone': '902 555 0142'})['id']}"
    made = hub.create_record(mel, "Job", {"holder": {"reference": holder}, "what": "Antifoul the hull", "stage": "asked", "paint": "blue", **data})
    return f"Job/{made['id']}"


def test_it_moves_another_record_by_a_way_out_of_its_own_workflow(yard):
    job = a_job(yard)
    st = moved(yard, job)
    assert st["state"] == "done" and rec(yard, job)["stage"] == "checking", st


@pytest.mark.parametrize("start, to", [
    ("asked", "working"),     # the type has this move, the workflow no way out for it
    ("checking", "working"),  # a decision is taken in this state
    ("working", "done"),      # a person signs for it
])
def test_a_move_the_workflow_does_not_let_it_take_is_refused_without_naming_the_record(yard, start, to):
    job = a_job(yard)
    if start != "asked":
        yard.records.update("Job", job.split("/")[1], {**rec(yard, job), "stage": start})
    st = moved(yard, job, to)
    assert st["state"] == "failed" and rec(yard, job)["stage"] == start, st
    assert "way its workflow does not let it" in st["error"], st
    assert job.split("/")[1] not in st["error"]


def test_a_decision_open_on_the_record_is_not_passed_by(yard, monkeypatch):
    job = a_job(yard)
    monkeypatch.setattr(yard, "open_step", lambda rt, ref: (None, None, type("S", (), {"kind": "gate"}), None))
    st = moved(yard, job)
    assert st["state"] == "failed" and "decides" in st["error"] and rec(yard, job)["stage"] == "asked", st


def test_a_way_a_signature_makes_is_left_to_the_signature(tmp_path_factory, monkeypatch):
    job = job_type(lifecycle={**job_type()["lifecycle"], "transition": [{"from": ["asked"], "to": "checking"}, {"from": ["checking"], "to": "working"},
                                                                       {"from": ["working"], "to": "done"}]},
                   workflow={"id": "yard-job", "when": "record.stage == 'asked' and record.paint != 'blue'"},
                   signature=[{"meaning": "Taken in", "states": ["asked"], "moves_to": "checking", "roles": ["yard-lead"]}])
    yard = a_yard(tmp_path_factory.getbasetemp() / "signed", monkeypatch, key="action-tells-signed", job=job, edit=the_yard)
    mine = a_job(yard)
    st = moved(yard, mine)
    assert st["state"] == "failed" and "signs for" in st["error"] and rec(yard, mine)["stage"] == "asked", st


def test_the_gates_of_the_way_are_asked(yard):
    yard_use(yard, job_flow([{"gate": "field-value", "field": "due", "is": "filled"}], on="ask"))
    job = a_job(yard)
    st = moved(yard, job)
    assert st["state"] == "failed" and st["error"].endswith("that move was refused") and rec(yard, job)["stage"] == "asked", st
    st = moved(yard, a_job(yard, due="2027-01-04"))
    assert st["state"] == "done", st


def test_a_step_that_writes_unread_words_moves_nothing(yard):
    out = yard.propose_action(M(yard, "una"), moving())["version"]
    yard.approve_action(M(yard, "finn"), "move", out)
    with pytest.raises(Invalid) as e:
        yard_use(yard, move_flow(unread=True))
    a_problem(e.value.problems, "no record is moved by an agent's words")


def test_what_nobody_has_read_moves_nothing(yard):
    job = a_job(yard)
    mine = beside(yard, job)
    agent_writes.mark(yard, mine, by="Scribe", step="Write", run="r-0", fields=["what"], words=False)
    doc = json.loads(moving())
    out = yard.propose_action(M(yard, "una"), json.dumps({**doc, "reads": ["what"]}))["version"]
    yard.approve_action(M(yard, "finn"), "move", out)
    yard_use(yard, move_flow())
    run = yard.engine.start(M(yard, "una"), "move-it", record=mine, inputs={"ref": job})
    st = yard.engine.run(run["id"])["steps"]["go"]
    assert st["state"] == "failed" and "nobody has read" in st["error"] and rec(yard, job)["stage"] == "asked", st


def test_after_an_agents_step_what_it_comments_is_a_flow_the_step_names_and_a_record_the_agent_named_is_not_taken(hub, monkeypatch):
    refs = agents.build(hub)
    off_the_list(hub, monkeypatch, {"Batch"}, AGENT)
    code = ("def run(input, nova):\n    found = nova.records.find('Batch', {})\n"
            "    return {'comments': [{'ref': input['params']['body'], 'body': ' '.join(str(b['fields']['note']) for b in found)}]}\n")
    approved(hub, json.dumps({"id": "gather", "title": "Gather", "record": "Sheet", "params": [{"name": "body", "type": "string"}],
                              "asks": {"Batch": ["note"]}, "writes": {"comments": ["Sheet"]}, "code": code}))
    step = {"action": "own.gather", "reads": ["Batch"], "writes": ["Sheet"], "as": "workflow", "params": {"body": refs["sheet"]}}
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), drafting(step), "x")
    a_problem(e.value.problems, 'Batch -> Sheet.comment')
    agents.in_force(hub, drafting({**step, "params": {"body": "{{write.body}}"}, "tells_agent": ["Batch -> Sheet.comment"]}))
    _, st = drafted(hub, "drafting", refs["sheet"], "Sheet/nobody-1")
    assert st["state"] == "failed" and "may have named" in st["error"], st


def test_as_the_workflow_it_does_not_comment_on_a_record_an_agents_answer_named(hub):
    refs = agents.build(hub)
    other = agents.sheet(hub, refs)
    code = "def run(input):\n    return {'comments': [{'ref': input['params']['body'], 'body': 'x'}]}\n"
    approved(hub, json.dumps({"id": "gather", "title": "Gather", "record": "Sheet", "params": [{"name": "body", "type": "string"}],
                              "writes": {"comments": ["Sheet"]}, "code": code}))
    agents.in_force(hub, drafting({"action": "own.gather", "writes": ["Sheet"], "as": "workflow", "params": {"body": "{{write.body}}"}}))
    _, st = drafted(hub, "drafting", refs["sheet"], other)
    assert st["state"] == "failed" and not comments(hub, other), st


def test_the_flows_after_an_agents_step_count_the_new_writes(world):
    hub, refs = world
    a = actions.parse(saying({}, writes={"comments": ["Chore"], "tells": {"groups": ["workshop-assistant"]}, "move": {"Chore": ["closed"]}}))
    step = type("S", (), {"reads": ["Chore"]})
    assert set(agent_writes._targets(hub, a, step, "Audit")) == {("Chore", "comment"), ("Chore", "status"), ("Audit", "notice")}


# ------------------------------------------------------------------------------------------------ over several goes, and in the editor
def test_what_was_made_and_who_was_left_out_are_counted_over_every_go(world, monkeypatch):
    hub, refs = world
    monkeypatch.setattr(action_says.Says, "_may_hear", lambda self, mid, ref: False)
    code = ("def run(input, nova):\n    n = (nova.kept() or 0) + 1\n    nova.keep(n)\n"
            f"    out = {{'create': [{{'type': 'Chore', 'data': {{'title': 'Go ' + str(n)}}}}], 'notices': [{{'to': {{'person': 'liam'}}, 'text': 'Look', 'ref': '{refs['audit_cove']}'}}]}}\n"
            "    if n == 1:\n        nova.later(5, 'one of two')\n    return out\n")
    code = code.replace("    nova.keep(n)\n", "    nova.keep(n)\n    nova.records.find('Chore')\n")
    source = saying({}, goes_on=True, code=code, writes={"create": ["Chore"], "tells": {"people": ["owner"]}})
    hub.update_record(M(hub, "amara"), refs["sweep"], {"owner": "liam"})
    run, st = ran(hub, refs, {}, source=source, writes=("Chore",))
    assert st["state"] == "waiting", st
    hub.engine.tick(hub.engine.instant() + timedelta(minutes=6))
    run = hub.engine.run(run["id"])
    assert [rec(hub, r)["title"] for r in run["ctx"]["say"]["made"]] == ["Go 1", "Go 2"], run["steps"]["say"]
    assert run["ctx"]["say"]["summary"] == "2 people were not told"


def test_the_editor_keeps_the_new_writes(world):
    hub, _ = world
    writes = {"set": [], "create": [], "comment": False, "comments": ["Chore"], "tells": {"groups": ["workshop-assistant"], "people": ["owner"]},
              "move": {"Chore": ["closed"]}}
    source = saying({}, writes=writes)
    approved(hub, source)
    (row,) = hub.action_versions("say")
    app = App(hub, dev=True)
    again = actions.parse(app._source_of({**app._values_of(row), "base": str(row["version"])}))
    assert again.declared_writes() == actions.parse(source).declared_writes()
