"""What a step of a run answered, was given or went wrong with is told only to whoever may open the record the run is about
(``visibility.Viewer.record_kept``). Others are told that it was done, and whoever answered reads their own answer."""
import html
import json

import pytest

from conftest import M, say_line
from nova import elsewhere, retrievals, visibility
from nova.web.server import App
from test_by_space import all_of
from test_hold_opens import AGENT, OTHERS, _api, _words, held  # noqa: F401
from test_mcp import call
from test_own_action_withheld import SECRET, failed, get

NEEDS = "needs access to: "


def _closed_to(hub, who: str, monkeypatch) -> None:
    from conftest import off_the_list
    off_the_list(hub, monkeypatch, ["PartsOrder"], who)
    hub._request_forgets()


def _closed_by_its_list(hub, who: str, monkeypatch) -> None:
    """The record's own View list leaves ``who`` out, and nothing else keeps it from them: only the one rule for a run's words says so."""
    was = type(hub).closed_record
    monkeypatch.setattr(type(hub), "closed_record", lambda self, member, ref, reach=None: member.get("id") == who or was(self, member, ref, reach))


def _told(hub, who: str, run: dict) -> dict[str, str]:
    """All that the run's page, its API, the track and the chat say of the run to ``who``."""
    said = {p: html.unescape(_api(hub, who, p)[1]) for p in (f"/runs/{run['id']}", f"/api/runs/{run['id']}", "/api/events?limit=400")}
    said["chat"] = json.dumps(call(hub, "core", who, "list_work", {}), default=str)
    said["steps"] = json.dumps(visibility.Viewer(hub, M(hub, who)).run_steps(hub.workflow_of(hub.engine.run(run["id"]))[0], hub.engine.run(run["id"])), default=str)
    return said


def _approve(hub, hold: str) -> None:
    seen = json.loads(_api(hub, "amara", f"/api/items/{hold}/context")[1])["seen"]
    assert _api(hub, "amara", f"/api/items/{hold}/decide", {"outcome": "approve", "seen": seen})[0] == 200


def test_a_held_answer_is_told_to_nobody_who_may_not_open_the_record(held, monkeypatch):  # noqa: F811
    """The record alone is closed to Amara, who may still see the run: the answer is not in it."""
    hub, run, hold = held
    words = _words(hub, hold)
    assert words in _told(hub, "amara", run)["/api/events?limit=400"]
    _closed_to(hub, "amara", monkeypatch)
    assert visibility.may_see_run(hub, M(hub, "amara"), hub.engine.run(run["id"]))
    for where, said in _told(hub, "amara", run).items():
        assert words not in said, where
    held_event = next(e for e in json.loads(_api(hub, "amara", "/api/events?limit=400")[1])["events"] if e["action"] == "item.held")
    assert held_event["data"]["step"] == "prepare" and NEEDS in held_event["data"]["hidden"] and held_event["at"]
    assert words in _told(hub, "liam", run)["/api/events?limit=400"]   # who may open it reads it as before


def test_a_step_is_said_to_be_done_and_not_what_it_answered(held, monkeypatch):  # noqa: F811
    """Amara approved it and then may open the parts order no longer."""
    hub, run, hold = held
    words = _words(hub, hold)
    work = hub.engine.item(hold)["output"]["holds"]
    _approve(hub, hold)
    _closed_to(hub, "amara", monkeypatch)
    assert hub.closed_record(M(hub, "amara"), run["record"])
    for where, said in _told(hub, "amara", run).items():
        assert words not in said, where
    assert "result needs access to: " in _told(hub, "amara", run)[f"/runs/{run['id']}"]
    assert words in _told(hub, "liam", run)["/api/runs/" + run["id"]]
    item = hub.engine.item(work)
    assert words in json.dumps(hub.engine.item_given(M(hub, "liam"), item), default=str)
    item = {**item, "history": [{**e, "outcome": "SECRETOUTCOME"} for e in item["history"]]}
    assert "SECRETOUTCOME" in json.dumps(hub.engine.item_given(M(hub, "liam"), item), default=str)
    given = hub.engine.item_given(M(hub, "amara"), item)
    assert given["output"] is None and "SECRETOUTCOME" not in json.dumps(given, default=str)
    wf = hub.workflow_of(hub.engine.run(run["id"]))[0]
    table = lambda who: App(hub, dev=True)._step_history(M(hub, who), wf, item)  # noqa: E731
    assert "secretoutcome" in table("liam").lower() and "secretoutcome" not in table("amara").lower()


def test_the_page_of_finished_work_says_what_is_needed(held, monkeypatch):  # noqa: F811
    """The work is Amara's, who may open the record no longer."""
    hub, run, hold = held
    words = _words(hub, hold)
    work = hub.engine.item(hold)["output"]["holds"]
    said = hub.engine.item(work)["output"]
    _approve(hub, hold)
    hub.db.items.set(work, {"status": "done", "step_id": "prepare", "output": said, "assignee": "amara", "claimed_by": None})   # work that ends at this step, theirs
    path = f"/items/{work}"
    assert words in html.unescape(_api(hub, "liam", path)[1])
    _closed_by_its_list(hub, "amara", monkeypatch)
    code, page = _api(hub, "amara", path)
    assert code == 200 and words not in html.unescape(page) and "Content needs access to: " in page


