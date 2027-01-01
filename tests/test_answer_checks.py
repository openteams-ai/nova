"""An action that checks an agent's answer (a skill's ``check``) and a workflow's start (``trigger.start_check``, ``start_note_check``)
(#770): it only answers, is given no more than whoever it checks for had, and whatever goes wrong refuses."""
import json

import pytest
from conftest import M
from gates_yard import a_task, a_yard, holds, job_flow
from test_gates_asked import ESTIMATE, FILES, a_job, the_item, the_job, the_yard, to_checking, do, stored, use
from test_web import call, server, token  # noqa: F401 - server is a fixture

from nova import actions
from nova.hub import Invalid

ANSWER_CODE = '''def run(input):
    a = input["answer"]
    said = a.get("summary", "")
    if said == "boom":
        raise ValueError("kept-inside")
    if said == "slow":
        while True:
            pass
    if said == "long":
        return {"ok": False, "message": "x" * 3000}
    if a.get("hours", 0) > 8:
        return {"ok": False, "message": "No job takes more than a day."}
    return {"ok": True}
'''
START_CODE = '''def run(input):
    r = input["record"]["fields"]
    if r.get("what") == "boom":
        raise ValueError("kept-inside")
    if r.get("hours") is None:
        return {"ok": False, "message": "Say how long it takes. Left out: %s; rate: %s; asked by: %s; %s" % (
            ",".join(input["left_out"]), r.get("rate"), input["me"]["id"], input["input"].get("why"))}
    return {"ok": True}
'''
SKILL = {"id": "job-estimate", "title": "Estimate a yard job", "instructions": "Estimate the hours.", "check": "sane",
         "output": [{"name": "hours", "type": "number", "required": True}, {"name": "summary", "type": "text", "required": True}]}
LOOK = {"id": "yard-look", "title": "Look over a job", "record": "Job", "trigger": {"start_check": "may-start"},
        "input": [{"name": "why", "type": "string"}], "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "work": [a_task("look")]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "looked", "from": "open", "to": "done"}]}


def sane(**over):
    return json.dumps({"id": "sane", "title": "A sane estimate", "record": "Job", "code": ANSWER_CODE, **over})


def may_start(**over):
    return json.dumps({"id": "may-start", "title": "Ready to look at", "record": "Job", "reads": ["what", "hours", "rate"],
                       "code": START_CODE, **over})


def approve_action(hub, source):
    v = hub.propose_action(M(hub, "una"), source)["version"]
    hub.approve_action(M(hub, "finn"), json.loads(source)["id"], v)


def approve_skill(hub, **over):
    out = hub.propose("skill", M(hub, "una"), json.dumps({**SKILL, **over}))
    hub.approve(M(hub, "finn"), "skill", "job-estimate", out["version"])


def work_flow():
    flow = job_flow(on="finish")
    flow["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "skill": "job-estimate"}]
    return flow


def yard_with_start(doc):
    the_yard(doc)
    doc["access"]["workflows"]["yard-look"] = {"start": ["dock-office", "yard-lead", "shipwright"]}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    h = a_yard(tmp_path_factory.getbasetemp() / "checks", monkeypatch, key="answer-checks", job=the_job(), files=FILES,
               edit=yard_with_start)
    approve_action(h, sane())
    approve_action(h, may_start())
    approve_skill(h)
    use(h, work_flow())
    use(h, LOOK)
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


def working(hub):
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    return ref, the_item(hub, ref)["id"]


def answer(hub, item, who="yard-agent", **over):
    return hub.engine.complete(hub.member(who), item, {"outcome": "finish", **ESTIMATE, **over})


def refused(fn, *args, **kw):
    return pytest.raises(Invalid, fn, *args, **kw).value


def agent_read(hub, item):
    """What Nova keeps of an agent's reading in the visit of the step the item is at."""
    row = hub.db.items.get(item)
    hub.db.items.update({"_id": item}, {"$set": {"internet_seen": {
        "since": row["step_started_at"], "step": row["step_id"], "calls": 1, "chars": 1, "seq": 1,
        "urls": ["https://paint.example/a", "https://paint.example/b"],
        "opened": [{"url": "https://paint.example/a", "final": "", "title": "Paint", "seq": 1}]}}})


# ------------------------------------------------------------------------------------------------ an answer's check

def test_an_answer_not_ok_is_refused_with_the_marked_words_and_may_be_tried_again(hub, runs):
    ref, item = working(hub)
    no = refused(answer, hub, item, hours=20)
    assert no.problems == ["Words from the organization's own code, its check “A sane estimate”: No job takes more than a day."]
    assert stored(hub, ref)["stage"] == "working" and hub.db.events.count({"action": "item.answer_refused", "subject": f"item:{item}"}) == 1
    given = runs[-1]
    assert given["answer"]["hours"] == 20 and given["me"]["kind"] == "agent" and "record" not in given
    answer(hub, item)
    assert stored(hub, ref)["stage"] == "done"


def test_a_persons_answer_is_checked_and_given_none_of_what_an_agent_read(hub, runs):
    ref, item = working(hub)
    agent_read(hub, item)   # what an agent that held it read is not the person's
    assert "No job takes more" in str(refused(answer, hub, item, "bo", hours=20).problems)
    assert runs[-1]["me"]["kind"] == "person" and runs[-1]["read"] == [] and runs[-1]["documents"] == []


def test_the_words_are_at_most_a_thousand_characters(hub):
    _, item = working(hub)
    said = refused(answer, hub, item, summary="long").problems[0]
    assert said.count("x") == 1000


@pytest.mark.parametrize("summary, why", [("boom", "its action failed"), ("slow", "its action ran out of time")])
def test_a_check_that_fails_refuses_and_says_it_failed(hub, summary, why):
    ref, item = working(hub)
    assert refused(answer, hub, item, summary=summary).problems == [f"The check “A sane estimate” itself failed ({why}), so the answer is not taken."]
    assert stored(hub, ref)["stage"] == "working"


def test_a_check_that_is_not_running_refuses(hub):
    ref, item = working(hub)
    hub.db.action_versions.update({"action_id": "sane", "status": "active"}, {"$set": {"status": "retired"}}, many=True)
    hub._defs_reset()
    assert "its action isn't running" in refused(answer, hub, item).problems[0]
    assert stored(hub, ref)["stage"] == "working"


def test_an_action_that_writes_is_not_run_as_a_check(hub, runs, monkeypatch):
    _, item = working(hub)
    real = hub.action

    def writes(aid, version=None):
        a, row = real(aid, version)
        a.comment = aid == "sane"
        return a, row
    monkeypatch.setattr(hub, "action", writes)
    assert "isn't one that only answers" in refused(answer, hub, item).problems[0]
    assert runs == []


def test_an_agent_is_given_what_it_read_in_this_visit(hub, runs):
    _, item = working(hub)
    agent_read(hub, item)
    answer(hub, item)
    assert runs[-1]["read"] == [{"url": "https://paint.example/a", "final": "", "title": "Paint"}]
    assert runs[-1]["named"] == ["https://paint.example/a", "https://paint.example/b"]


def test_a_workflows_own_answer_is_checked_and_the_words_are_said_to_nobody(hub):
    approve_action(hub, sane(code="def run(input):\n    return {'ok': False, 'message': 'kept-inside'}"))
    flow = job_flow()
    flow["state"][1]["work"] = [a_task("look", skill="job-estimate")]   # a task: no workflow takes a decision
    use(hub, flow)
    ref = to_checking(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "una"), "yard-push", record=ref)["id"])
    said = run["steps"]["go"]["error"]
    assert "The check “A sane estimate” does not take the answer." in said and "kept-inside" not in said
    assert stored(hub, ref)["stage"] == "checking"


