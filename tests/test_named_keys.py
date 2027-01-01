"""A workflow that names a key of a step's answer that the step never gives is refused when it is proposed (``nova/named_keys.py``).
The organization and the module are test_own_version.py's."""
import copy
import json
from datetime import timedelta

import pytest

from conftest import M, set_access
from nova import named_keys, remarks, workflows as wfmod
from test_module_kept import mods  # noqa: F401 - mods is a fixture
from test_own_action_withheld import a_visit
from test_own_actions import in_force
from test_own_version import GREET, TABLES, python_module, waiting


def workflow(body="", when=""):
    flow = copy.deepcopy(waiting())
    say = {"id": "say", "title": "Say it", "action": "record.comment", "params": {"by": "x", "body": body or "said"}}
    flow["edge"][0].setdefault("do", []).append({**say, **({"when": when} if when else {})})
    return remarks.dumps(flow)


def said(hub, source, **how) -> str:
    try:
        hub.check_workflow(source, **how)
    except wfmod.DefinitionError as exc:
        return " ".join(exc.problems)
    return ""


@pytest.mark.parametrize("source, named", [
    (workflow("Said {{greet.sayd}}"), "'greet.sayd' is named, but the step gives no 'sayd' (it gives said)"),
    (workflow(when='greet.sayd == "x"'), "gives no 'sayd'"),
    (workflow("Seen {{look.sen}}"), "gives no 'sen' (it gives seen)")])
def test_a_key_the_step_does_not_give_is_refused_when_proposed(tmp_path, mods, source, named):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    assert named in said(hub, source)
    assert "gives no" not in said(hub, source, approving=True)   # (a text proposed or in force before is not refused for it)


@pytest.mark.parametrize("body", ["{{greet.said}} {{greet.said.more}}", "{{greet.summary}} {{look.seen}} {{look.by_name}}",
                                  "{{look.kept}} {{look.shown}} {{look.opened}}",
                                  "{{say.anything}} {{record.name}} {{run.anything}}"])
def test_what_is_declared_what_nova_adds_and_what_nothing_declares_are_left(tmp_path, mods, body):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    assert "is named, but" not in said(hub, workflow(body))


def test_a_module_s_action_that_declares_nothing_is_left_alone(tmp_path, mods):  # noqa: F811
    code = GREET + TABLES.split("ACTION_OUTPUT")[0]
    hub = python_module(tmp_path, mods, code=code, flow=waiting())
    assert "is named, but" not in said(hub, workflow("Said {{greet.sayd}}"))


def test_a_refusal_says_that_the_version_in_force_names_it_too(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    with monkeypatch.context() as before:
        before.setattr(named_keys, "problems", lambda *args: [])   # (as a version put in force before Nova judged this)
        source = workflow("Said {{greet.sayd}}")
        hub.approve_workflow(M(hub, "kai"), "pump-greet", hub.propose_workflow(M(hub, "lee"), source, "x")["version"])
    assert "the version in force names it too" in said(hub, workflow("Said {{greet.sayd}} again"))
    assert "in force names it" not in said(hub, workflow("Said {{greet.seyd}}"))


def test_a_task_that_asks_nothing_by_name_is_left_alone(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    flow = remarks.raw(workflow("Seen {{look.anything}}"))
    del flow["state"][0]["work"][0]["fields"]
    assert "is named, but" not in said(hub, remarks.dumps(flow))


def boom(engine, run, step, params, actor):
    raise ValueError("no")


def test_what_nova_puts_in_an_answer_is_in_the_list(hub):
    hub.pack.actions["test.fail"] = boom
    hub.pack.actions["test.say"] = lambda engine, run, step, params, actor: {"said": "x"}
    in_force(hub, json.dumps({"id": "own-keys", "title": "Keys", "record": "Visit", "trigger": {}, "start": {"to": "looking"},
        "state": [
          {"id": "looking", "label": "Looking", "work": [
              {"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "found", "type": "text"}]},
              {"id": "all", "title": "Each", "kind": "task", "for_each": "{{input.people}}", "assign_to": "{{each}}", "fields": [{"name": "seen", "type": "text"}]}]},
          {"id": "checking", "label": "Checking", "work": [{"id": "check", "title": "Approve", "kind": "gate", "signer": "person", "meaning": "I approve", "unsigned": ["return"], "say_why": ["return"]}]},
          {"id": "waiting", "label": "Waiting", "work": [{"id": "soon", "title": "Soon", "kind": "wait", "until": "1 == 2", "timeout": "1d"},
                                                          {"id": "met", "title": "Met", "kind": "wait", "until": "1 == 1"}, {"id": "later", "title": "Later", "kind": "wait", "for": "1d"}]},

          {"id": "done", "label": "Done", "terminal": True}],
        "input": [{"name": "people", "type": "member", "many": True}],
        "edge": [{"id": "go", "from": "looking", "to": "checking", "label": "Go", "do": [{"id": "say", "title": "Say", "action": "test.say"}, {"id": "bad", "title": "Bad", "action": "test.fail", "on_fail": "checking"}]},
                 {"id": "approve", "from": "checking", "to": "waiting", "label": "Approve"},
                 {"id": "return", "from": "checking", "to": "looking", "label": "Return"},
                 {"id": "end", "from": "waiting", "to": "done", "label": "End"}
                 ]}))
    set_access(hub, "own-keys", start=["workshop-front-desk"], exits={k: ["workshop-front-desk"] for k in ("go", "approve", "return", "end")})
    seen = {}
    def note():
        run_ = hub.engine.run(run["id"])
        for k, v in run_["ctx"].items():
            if k not in ("run", "input", "record") and isinstance(v, dict):
                seen.setdefault(k, set()).update(v)
    run = hub.engine.start(M(hub, "jo"), "own-keys", record=a_visit(hub), inputs={"people": ["jo"]})
    def open_():
        return {i["step_id"]: i for i in hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})}
    for sid, it in open_().items():
        if sid == "look":
            hub.engine.complete(M(hub, "jo"), it["id"], {"found": "a"})
    note()
    for sid, it in open_().items():
        hub.engine.complete(M(hub, "jo"), it["id"], {"seen": "b"})
    note()
    def decide(outcome, why):
        hub.engine.decide(M(hub, "jo"), open_()["check"]["id"], outcome, why)
        note()
    decide("return", "not yet")
    for sid, it in open_().items():
        if sid in ("look", "all"):
            hub.engine.complete(M(hub, "jo"), it["id"], {"found": "a"} if sid == "look" else {"seen": "b"})
    note()
    for sid, it in open_().items():
        if sid not in ("check",) and it["kind"] == "task":
            hub.engine.complete(M(hub, "jo"), it["id"], {"seen": "b"})
    note()
    decide("approve", "")
    hub.engine.tick(hub.engine.now().replace(tzinfo=None) + timedelta(days=3))
    note()
    assert hub.engine.run(run["id"])["status"] == "completed"
    every = set().union(*seen.values())
    # (each kind of step was run: a task, one for each person, a decision signed and sent back, waits that met, timed out and woke)
    assert {"found", "each", "signature", "meaning", "comment", "ended_at", "timed_out", "woke_at"} <= every
    own = {"look": {"found"}, "say": {"said"}}
    assert {sid: extra for sid, keys in seen.items() if (extra := keys - own.get(sid, set()) - named_keys.ENGINE)} == {}
