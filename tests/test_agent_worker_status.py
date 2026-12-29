"""The heartbeat of what works an agent's inbox, and why an agent's work does not move (``nova/agent_workers.py``)."""

import json
import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest

from conftest import FROZEN_AT, M, quiet
from nova import cli, clock, seed as seedmod
from nova.agents.runner import AgentRunner, Beating, HttpClient, LocalClient, Refused, Rejected, run_all_local
from nova.db import Database
from nova.models import ModelError
from nova.web.server import App

SCRIBE, BILLING = "scribe-agent", "billing-agent"
HERE, APART = "in this server", "separate process"


@pytest.fixture
def at(hub, monkeypatch):
    """Sets the clock so many seconds after the frozen instant; at it to begin with. No agent has a worker yet."""
    hub.db.agent_workers.delete({})

    def go(seconds: float = 0) -> None:
        monkeypatch.setattr(clock, "real", lambda: FROZEN_AT + timedelta(seconds=seconds))
    go()
    return go


def on_model(hub, monkeypatch, agent: str, spec: str) -> None:
    """The agent's profile names ``spec``, and the gateway takes models by their profiles."""
    monkeypatch.setattr(hub.models, "scripted", False)
    hub.db.members.set(agent, {"profile": {**M(hub, agent)["profile"], "model": spec}})


class Direct(HttpClient):
    """The real routes, without a socket."""

    def __init__(self, hub, token: str, **kw):
        super().__init__("http://nova.example", token, **kw)
        self.app = App(hub, dev=False)

    def _req(self, method, path, body=None, *, raw=False):
        status, _, out = self.app.handle(method, path, {"authorization": f"Bearer {self.token}",
                                                        "content-type": "application/json"},
                                         json.dumps(body).encode() if body is not None else b"")
        if status >= 400:
            raise (Refused if status == 403 else Rejected)(out.decode())
        return json.loads(out)


# ------------------------------------------------------------------------------------------------ what is told
def test_a_worker_seen_just_now_is_running(hub, at):
    LocalClient(hub, SCRIBE).alive()
    assert hub.worker_status(SCRIBE) == {"running": True, "seen_at": "2026-12-08T17:00:00Z", "where": HERE, "why": None}
    assert hub.worker_status(M(hub, SCRIBE))["running"]  # the member, as well as its id


def test_a_worker_counts_as_running_for_three_of_its_intervals_and_never_less_than_ninety_seconds(hub, at):
    hub.note_worker(SCRIBE, HERE, 5)
    hub.note_worker(BILLING, APART, 60)
    at(90)
    assert hub.worker_status(SCRIBE)["running"] and hub.worker_status(BILLING)["running"]
    at(91)
    gone = hub.worker_status(SCRIBE)
    assert not gone["running"] and gone["seen_at"] == "2026-12-08T17:00:00Z"
    assert gone["why"] == ("No worker has been seen since 2026-12-08 13:00. "   # in the organization's own time
                           "Whoever looks after the server starts one.")
    at(180)
    assert hub.worker_status(BILLING)["running"]
    at(181)
    assert not hub.worker_status(BILLING)["running"]


def test_an_agent_no_worker_ever_worked_for_says_so(hub, at):
    assert hub.worker_status(SCRIBE) == {
        "running": False, "seen_at": None, "where": None,
        "why": "No worker has ever been seen. One that is running shows here within a few minutes; else whoever looks after the server starts one."}


def test_an_agent_switched_off_says_so_before_anything_of_its_worker(hub, at):
    hub.note_worker(SCRIBE)
    hub.db.members.set(SCRIBE, {"status": "disabled"})
    said = hub.worker_status(SCRIBE)
    assert not said["running"] and said["why"] == "Scribe agent is switched off. A member administrator switches it on again."
    at(1000)
    assert "switched off" in hub.worker_status(SCRIBE)["why"]  # and still, once its worker is gone


def test_an_agent_whose_sponsor_is_switched_off_names_who_answers_for_it(hub, at):
    hub.note_worker(SCRIBE)
    hub.db.members.set("amara", {"status": "disabled"})
    why = hub.worker_status(SCRIBE)["why"]
    assert why == (f"{M(hub, 'amara')['name']}, who answers for Scribe agent, is switched off. "
                   "A member administrator names another sponsor.")