def test_an_error_and_an_input_are_not_said_either(held, monkeypatch):  # noqa: F811
    hub, run, hold = held
    _closed_to(hub, "amara", monkeypatch)
    row = {**hub.engine.run(run["id"]), "started_by": "jo"}
    wf = hub.workflow_of(row)[0]
    failed = {"state": "failed", "by": "workflow:x", "error": "SECRETERROR", "log": "SECRETLOG"}
    viewer = visibility.Viewer(hub, M(hub, "amara"))
    kept = viewer.own_kept(row, wf, "details", failed)
    assert "SECRET" not in json.dumps(kept) and kept["state"] == "failed" and "you need access to" in kept["error"]
    assert visibility.Viewer(hub, M(hub, "liam")).own_kept(row, wf, "details", failed) == failed
    told, needs = viewer.input_told(row)
    assert told == {} and needs and row["ctx"]["input"]


def test_what_a_decision_was_said_with_is_not_told(held, monkeypatch):  # noqa: F811
    """An event that holds no output: a decision's outcome and comment."""
    hub, run, hold = held
    _closed_to(hub, "amara", monkeypatch)
    ev = {"seq": 10 ** 9, "action": "gate.decided", "actor": "rana", "actor_kind": "person", "subject": "item:x", "run_id": run["id"],
          "cause": None, "data": {"step": "decide", "outcome": "SECRETOUTCOME", "comment": "SECRETCOMMENT"}}
    told = visibility.Viewer(hub, M(hub, "amara")).event(ev)
    assert "SECRET" not in json.dumps(told) and told["data"]["step"] == "decide" and NEEDS in told["data"]["hidden"]
    assert "SECRETCOMMENT" in json.dumps(visibility.Viewer(hub, M(hub, "liam")).event(ev))
    own = {**ev, "seq": 10 ** 9 + 1, "actor": "amara"}   # their own decision and comment stay theirs to read
    assert "SECRETCOMMENT" in json.dumps(visibility.Viewer(hub, M(hub, "amara")).event(own))


def test_whoever_answered_reads_their_own_answer(held, monkeypatch):  # noqa: F811
    hub, run, hold = held
    row = {**hub.engine.run(run["id"]), "ctx": {"decide": {"by": "amara", "comment": "MYWORDS", "outcome": "x"}}, "steps": {}}
    _closed_to(hub, "amara", monkeypatch)
    viewer = visibility.Viewer(hub, M(hub, "amara"))
    assert viewer.record_kept(row, "decide") is None and viewer.record_kept(row, "prepare")
    wf = hub.workflow_of(row)[0]
    assert "MYWORDS" in json.dumps(viewer.step_output(wf, row, "decide"))
    ending = lambda who: App(hub, dev=True)._pass_ending(M(hub, who), row)  # noqa: E731
    row["ctx"]["decide"] = {"by": "rana", "comment": "MYWORDS", "outcome": "x"}
    assert ending("liam")["comment"] == "MYWORDS" and ending("amara") is None


def test_a_page_of_another_record_and_the_phone_say_nothing_of_it(held, monkeypatch):  # noqa: F811
    """What an agent looked up (another record's History), and what a step says to read out."""
    hub, run, hold = held
    _approve(hub, hold)
    seq = next(e["seq"] for e in hub.track.list(run_id=run["id"], limit=500) if e["action"] == "item.completed")
    act = {"seq": seq, "action": "item.completed", "actor": "service-admin-agent", "run_id": run["id"], "data": {"step": "prepare"}}
    monkeypatch.setattr(retrievals, "read", lambda *a: {(run["id"], "prepare"): [{"seq": seq - 1}]})
    monkeypatch.setattr(retrievals, "cited", lambda *a: {})
    monkeypatch.setattr(retrievals, "Lines", lambda *a: type("L", (), {"lines": lambda self, calls, cited: ["SECRETCALL"]})())
    looked = lambda who: elsewhere.Elsewhere(hub, M(hub, who), "Customer/none").looked_up([act], None)  # noqa: E731
    said = {**hub.engine.run(run["id"])["ctx"], "prepare": {"say_now": "SECRETSAY", "by": "service-admin-agent"}}
    hub.db.runs.set(run["id"], {"ctx": said})
    phone = lambda who: App(hub, dev=True).tell_the_caller(run["id"], [], M(hub, who))  # noqa: E731
    assert looked("liam") and "SECRETSAY" in phone("liam")
    _closed_by_its_list(hub, "liam", monkeypatch)
    assert not looked("liam") and "SECRETSAY" not in phone("liam")


def test_whose_event_it_is_lifts_nothing_else_that_is_kept_from_them(hub):
    """Rana, who may not read a value an own action was given, sets it going again: the event is theirs, and its error quotes the value."""
    run = failed(hub)
    hub.engine.retry(M(hub, "rana"), run["id"], "weigh", "fixed")
    ev = hub.db.events.find_one({"run_id": run["id"], "action": "step.retried", "actor": "rana"})
    assert SECRET in ev["data"]["error"]
    for path in (f"/api/runs/{run['id']}", "/api/events", f"/api/events/{ev['seq']}/chain", "/track", f"/track/{ev['seq']}"):
        assert SECRET not in get(hub, "rana", path), path
