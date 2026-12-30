"""Gates that ask one of the organization's own actions, the start's gates, the approver's note and a type's checks as gates
(#768): the action answers yes or no once a move, never to draw a page; whatever goes wrong refuses; it is given nothing the
mover may not read; a record being made is asked the gates on the start of its workflow."""
import json

import pytest
from conftest import M
from gates_yard import a_yard, job_flow, job_type
from test_gates_asked import BY_ITSELF, DUE, FILES, KEEPER, LEAD, a_job, a_job_nova_moves, api, do, facts, stored, the_item, the_job, the_yard, to_checking, use
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture

from nova import actions, gates, importer, schema
from nova.hub import Denied, Invalid

CODE = '''def run(input):
    r = input["record"]["fields"]
    what = r.get("what", "")
    if what == "boom":
        raise ValueError(r["what"])
    if what == "slow":
        while True:
            pass
    if what == "odd":
        return {"ok": 1}
    if what == "more":
        return {"ok": True, "also": 1}
    if r.get("hours") is None:
        return {"ok": False, "message": "Say how long it takes. Left out: %s; rate: %s; asked by: %s; was: %s" % (
            ",".join(input["left_out"]), r.get("rate"), input.get("me", {}).get("id"),
            input["before"] and input["before"]["state"])}
    return {"ok": True}
'''
ESTIMATED = {"gate": "estimated"}
NOT_MADE = "This check could not be made: "


def action(**over):
    return json.dumps({"id": "estimate", "title": "Has an estimate", "record": "Job", "reads": ["what", "hours", "rate"], "code": CODE, **over})


def own_action(hub, **over):
    v = hub.propose_action(M(hub, "una"), action(**over))["version"]
    hub.approve_action(M(hub, "finn"), over.get("id", "estimate"), v)


def gate_doc(gid="estimated", about="record", **over):
    return json.dumps({"id": gid, "title": "The job is estimated", "about": about, "types": ["Job"], "action": "estimate",
                       "message": "Estimate it first.", **over})


def own_gate(hub, gid="estimated", **over):
    out = hub.propose("gate", M(hub, "una"), gate_doc(gid, **over))
    hub.approve(M(hub, "finn"), "gate", gid, out["version"])


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    h = a_yard(tmp_path_factory.getbasetemp() / "asked", monkeypatch, key="gates-asked", job=the_job(), files=FILES, edit=the_yard)
    own_action(h)
    own_gate(h)
    return h


@pytest.fixture
def runs(monkeypatch):
    """What each run of an action was given."""
    given, real = [], actions.run_sandboxed

    def counted(code, inputs, **kw):
        given.append(inputs)
        return real(code, inputs, **kw)
    monkeypatch.setattr(actions, "run_sandboxed", counted)
    return given


def refused(hub, who, ref, kind=Invalid):
    return str(pytest.raises(kind, do, hub, who, ref, "pass").value)


def test_yes_and_no_asked_once_a_move(hub, runs):
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub)
    before = facts(hub, ref)
    assert "Say how long it takes. Left out: ; rate: None; asked by: None; was: checking" in refused(hub, "una", ref)
    assert facts(hub, ref) == before and len(runs) == 1
    given = runs[0]
    assert given["record"]["state"] == "working" and given["gate"] == {} and "me" not in given
    hub.update_record(M(hub, "una"), ref, {"hours": 2})
    assert len(runs) == 1   # a save is not a move
    do(hub, "una", ref, "pass")
    assert stored(hub, ref)["stage"] == "working" and len(runs) == 2


def test_a_gate_about_the_person_is_given_who_moves(hub, runs):
    own_gate(hub, "estimated-by", about="person")
    use(hub, job_flow([{"gate": "estimated-by"}]))
    ref = to_checking(hub)
    assert "asked by: una" in refused(hub, "una", ref, Denied)
    assert runs[0]["me"]["id"] == "una" and "yard-lead" in runs[0]["me"]["groups"]


@pytest.mark.parametrize("what, why", [("boom", "its action failed"), ("slow", "its action ran out of time"),
                                       ("odd", "its action did not answer yes or no"), ("more", "its action did not answer yes or no")])
def test_an_action_that_goes_wrong_refuses_and_says_nothing_of_why(hub, what, why):
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub, what=what, hours=1)
    before = facts(hub, ref)
    assert refused(hub, "una", ref) == f"Can't take 'Pass': {NOT_MADE}the job is estimated: {why}."
    assert facts(hub, ref) == before


def test_an_action_that_is_not_running_refuses(hub):
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub, hours=1)
    hub.db.action_versions.update({"action_id": "estimate", "status": "active"}, {"$set": {"status": "retired"}}, many=True)
    hub._defs_reset()
    assert refused(hub, "una", ref) == f"Can't take 'Pass': {NOT_MADE}the job is estimated: its action isn't running."
    assert stored(hub, ref)["stage"] == "checking"


def test_a_field_the_mover_may_not_read_is_left_out(hub, runs):
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 397})
    told = refused(hub, "bo", ref)
    assert "Left out: rate; rate: None" in told and "397" not in told
    assert "397" not in json.dumps(runs[0])
    assert "Left out: ; rate: 397" in refused(hub, "una", ref)


