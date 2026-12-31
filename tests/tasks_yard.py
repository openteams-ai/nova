"""The neutral boatyard (``tests/packs/neutral``) with the module ``tasks`` in it, for that module's tests. Everybody at the yard works
in its spaces; Una and Finn lead it and are its policy owners, Bo is a shipwright, Mel works in the dock office. All invented."""
import json
import shutil

from conftest import M, private, snapshot_hub
from gates_yard import as_written, write
from nova import approved, specifications
from nova import pack as packmod
from test_core_is_neutral import NEUTRAL

EVERY = {a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")}



def a_yard(tmp_path_factory, monkeypatch, *, edit=None, key="tasks-yard"):
    """The yard, installed; ``edit`` changes its pack.json first (then with a ``key`` of its own)."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    top = tmp_path_factory.getbasetemp() / key
    path = top / "yard"
    if not path.exists():
        shutil.copytree(NEUTRAL, path)
        shutil.rmtree(path / "views")
        doc = json.loads((path / "pack.json").read_text())
        doc.pop("portal")
        doc["requires"] = ["tasks"]
        doc["access"]["schemes"].update(spaces=dict(EVERY), tasks=dict(EVERY))
        if edit:
            edit(doc)
        write(path / "pack.json", doc)
        shutil.copytree(packmod.MODULES_DIR / "tasks", top / "tasks", ignore=shutil.ignore_patterns("__pycache__"))
    return snapshot_hub(as_written(key, top), str(path), lambda h: h.install(str(path)) and None)   # (the module as it is now, in the name)


def space(hub, name="Website", who="mel", people=(), **says) -> str:
    """A space, private to these people when there are any."""
    usual = {'workflow_specification': {"reference": f"{specifications.WORKFLOWS}/standard"}}   # (named: there may be several, ``reviewed``)
    says = {**hub.space_defaults('Space'), **(usual if 'record_specification' not in says else {}), 'name': name, **says}
    if 'record_specification' in says:   # a space names the permission specification written for it (#785)
        from specs import written_for   # (here: ``specs`` imports tests that import this)
        says['permission_specification'] = {"reference": written_for(hub, says.pop('record_specification'))}
    made = f"Space/{hub.create_record(M(hub, who), 'Space', says)['id']}"
    return private(hub, made, people) if people else made


def reviewed(hub, name="Website", workflow="tasks-review", types=("Task",), **says) -> str:
    """A space whose tasks someone else approves: a workflow specification of the yard's says so (of each of ``types``)."""
    kind = specifications.WORKFLOWS
    rows = [{"type": t, "workflow": workflow} for t in types]
    written = {"name": f"With {workflow}", "record_specification": {"reference": f"{specifications.RECORDS}/standard"}, "workflows": rows}
    spec = f"{kind}/{hub.create_record(M(hub, 'finn'), kind, written)['id']}"
    hub.move_record(M(hub, "finn"), spec, approved.REVIEW)
    hub.approve_record(M(hub, "una"), spec, approved.IN_FORCE)
    return space(hub, name, workflow_specification={"reference": spec}, **says)


def task(hub, place, title="Fit the cleats", who="bo", **says) -> str:
    return f"Task/{hub.create_record(M(hub, who), 'Task', {'title': title, 'owned_by': {'reference': place}, **says})['id']}"


def stored(hub, ref) -> dict:
    return hub.records.read(*ref.split("/", 1))


def status(hub, ref) -> str:
    return stored(hub, ref)["status"]


def has(hub, ref) -> str:
    return stored(hub, ref)["meta"]["assignee"]


def work(hub, ref) -> dict:
    """The one piece of work open on the task."""
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    (item,) = hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]}})
    return item


def go(hub, who, ref, *ways, comment="") -> None:
    """``who`` takes each way out in turn, as the buttons of the task's page do."""
    for way in ways:
        item = work(hub, ref)
        if item["kind"] == "gate":
            hub.engine.decide(M(hub, who), item["id"], way, comment)
        else:
            hub.engine.complete(M(hub, who), item["id"], {"outcome": way})
