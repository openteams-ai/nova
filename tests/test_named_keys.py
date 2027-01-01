"""A workflow that names a key of a step's answer that the step never gives is refused when it is proposed (``nova/named_keys.py``).
The organization and the module are test_own_version.py's."""
import copy

import pytest

from nova import remarks, workflows as wfmod
from test_module_actions import hub  # noqa: F401 - hub is a fixture
from test_module_kept import mods  # noqa: F401 - mods is a fixture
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
                                  "{{say.anything}} {{record.name}} {{run.anything}}"])
def test_what_is_declared_what_nova_adds_and_what_nothing_declares_are_left(tmp_path, mods, body):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    assert "is named, but" not in said(hub, workflow(body))


def test_a_module_s_action_that_declares_nothing_is_left_alone(tmp_path, mods):  # noqa: F811
    code = GREET + TABLES.split("ACTION_OUTPUT")[0]
    hub = python_module(tmp_path, mods, code=code, flow=waiting())
    assert "is named, but" not in said(hub, workflow("Said {{greet.sayd}}"))


def test_a_task_that_asks_nothing_by_name_is_left_alone(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    flow = remarks.raw(workflow("Seen {{look.anything}}"))
    del flow["state"][0]["work"][0]["fields"]
    assert "is named, but" not in said(hub, remarks.dumps(flow))