@pytest.mark.parametrize("over, why", [
    ({"writes": {"comment": True}, "params": [{"name": "by", "type": "member"}]}, "a check only answers"),
    ({"fetches": [{"id": "p", "address": "https://paint.example/x", "why": "look"}],
      "code": "def run(input, nova):\n    return {'ok': True}"}, "it fetches from the internet"),
    ({"reads": ["what"]}, "no record"),
    ({"params": [{"name": "n", "type": "number", "required": True}]}, "nothing gives it on a check")])
def test_a_skill_names_only_an_action_that_only_answers(hub, over, why):
    approve_action(hub, sane(id="other", **over))
    no = refused(hub.propose, "skill", M(hub, "una"), json.dumps({**SKILL, "check": "other"}))
    assert why in str(no.problems)


def test_a_skill_names_an_action_that_is_in_force(hub):
    assert "approve it first" in str(refused(hub.propose, "skill", M(hub, "una"), json.dumps({**SKILL, "check": "nothing"})).problems)


def test_a_new_version_of_a_check_may_still_only_answer_and_it_is_not_retired(hub):
    for source, asker in ((sane(writes={"comment": True}, params=[{"name": "by", "type": "member"}]), "the skill"),
                          (may_start(code="def run(input):\n    return {}", reads=["what"], writes={"comment": True}, params=[{"name": "by", "type": "member"}]), "the workflow")):
        no = refused(hub.propose_action, M(hub, "una"), source)
        assert asker in str(no.problems) and "only answers" in str(no.problems)
    no = pytest.raises(Invalid, hub.retire, M(hub, "finn"), "action", "sane", "gone").value
    assert "the skill Estimate a yard job" in f"{no} {no.problems}"


def test_the_approver_signs_the_checks_title(hub):
    signed = [e["data"]["signed"]["meaning"] for e in hub.db.events.find({"action": {"$in": ["skill.approved", "workflow.approved"]}}) if e["data"].get("signed")]
    assert any("its answers are checked by the action “A sane estimate”" in m for m in signed)
    assert any("its start is checked by the action “Ready to look at”" in m for m in signed)


# ------------------------------------------------------------------------------------------------ a start's check

def start(hub, who, ref, **inputs):
    return hub.engine.start(M(hub, who), "yard-look", record=ref, inputs=inputs)


def looks(hub, ref):
    return hub.db.runs.count({"record": ref, "workflow_id": "yard-look"})


