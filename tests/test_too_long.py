"""A transaction that is not done within the time the database gives one (``store.TooLong``): nothing of it is kept, it is not run again,
and whoever asked reads why. The database's own limit is not lowered for a test (it is the server's): the store is told a short one, and
the write is made to fail as the server fails one it has given up on."""
import time

import pytest
from pymongo.errors import OperationFailure

from conftest import M
from nova.store import TOO_MUCH, TooLong, Transient
from nova.web.server import App
from test_action_refuses import action, finish, open_task, way, wrong
from test_way_order import hub, run_of, stored, told  # noqa: F401 - ``hub`` is the fixture

LOOKS = "def run(input):\n    return {}\n"


def given_up():
    return OperationFailure("Transaction has been aborted.", 251, {"errorLabels": ["TransientTransactionError"]})


def too_slow(hub, monkeypatch, *, seconds=1):
    """The action's answer takes longer to write than the database gives: the count of the times it was tried."""
    tried = []
    monkeypatch.setattr(hub.db, "_limit", seconds)

    def slow(*a, **k):
        tried.append(1)
        time.sleep(seconds)
        raise given_up()
    monkeypatch.setattr(hub.engine, "_own_result", slow)
    return tried


def test_a_job_s_answer_too_big_to_write_is_refused_once_and_in_words(hub, monkeypatch):
    way(hub, action(hub, code=LOOKS, refuses=None))
    ref = wrong(hub)
    hub.jobs_async = True
    finish(hub, ref, "finn", note="fine")
    tried = too_slow(hub, monkeypatch)
    assert hub.engine.run_jobs() == 1 and len(tried) == 1
    run = run_of(hub, ref)
    assert run["steps"]["look"]["again"] == TOO_MUCH and run["steps"]["check-named"]["state"] == "pending"
    assert open_task(hub, ref)["assignee"] == M(hub, "finn")["id"] and stored(hub, ref)["stage"] == "looking"
    assert TOO_MUCH in told(hub) and not hub.engine.jobs()
    said = hub.db.events.find_one({"action": "step.refused", "run_id": run["id"]})["data"]
    assert (said["error"], said["reopened"], said["action_version"]) == (TOO_MUCH, "look", 1)


def test_where_the_work_cannot_be_opened_again_the_step_fails_with_the_words(hub, monkeypatch):
    note = {"id": "note-it", "title": "Note it", "action": "record.comment", "params": {"by": "finn", "body": "looked"}}
    way(hub, note, action(hub, code=LOOKS, refuses=None))
    ref = wrong(hub)
    hub.jobs_async = True
    finish(hub, ref, "finn", note="fine")
    too_slow(hub, monkeypatch)
    assert hub.engine.run_jobs() == 1
    steps = run_of(hub, ref)["steps"]
    assert (steps["check-named"]["state"], steps["check-named"]["error"], steps["look"]["state"]) == ("failed", TOO_MUCH, "done")


def test_an_answer_taken_at_once_keeps_nothing_and_says_why(hub, monkeypatch):
    way(hub, action(hub, code=LOOKS, refuses=None))
    ref = wrong(hub)
    too_slow(hub, monkeypatch)
    before = run_of(hub, ref)["steps"]
    with pytest.raises(TooLong, match="too much for one go"):
        finish(hub, ref, "finn", note="fine")
    assert run_of(hub, ref)["steps"] == before and open_task(hub, ref) and stored(hub, ref)["stage"] == "looking"


def test_what_is_lost_with_time_to_spare_is_run_again(hub):
    tried = []

    def once():
        tried.append(1)
        if len(tried) == 1:
            raise given_up()
        return "done"
    assert hub.db.atomic(once) == "done" and len(tried) == 2


def test_a_page_says_it_in_words(hub, monkeypatch):
    app = App(hub, dev=True)

    def long(*a, **k):
        raise TooLong()
    monkeypatch.setattr(app, "_dispatch", long)
    for path, kind in (("/", "text/html"), ("/api/records", "application/json")):
        status, headers, body = app.handle("GET", path, {"host": "localhost"}, b"")
        assert status == 422 and headers["Content-Type"].startswith(kind) and "oo much for one go" in body.decode()