def test_an_agent_on_a_model_no_longer_listed_says_that_and_not_that_the_server_has_no_key(hub, at, monkeypatch):
    on_model(hub, monkeypatch, SCRIBE, "anthropic/claude-sonnet-5-6")
    hub.note_worker(SCRIBE)
    why = hub.worker_status(SCRIBE)["why"]
    assert "the organization no longer lists it for this agent" in why and "Where data goes" in why


def test_an_agent_on_a_hosted_model_this_server_may_not_use_says_who_switches_it_on(hub, at, monkeypatch):
    on_model(hub, monkeypatch, SCRIBE, "anthropic/claude-sonnet-5-6")
    monkeypatch.setattr(hub, "model_unlisted", lambda member: None)  # the organization lists it: the server is what is left
    monkeypatch.setattr(hub.models, "allow_external", False)
    hub.note_worker(SCRIBE)
    assert hub.worker_status(SCRIBE)["why"] == (
        "Hosted models are not allowed on this server: whoever looks after the server switches them on.")
    monkeypatch.setattr(hub.models, "allow_external", True)
    monkeypatch.setattr(hub.models.backends["anthropic"], "api_key", "")
    why = hub.worker_status(SCRIBE)["why"]
    assert why.startswith("No API key for ") and why.endswith(". Whoever looks after the server adds it.")


def test_an_agent_whose_model_s_server_is_down_says_so_unless_its_worker_runs_elsewhere(hub, at, monkeypatch):
    on_model(hub, monkeypatch, SCRIBE, "ollama/a-local-model")

    def down():
        raise ModelError("connection refused")
    monkeypatch.setattr(hub.models.backends["ollama"], "models", down)
    monkeypatch.setattr(hub.models.backends["ollama"], "is_external", lambda model: False, raising=False)
    monkeypatch.setattr(hub.models, "_asked", {})
    hub.note_worker(SCRIBE)
    assert hub.worker_status(SCRIBE)["why"] == ("The server of its model (ollama/a-local-model) does not answer: connection "
                                               "refused. Whoever looks after the server starts it.")
    hub.note_worker(SCRIBE, APART)  # with a model server of its own, which this one knows nothing of
    assert hub.worker_status(SCRIBE)["running"]


# ------------------------------------------------------------------------------------------------ what is written
def test_a_worker_seen_again_within_ten_seconds_is_not_written_again_unless_it_says_something_new(hub, at):
    assert hub.note_worker(SCRIBE, HERE, 30)
    at(9)
    assert not hub.note_worker(SCRIBE, HERE, 30)
    assert hub.db.agent_workers.get(SCRIBE)["seen_at"] == "2026-12-08T17:00:00Z"
    assert hub.note_worker(BILLING, HERE, 30)          # each agent has its own
    assert hub.note_worker(SCRIBE, APART, 30)          # another worker took over
    at(19)
    assert hub.note_worker(SCRIBE, APART, 30)
    assert hub.db.agent_workers.get(SCRIBE) == {"_id": SCRIBE, "agent": SCRIBE, "seen_at": "2026-12-08T17:00:19Z",
                                                "where": APART, "interval": 30.0}


@pytest.mark.parametrize("said, kept", [(None, 30.0), ("often", 30.0), (float("nan"), 30.0), (-4, 0.0), (10 ** 9, 3600.0)])
def test_an_interval_that_cannot_be_right_never_makes_a_worker_run_for_ever(hub, at, said, kept):
    hub.note_worker(SCRIBE, APART, said)
    assert hub.db.agent_workers.get(SCRIBE)["interval"] == kept


def test_the_runner_says_so_at_the_start_of_a_round_and_before_each_item(hub, at):
    beats = []

    class Told(LocalClient):
        def alive(self):
            beats.append("alive")

        def inbox(self):
            beats.append("inbox")
            return [{"id": f"i{n}", "kind": "notice", "title": "A notice"} for n in (1, 2)]

        def context(self, iid):
            beats.append(iid)
            raise Refused("not for you")
    AgentRunner(Told(hub, SCRIBE), hub.models, quiet).work_once()
    assert beats[:3] == ["alive", "inbox", "alive"] and beats.count("alive") == 3