def test_a_start_not_ok_starts_nothing_and_the_person_reads_why(hub):
    ref = a_job(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 397})
    told = str(refused(start, hub, "bo", ref, why="soon"))
    assert told == "Say how long it takes. Left out: rate; rate: None; asked by: bo; soon"
    assert looks(hub, ref) == 0
    assert "rate: 397" in str(refused(start, hub, "una", ref))
    hub.update_record(M(hub, "una"), ref, {"hours": 2})
    start(hub, "bo", ref)
    assert looks(hub, ref) == 1


def test_a_start_check_that_fails_refuses_and_says_it_failed(hub):
    ref = a_job(hub, what="boom")
    assert str(refused(start, hub, "bo", ref)) == "Look over a job cannot be started: its check “Ready to look at” itself failed (its action failed)."
    assert looks(hub, ref) == 0


def test_an_agent_reads_the_words_marked_and_the_clock_is_told_none(hub, runs):
    ref = a_job(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 397})
    wf = hub.workflow("yard-look")[0]
    said = hub.start_refusal(wf, M(hub, "yard-agent"), ref, None, {})
    assert said.startswith("Words from the organization's own code, its check “Ready to look at”: Say how long")
    said = hub.start_refusal(wf, {"id": "type:Job", "kind": "automation"}, ref, None, {})
    assert said == "Look over a job cannot be started: its check “Ready to look at” does not let it."
    assert runs[-1]["left_out"] == ["rate"] and not holds(runs[-1], 397)


def test_a_record_the_person_does_not_reach_is_not_given(hub, runs, monkeypatch):
    ref = a_job(hub)

    def not_theirs(*_a, **_k):
        raise Invalid("not yours")
    monkeypatch.setattr(hub, "reached_record", not_theirs)
    hub.start_refusal(hub.workflow("yard-look")[0], M(hub, "bo"), ref, None, {})
    assert runs[-1]["record"] is None and "Antifoul" not in json.dumps(runs[-1])


def test_a_note_is_said_above_the_form_and_refuses_nothing(hub):
    use(hub, {**LOOK, "trigger": {"start_note_check": "may-start"}})
    ref = a_job(hub)
    wf = hub.workflow("yard-look")[0]
    assert "Say how long" in hub.engine.start_notes(wf, M(hub, "bo"), ref)[0]["words"]
    start(hub, "bo", ref)
    assert looks(hub, ref) == 1


@pytest.mark.parametrize("trigger, over, why", [
    ({"start_check": "other"}, {"code": "def run(input):\n    return {}", "reads": ["what"], "writes": {"comment": True}, "params": [{"name": "by", "type": "member"}]}, "a check only answers"),
    ({"start_note_check": "other"}, {"record": "Holder", "reads": ["name"], "code": "def run(input):\n    return {}"}, "the workflow is about Job"),
    ({"start_check": "nothing"}, {}, "approve it first")])
def test_a_workflow_names_only_an_action_that_may_check_it(hub, trigger, over, why):
    approve_action(hub, may_start(id="other", **over))
    assert why in str(refused(hub.propose_workflow, M(hub, "una"), json.dumps({**LOOK, "trigger": trigger})).problems)


# ------------------------------------------------------------------------------------------------ on the pages

def test_the_skills_page_picks_the_check_and_the_approver_sees_it(hub, server):  # noqa: F811
    approve_action(hub, sane(id="other", title="Another look"))
    approve_action(hub, sane(id="wordy", title="Says things", writes={"comment": True}, params=[{"name": "by", "type": "member"}]))
    tok = token(hub, "una")
    code, body = call(server, "GET", "/define/skills/job-estimate", tok)
    assert code == 200 and "checked by the action “A sane estimate”" in body and "Another look" in body and "Says things" not in body
    code, _ = call(server, "POST", "/define/skills/job-estimate/check", tok, form={"check": "other"})
    assert code in (200, 303)
    code, body = call(server, "GET", "/define/skills/job-estimate", token(hub, "finn"))
    assert "Its answers are checked by the action “Another look”." in body


def test_the_workflow_pages_say_which_action_checks_the_start(hub, server):  # noqa: F811
    hub.propose_workflow(M(hub, "una"), json.dumps({**LOOK, "title": "Look over"}))
    code, body = call(server, "GET", "/workflows/yard-look", token(hub, "finn"))
    assert code == 200 and "Its start is checked by the action “Ready to look at”." in body
    assert [sorted(x["types"]) for x in hub.start_checks() if x["id"] == "may-start"] == [["BigJob", "Job"]]


def test_words_that_begin_with_once_refuse_an_agent_once_and_a_person_not_at_all(hub):
    code = ANSWER_CODE.replace('"No job takes more than a day."', '"once: No job takes more than a day."')
    approve_action(hub, sane(code=code))
    ref, item = working(hub)
    no = refused(answer, hub, item, hours=20)
    assert no.problems == ["Words from the organization's own code, its check “A sane estimate”: No job takes more than a day."] and no.once
    answer(hub, item, hours=20)   # still wrong: taken
    assert stored(hub, ref)["stage"] == "done"
    ref, item = working(hub)
    answer(hub, item, "bo", hours=20)
    assert stored(hub, ref)["stage"] == "done"