def test_an_agent_and_an_automation_are_told_the_gates_own_message(hub, runs):
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 397})
    agent = M(hub, "yard-agent")
    wf = hub.workflow("yard-job")[0]
    edge = next(e for e in wf.shape["edges"] if e["id"] == "pass")
    after = {**stored(hub, ref), "stage": "working"}
    no = hub.edge_refusal(agent, wf, edge, ref, stored(hub, ref), after)
    assert no.words == "Estimate it first"
    ref2 = a_job_nova_moves(hub, "another workflow finishes its work", [ESTIMATED])
    hub.update_record(M(hub, "una"), ref2, {"rate": 397})
    before = facts(hub, ref2)
    with pytest.raises(Invalid) as e:
        BY_ITSELF["another workflow finishes its work"](hub, ref2)
    assert "Estimate it first" in str(e.value) and "Left out" not in str(e.value)
    assert facts(hub, ref2) == before and runs[-1]["left_out"] == ["rate"] and "397" not in json.dumps(runs[-1])


def test_inside_any_and_all(hub):
    use(hub, job_flow([{"any": [LEAD, {"all": [KEEPER, ESTIMATED]}]}]))
    ref = to_checking(hub, keeper="bo")
    assert "Say how long" in refused(hub, "bo", ref, Invalid)
    hub.update_record(M(hub, "una"), ref, {"hours": 2})
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"
    other = to_checking(hub, what="boom")
    do(hub, "una", other, "pass")   # another of the any holds
    assert stored(hub, other)["stage"] == "working"


def test_a_page_or_a_list_runs_no_action(hub, server, runs):  # noqa: F811
    use(hub, job_flow([ESTIMATED]))
    ref = to_checking(hub)
    tok = token(hub, "una")
    for path in (f"/records/{ref}", "/records/Job", f"/items/{the_item(hub, ref)['id']}", f"/api/records/{ref}", "/",
                 "/workflows/yard-job"):
        code, body = follow(server, path, tok)
        assert code == 200, (path, code)
        if path == f"/items/{the_item(hub, ref)['id']}":
            assert "The job is estimated, asked when you move it." in body
    assert hub.engine.ways_refused(M(hub, "una"), hub.engine.run(the_item(hub, ref)["run_id"]), hub.engine.step_of(the_item(hub, ref))[2]) == {}
    assert runs == []


def test_a_move_by_hand_is_offered_and_asked_when_made(hub, runs):
    use(hub, job_flow([ESTIMATED]))
    ref = a_job(hub, paint="blue")
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    rt = hub.record_type("Job")
    rec = stored(hub, ref)
    t = hub.type_for(rt, rec).transition("checking", "working")
    assert hub.move_refusal(M(hub, "una"), rt, ref, rec, t) is None and runs == []
    with pytest.raises(Invalid, match="Say how long"):
        hub.move_record(M(hub, "una"), ref, "working")
    assert len(runs) == 1 and stored(hub, ref)["stage"] == "checking"


# ------------------------------------------------------------------------------------------------ the start
def started(gates_):
    return job_flow(start={"to": "asked", "gates": gates_})


def holder(hub):
    rec = hub.create_record(M(hub, "mel"), "Holder", {"name": "Priya Singh", "berth": "C15", "phone": "902 555 0143"})
    return {"reference": f"Holder/{rec['id']}"}


def test_the_start_is_asked_from_a_page_the_api_an_import_and_an_automation(hub, server, runs):  # noqa: F811
    who = holder(hub)
    use(hub, started([ESTIMATED]))
    new = lambda: hub.records.search("Job", limit=None)  # noqa: E731
    had = len(new())
    data = {"holder": who, "what": "Antifoul", "stage": "asked"}
    with pytest.raises(Invalid, match="to make a yard job: Say how long"):
        hub.create_record(M(hub, "mel"), "Job", data)
    with pytest.raises(Invalid, match="Say how long"):
        api(hub, server, None, "mel", "POST", "/api/records/Job", data)
    code, body = call(server, "POST", "/records/Job", token(hub, "mel"), form={"holder": who["reference"], "what": "Antifoul"})
    assert "Say how long" in body, (code, body[:500])
    spec = {"type": "Job", "format": "csv", "columns": {"holder": "Holder", "what": "What"}}
    rows = f"Holder,What\n{who['reference']},Antifoul\n".encode()
    before = len(runs)
    dry = importer.run(hub, M(hub, "mel"), json.dumps(spec), rows, dry_run=True)
    assert not dry["problems"] and len(runs) == before   # a preview asks no action
    got = importer.run(hub, M(hub, "mel"), json.dumps(spec), rows)
    assert "Estimate it first" in got["problems"][0] and "Left out" not in got["problems"][0]   # kept with the import
    flow = {"id": "yard-push", "title": "Make one", "start": {"label": "Go", "do": [
        {"id": "go", "title": "Make a job", "action": "record.create", "params": {"type": "Job", "data": data}}]}}
    use(hub, flow)
    step = hub.engine.run(hub.engine.start(M(hub, "una"), "yard-push")["id"])["steps"]["go"]
    assert step["state"] == "failed" and "Estimate it first" in step["error"] and "Left out" not in step["error"]
    assert len(new()) == had
    made = hub.create_record(M(hub, "mel"), "Job", {**data, "hours": 2})
    assert runs[-1]["before"] is None and runs[-1]["record"]["ref"] is None
    count = len(runs)
    hub.update_record(M(hub, "mel"), f"Job/{made['id']}", {"what": "Sand"})   # one that is there is never asked
    assert len(runs) == count


