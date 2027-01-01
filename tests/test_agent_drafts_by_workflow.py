"""A workflow says whether an agent may be asked to write beside whoever has its records, and in which states (#783,
``agent_drafts``), as a record type said it before. In the yard of ``tasks_yard.py``, whose agent is let open its tasks."""
import json
import shutil

import pytest

from conftest import M
from nova import pack as packmod, remarks, state_moves
from nova.hub import Denied, Invalid
from tasks_yard import a_yard, go, space, task
from test_agent_drafts import AGENT, hub, ref  # noqa: F401 - fixtures

WORKFLOWS = ("tasks-simple", "tasks-review")


def version_of(hub, **says) -> int:
    doc = remarks.loads(hub.workflow("tasks-simple")[1]["source"])
    return hub.propose_workflow(M(hub, "finn"), json.dumps({**doc, **says}), "a change")["version"]


def approve(hub, **says):
    v = version_of(hub, **says)
    if hub.db.workflow_versions.find_one({"workflow_id": "tasks-simple", "version": v}).get("asks_records"):
        state_moves.say_for_version(hub, M(hub, "finn"), "tasks-simple", v, False, {})   # (the records stay as they are)
    hub.approve_workflow(M(hub, "una"), "tasks-simple", v)


def asked(hub, ref) -> str:
    """What Bo, who has the task, is told on asking the agent for a draft; "" when it is asked."""
    try:
        hub.ask_agent(M(hub, "bo"), ref, AGENT)
    except Denied as exc:
        return str(exc)
    return ""


def told(hub, **says) -> list[str]:
    return [x for x in hub.agent_impact("tasks-simple", version_of(hub, **says)) if "draft" in x]


def test_only_in_the_states_it_names_and_an_agent_already_asked_is_taken_off_in_any(hub, ref):
    assert told(hub, agent_drafts={"states": ["to-do"]}) == [
        "Whoever may say who has one of the tasks may ask an agent to write a draft of it, while one is To do."]
    approve(hub, agent_drafts={"states": ["to-do"]})
    assert asked(hub, ref) == ""
    go(hub, "bo", ref, "begin")
    assert "no agent is asked to write for one that is in progress" in asked(hub, ref)
    hub.drop_agent(M(hub, "bo"), ref)
    assert hub.records.read(*ref.split("/", 1))["meta"].get("agent") is None


def test_a_version_may_take_it_away_and_the_approver_reads_that(hub, ref):
    assert told(hub, agent_drafts=False) == ["Nobody asks an agent to write a draft of tasks any more."]
    approve(hub, agent_drafts=False)
    assert "no agent is asked to write for tasks" in asked(hub, ref)


def test_what_it_says_is_checked(hub):
    for said, why in (({"states": ["elsewhere"]}, "there is no state 'elsewhere'"), ("yes", "true, false, or")):
        with pytest.raises(Invalid) as refused:
            version_of(hub, agent_drafts=said)
        assert why in " ".join(refused.value.problems)


def keyed_yard(tmp_path_factory, monkeypatch):
    """The yard as it was when the Task type said ``agent_drafts`` and its workflows said nothing; and the modules of now."""
    now = packmod.MODULES_DIR
    modules = tmp_path_factory.mktemp("modules")
    shutil.copytree(now / "tasks", modules / "tasks", ignore=shutil.ignore_patterns("__pycache__"))
    task_type = modules / "tasks" / "types" / "Task.json"
    task_type.write_text(json.dumps({**remarks.loads(task_type.read_text()), "agent_drafts": True}))
    for wid in WORKFLOWS:
        path = modules / "tasks" / "workflows" / f"{wid}.json"
        path.write_text(json.dumps({k: v for k, v in remarks.loads(path.read_text()).items() if k != "agent_drafts"}))
    said = json.loads((modules / "tasks" / "module.json").read_text())
    said["module"]["version"] = str(int(said["module"]["version"]) - 1)
    (modules / "tasks" / "module.json").write_text(json.dumps(said))
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)

    def edit(doc):
        for scheme in ("spaces", "tasks"):
            doc["access"]["schemes"][scheme]["view"] = ["everyone", "shipwright"]
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-yard-keyed"), modules, now


def upgrade(hub, modules, now):
    shutil.rmtree(modules / "tasks")
    shutil.copytree(now / "tasks", modules / "tasks", ignore=shutil.ignore_patterns("__pycache__"))
    hub.approve_module_code(M(hub, "una"), "tasks")
    hub.upgrade_module(M(hub, "finn"), "tasks")
    assert "agent_drafts" not in hub.record_type("Task").doc or hub.record_type("Task").doc["agent_drafts"] is False


def test_an_organization_s_own_workflow_goes_on_with_it_until_a_version_says_something(tmp_path_factory, monkeypatch):
    hub, modules, now = keyed_yard(tmp_path_factory, monkeypatch)
    approve(hub, title="Ours")
    one = task(hub, space(hub))
    assert asked(hub, one) == ""
    upgrade(hub, modules, now)
    assert hub.workflow("tasks-simple")[0].agent_drafts is None
    assert asked(hub, one) == ""
    assert told(hub, agent_drafts=True) == []   # nothing changes for anybody
    approve(hub, agent_drafts=False)
    assert "no agent is asked to write for tasks" in asked(hub, one)


def test_what_an_organization_took_out_of_the_type_no_workflow_gives_back(tmp_path_factory, monkeypatch):
    hub, modules, now = keyed_yard(tmp_path_factory, monkeypatch)
    doc = remarks.loads(hub.db.type_versions.find_one({"type_id": "Task", "status": "active"})["source"])
    doc.pop("agent_drafts")
    proposed = hub.propose("type", M(hub, "finn"), json.dumps(doc), "no drafts here")
    hub.approve(M(hub, "una"), "type", "Task", proposed["version"])
    one = task(hub, space(hub))
    assert "no agent is asked to write for tasks" in asked(hub, one)
    upgrade(hub, modules, now)
    assert "no agent is asked to write for tasks" in asked(hub, one)


def test_an_organization_that_took_it_out_says_it_again_in_a_workflow_of_its_own(tmp_path_factory, monkeypatch):
    hub, modules, now = keyed_yard(tmp_path_factory, monkeypatch)
    doc = remarks.loads(hub.db.type_versions.find_one({"type_id": "Task", "status": "active"})["source"])
    doc.pop("agent_drafts")
    proposed = hub.propose("type", M(hub, "finn"), json.dumps(doc), "no drafts here")
    hub.approve(M(hub, "una"), "type", "Task", proposed["version"])
    one = task(hub, space(hub))
    upgrade(hub, modules, now)
    assert "no agent is asked to write for tasks" in asked(hub, one)
    assert told(hub, agent_drafts=True, title="Ours") == ["Whoever may say who has one of the tasks may ask an agent to write a draft of it."]
    approve(hub, agent_drafts=True, title="Ours")
    assert asked(hub, one) == ""
