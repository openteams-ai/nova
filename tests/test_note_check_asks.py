"""The note above a start's form may ask Nova while it is worked out (``trigger.start_note_check``, #770): as the person who opens
the form reads, keeping nothing, never stopping the start. No other check may."""
import json

from conftest import M, private
from test_answer_checks import LOOK, approve_action, hub, looks, refused, start  # noqa: F401 - hub is a fixture
from test_gates_asked import a_job, use

from nova import list_actions

COUNT = '''def run(input, nova):
    jobs = nova.records.find("Job", limit=20)
    return {"ok": False, "message": "Jobs in hand: %s" % ", ".join(sorted(j["fields"]["what"] for j in jobs))}
'''
NOBODY = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}


def counting(code=COUNT, **over):
    return json.dumps({"id": "in-hand", "title": "Jobs in hand", "record": "Job", "asks": {"Job": ["what"]}, "code": code, **over})


def noted(hub, code=COUNT):
    approve_action(hub, counting(code))
    use(hub, {**LOOK, "trigger": {"start_note_check": "in-hand"}})
    return hub.workflow("yard-look")[0]


def test_the_note_says_only_what_whoever_opens_the_form_may_open_and_keeps_nothing(hub):  # noqa: F811
    wf = noted(hub)
    shut, open_ = a_job(hub, what="Paint the boom"), a_job(hub)
    private(hub, shut, people=["mel"])
    events = len(list(hub.db.events.find({})))
    for who, said in (("mel", "Jobs in hand: Antifoul the hull, Paint the boom"), ("bo", "Jobs in hand: Antifoul the hull")):
        assert [n["words"] for n in hub.engine.start_notes(wf, M(hub, who), open_)] == [said], who
    assert {e["action"] for e in list(hub.db.events.find({}))[events:]} <= {"records.listed"}   # (that they looked, and nothing else)


def test_a_start_with_nobody_at_it_asks_no_note(hub, monkeypatch):  # noqa: F811
    wf = noted(hub)
    ref = a_job(hub)
    ran = []
    monkeypatch.setattr(list_actions.Lists, "__call__", lambda self, what, given: ran.append(what) or [])
    assert hub.engine.start_notes(wf, NOBODY, ref) == [] and not ran


def test_a_note_that_fails_or_runs_too_long_is_left_out_and_the_start_goes_on(hub, monkeypatch):  # noqa: F811
    ref = a_job(hub)
    wf = noted(hub, 'def run(input, nova):\n    nova.records.find("Job")\n    raise ValueError("kept-inside")\n')
    assert hub.engine.start_notes(wf, M(hub, "bo"), ref) == []
    monkeypatch.setattr(list_actions, "WITHIN", -1)   # (the time it has for asking is over before it asks)
    approve_action(hub, counting('def run(input, nova):\n    try:\n        nova.records.find("Job")\n    except Exception:\n        pass\n    return {"ok": False, "message": "All the same."}\n'))
    assert hub.engine.start_notes(wf, M(hub, "bo"), ref) == []
    start(hub, "bo", ref)
    assert looks(hub, ref) == 1


def test_no_other_check_may_ask(hub):  # noqa: F811
    approve_action(hub, counting())
    why = str(refused(hub.propose_workflow, M(hub, "una"), json.dumps({**LOOK, "trigger": {"start_check": "in-hand"}})).problems)
    assert "in-hand cannot be a check: it asks Nova for other things" in why