def test_a_hub_that_does_not_take_the_heartbeat_is_told_of_once_and_the_work_goes_on(hub, at):
    said = []

    class Older(LocalClient):
        def alive(self):
            raise Rejected("no such page")
    runner = AgentRunner(Older(hub, SCRIBE), hub.models, said.append)
    assert runner.work_once() == 1          # its draft
    runner.work_once()
    assert [s for s in said if "could not say" in s] == ["could not say that this worker is running: no such page"]


def test_one_pass_over_all_agents_speaks_for_every_agent_that_is_on(hub, at):
    hub.db.members.set(BILLING, {"status": "disabled"})
    run_all_local(hub, rounds=0, log=quiet, where=APART, interval=5)   # before any of them has its turn
    seen = {w["agent"]: (w["where"], w["interval"]) for w in hub.db.agent_workers.find({})}
    on = {m["id"] for m in hub.members("agent") if m["status"] == "active"}
    assert SCRIBE in on and seen == dict.fromkeys(on, (APART, 5.0))


def test_while_one_item_keeps_the_model_the_heartbeat_goes_on(hub, at):
    twice, beats = threading.Event(), []

    def say():
        beats.append(1)
        if len(beats) == 2:
            twice.set()
    with Beating(say, every=0.001) as beating:
        assert twice.wait(60)                # the work: nothing in it speaks for the worker
    assert not beating.thread.is_alive()     # and it ends with the work
    assert Beating(say).every < 90           # within what a worker may go unseen


def test_the_loops_say_where_they_run_and_how_often_they_look(hub, at, monkeypatch):
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)
    cli.cmd_agents_run(SimpleNamespace(url=None, agent=None, once=True, interval=7.0))
    assert {(w["where"], w["interval"]) for w in hub.db.agent_workers.find({})} == {(APART, 7.0)}
    hub.db.agent_workers.delete({})
    cli.cmd_agents_run(SimpleNamespace(url=None, agent=SCRIBE, once=True, interval=8.0))
    assert [(w["agent"], w["where"], w["interval"]) for w in hub.db.agent_workers.find({})] == [(SCRIBE, APART, 8.0)]


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")   # how this test ends the loop
def test_the_server_s_own_loop_says_how_often_it_looks(hub, monkeypatch):
    told = []

    def one_round(h, *, interval, where=HERE, **kw):
        told.append((where, interval))
        raise SystemExit   # which ends the loop's thread
    monkeypatch.setattr("nova.agents.runner.run_all_local", one_round)
    hub.wake_agents()
    loop = cli.start_agent_loop(hub, 45.0)
    loop.join(60)
    assert not loop.is_alive() and told == [(HERE, 45.0)]


# ------------------------------------------------------------------------------------------------ from elsewhere
def test_a_worker_elsewhere_speaks_for_the_agent_whose_token_it_has_and_no_other(hub, at):
    client = Direct(hub, hub.issue_token(M(hub, "amara"), SCRIBE, "test"), interval=5.0)
    AgentRunner(client, hub.models, quiet).work_once()
    assert hub.db.agent_workers.get(SCRIBE) == {"_id": SCRIBE, "agent": SCRIBE, "seen_at": "2026-12-08T17:00:00Z",
                                                "where": APART, "interval": 5.0}
    client._req("POST", "/api/me/alive", {"interval": 5, "id": BILLING, "agent": BILLING, "member": BILLING})
    assert [w["agent"] for w in hub.db.agent_workers.find({})] == [SCRIBE]


def test_a_person_s_token_has_no_worker_to_speak_for(hub, at):
    with pytest.raises(Refused, match="only an agent"):
        Direct(hub, hub.issue_token(M(hub, "amara"), "amara", "test")).alive()
    assert not hub.db.agent_workers.exists({})


def test_what_was_seen_here_does_not_travel_with_the_organization(hub, at, tmp_path):
    hub.note_worker(SCRIBE)
    manifest = seedmod._write(hub.db, tmp_path / "seed", False)
    assert not manifest["collections"].get("agent_workers") and manifest["collections"]["members"]
    assert isinstance(hub.db, Database) and hub.db.agent_workers.get(SCRIBE)  # here it stays