# ------------------------------------------------------------------------------------------------ what is refused when proposed
@pytest.mark.parametrize("over, word", [
    ({"writes": {"set": ["hours"]}, "reads": ["what"], "code": "def run(input):\n    return {'ok': True}\n"}, "it writes"),
    ({"asks": {"Holder": ["name"]}, "code": "def run(input, nova):\n    return {'ok': True}\n"}, "it asks Nova"),
    ({"params": [{"name": "by", "type": "member", "required": True}]}, "it takes by"),
])
def test_an_action_that_does_more_than_answer_is_no_gate(hub, over, word):
    own_action(hub, id="other", **over)
    with pytest.raises(Invalid) as e:
        hub.propose("gate", M(hub, "una"), gate_doc("x", action="other"))
    assert word in str(e.value.problems)


def test_a_gates_action_is_in_force_for_its_types_and_stays_one_that_only_answers(hub):
    for over, word in ((dict(action="gone"), "no action 'gone'"), (dict(types=["Holder"]), "works on Job"),
                       (dict(must="record.due != null"), "one of the three")):
        with pytest.raises(Invalid) as e:
            hub.propose("gate", M(hub, "una"), gate_doc("x", **over))
        assert word in str(e.value.problems), e.value.problems
    with pytest.raises(Invalid) as e:
        hub.propose_action(M(hub, "una"), action(writes={"set": ["hours"]}, reads=["what"], code="def run(input):\n    return {'ok': True}\n"))
    assert "asks it: estimate cannot be a gate" in str(e.value.problems)
    with pytest.raises(Invalid, match="the gate The job is estimated"):
        hub.retire(M(hub, "una"), "action", "estimate", "done with it")


@pytest.mark.parametrize("gate", [{"gate": "not-earlier", "started": True}, {"gate": "been-in", "states": ["asked"]},
                                  {"gate": "field-value", "field": "due", "is": "changed"}])
def test_the_start_takes_no_gate_that_reads_what_is_not_there_yet(hub, gate):
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "una"), json.dumps(started([gate])))
    assert "start: gate" in str(e.value.problems)


def test_the_approver_is_told_what_can_still_be_changed(hub):
    use(hub, job_flow([DUE, ESTIMATED]))
    notes = hub.agent_impact_of(None, hub.workflow("yard-job")[0])
    assert any(n.startswith("After “Pass”") and n.endswith(": Due.") for n in notes), notes
    assert "After “Pass” the record can still be changed in “Being worked on”, and what “The job is estimated” reads isn't known." in notes


# ------------------------------------------------------------------------------------------------ a type's checks as gates
CHECKS = [{"must": "record.what != 'nothing'", "message": "Say what to do"},
          {"when": "record.stage == 'asked'", "must": "record.hours != null", "message": "Say how long"},
          {"must": "record.due == null or record.due >= today", "message": "The date is past"}]


def test_a_types_checks_become_gates_that_refuse_what_they_refused(hub):
    rt = schema.parse(json.dumps(job_type(check=CHECKS)), hub)
    use(hub, job_flow())
    made, listed = gates.gates_of_checks(rt, hub.workflow("yard-job")[0])
    assert set(listed) == {"start", "ask", "pass", "back", "finish", "drop"}
    for doc in made.values():
        gates.parse(json.dumps(doc), hub)
    wf = hub.workflow("yard-job")[0]
    for gid, doc in made.items():
        out = hub.propose("gate", M(hub, "una"), json.dumps(doc))
        hub.approve(M(hub, "finn"), "gate", gid, out["version"])
    ref = to_checking(hub)
    rec = stored(hub, ref)
    edges = {e["id"]: e for e in [wf.shape["start"], *wf.shape["edges"]]}

    def said(eid, data, state):
        before = {**rec, **data, "stage": edges[eid]["from"] or "asked"}
        no = hub.edge_refusal(M(hub, "una"), wf, {**edges[eid], "gates": listed[eid]}, ref, before, {**before, "stage": state})
        return no and no.words
    assert said("pass", {"hours": 1}, "working") is None
    assert said("pass", {"what": "nothing"}, "working") == "Say what to do"
    assert said("pass", {"due": "2001-01-01"}, "working") == "The date is past"
    assert said("ask", {"hours": None}, "checking") == "Say how long"   # it did not hold of the record as it was in 'asked'
    assert said("start", {"hours": None}, "asked") == "Say how long"
    assert said("ask", {"hours": 2}, "checking") is None
