"""The task's record type lists no state: the workflow a task follows says them all, and the moves made by hand (#768). An organization
from before has the same states, the same ways on for the same people, and reads no more. In the neutral boatyard (``tasks_yard``)."""
import json
import shutil
from pathlib import Path
from urllib.parse import parse_qsl

import pytest

from conftest import M, set_access, snapshot_hub
from gates_yard import as_written, write
from nova import export, listing, mcp, state_moves, views
from nova.hub import MoveAsks
from nova import pack as packmod
from nova import restrictions, specifications, store
from nova.workflows import DefinitionError
from states_let_go import refused, stored_states, table
from tasks_yard import EVERY, go, reviewed, space, task
from test_core_is_neutral import NEUTRAL
from test_module_added_pages import _get

BEFORE = Path(__file__).parent / "data" / "tasks_before"
NOW = packmod.MODULES_DIR / "tasks"
STATES = ("to-do", "in-progress", "in-review", "done", "wont-do")
PEOPLE = ("bo", "mel", "una", "finn", "yard-agent")


def module_files(to: Path, source: Path) -> None:
    for f in source.rglob("*.json"):
        shutil.copy(f, to / f.relative_to(source))


def the_yard(tmp_path, monkeypatch, *, old: bool):
    """The yard with the module as it was before the type let go of its states, or as it is now."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")   # (this copy is the one installed, not the shipped one)
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    shutil.rmtree(path / "views")
    doc = json.loads((path / "pack.json").read_text())
    doc.pop("portal")
    doc["requires"] = ["tasks"]
    doc["access"]["schemes"].update(spaces=dict(EVERY), tasks=dict(EVERY))
    write(path / "pack.json", doc)
    shutil.copytree(NOW, tmp_path / "modules" / "tasks", ignore=shutil.ignore_patterns("__pycache__"))
    if old:
        module_files(tmp_path / "modules" / "tasks", BEFORE)
    hub = snapshot_hub(as_written(f"tasks-let-go-{old}", tmp_path), str(path), lambda h: h.install(str(path)) and None)
    shipped = json.loads((NOW / "module.json").read_text())["module"]["version"]
    assert hub.module_version("tasks") == ("9" if old else shipped)
    assert bool(hub.record_type("Task").states_by) != old   # (old: the type says its states itself)
    return hub


def upgrade(hub, tmp_path) -> None:
    module_files(tmp_path / "modules" / "tasks", NOW)
    hub.approve_module_code(M(hub, "una"), "tasks")
    hub.upgrade_module(M(hub, "finn"), "tasks")


def in_each_state(hub, where, approve: bool) -> list:
    """A task of the space in each state its workflow takes a task to."""
    out = [task(hub, where, "Waiting")]
    going = task(hub, where, "Going")
    go(hub, "bo", going, "begin")
    dropped = task(hub, where, "Dropped")
    go(hub, "bo", dropped, "drop")
    done = task(hub, where, "Done")
    if approve:
        looked = task(hub, where, "Looked at")
        go(hub, "bo", looked, "begin", "send")
        go(hub, "bo", done, "begin", "send")
        go(hub, "mel", done, "approve")
        out.append(looked)
    else:
        go(hub, "bo", done, "begin", "finish")
    return [*out, going, dropped, done]


def own_workflow(hub, wid: str, **says) -> None:
    """A workflow of the yard's own about tasks, written as one was before: the type said the moves by hand."""
    doc = {**json.loads((BEFORE / "workflows" / "tasks-simple.json").read_text()), "id": wid, **says}
    version = hub.propose_workflow(M(hub, "finn"), json.dumps(doc))["version"]
    row = hub.db.workflow_versions.get(f"{doc['id']}@{version}")
    if row and row["status"] == "proposed" and state_moves.of_version(hub, doc["id"], hub.workflow_of(row)[0]):
        state_moves.say_for_version(hub, M(hub, "finn"), doc["id"], version, False, {})
    hub.approve_workflow(M(hub, "una"), doc["id"], version)


def moves(hub, refs) -> dict:
    return {(ref, who): refused(hub, who, ref, STATES) for ref in refs for who in PEOPLE}


@pytest.mark.parametrize("kept", [False, True], ids=["as-shipped", "with-workflows-of-its-own"])
def test_an_organization_from_before_has_the_same_states_and_the_same_ways_for_the_same_people(tmp_path, monkeypatch, kept):
    hub = the_yard(tmp_path, monkeypatch, old=True)
    if kept:   # one of Nova's that the yard changed and keeps, and one it wrote
        own_workflow(hub, "tasks-simple", title="A yard job")
        own_workflow(hub, "yard-errand", title="Another yard job")
        set_access(hub, "yard-errand", start=["everyone"], exits={"drop": ["everyone"]}, by="finn", approved_by="una")
    refs = in_each_state(hub, space(hub), approve=False) + in_each_state(hub, reviewed(hub, "Slip"), approve=True)
    if kept:
        refs += in_each_state(hub, reviewed(hub, "Loft", workflow="yard-errand"), approve=False)
    was = table(hub, refs, PEOPLE), moves(hub, refs), stored_states(hub, refs)

    upgrade(hub, tmp_path)

    assert hub.module_version("tasks") != "9"
    now = hub.record_type("Task")
    assert (now.written is None) == kept   # kept: the yard's own tasks-simple lists no way, so its tasks move as they did
    assert not any(f["name"] == "status" and not f.get("of_workflow") for f in (now.written or now).fields) or kept
    assert table(hub, refs, PEOPLE) == was[0]
    assert moves(hub, refs) == was[1]
    assert stored_states(hub, refs) == was[2]


def test_what_is_opened_again_is_the_workflow_s_to_say(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=False)
    simple, review = in_each_state(hub, space(hub), approve=False), in_each_state(hub, reviewed(hub, "Slip"), approve=True)
    assert "lifecycle" not in json.loads((NOW / "types" / "Task.json").read_text())
    for refs in (simple, review):
        done, dropped = refs[-1], refs[-2]
        assert hub.db.runs.count({"record": done, "status": "running"}) == 0   # nothing under way, and still opened again
        hub.move_record(M(hub, "bo"), done, "in-progress", comment="Not yet")
        hub.move_record(M(hub, "bo"), dropped, "to-do", comment="Wanted after all")
        assert stored_states(hub, [done, dropped]) == {done: "in-progress", dropped: "to-do"}
    assert stored_states(hub, review)[review[1]] == "in-review"
    assert [t["why"] for t in _ways(hub, "bo", review[1]) if t["t"]["to"] == "done"]


def _ways(hub, who, ref):
    rec = hub.records.read(*ref.split("/", 1))
    return hub.move_options(M(hub, who), hub.type_for(hub.record_type("Task"), rec), ref, rec)


def test_a_workflow_written_after_has_only_the_ways_it_says(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=True)
    upgrade(hub, tmp_path)
    own_workflow(hub, "yard-errand", title="A yard job")   # nothing in it opens a task again
    set_access(hub, "yard-errand", start=["everyone"], exits={"drop": ["everyone"]}, by="finn", approved_by="una")
    done = in_each_state(hub, reviewed(hub, "Loft", workflow="yard-errand"), approve=False)[-1]
    assert _ways(hub, "bo", done) == []


def test_a_field_an_edge_stamps_has_to_be_there(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=False)
    doc = json.loads((NOW / "workflows" / "tasks-simple.json").read_text())
    next(e for e in doc["edge"] if e["id"] == "finish")["stamp"] = ["no_such"]
    with pytest.raises(DefinitionError) as wrong:
        hub.check_workflow(json.dumps(doc))
    assert any("no field 'no_such'" in p for p in wrong.value.problems), wrong.value.problems


def test_a_list_of_200_tasks_reads_no_more_than_before(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=True)
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))
    where = space(hub)
    for n in range(200):
        task(hub, where, f"Job {n}")

    def reads() -> int:
        _get(hub, "bo", "/records/Task")
        asked = []
        with monkeypatch.context() as m:
            for name in ("find", "find_one", "get", "count", "aggregate"):
                real = getattr(store.Collection, name)
                m.setattr(store.Collection, name, (lambda real: lambda self, *a, **k: (asked.append(self.name), real(self, *a, **k))[1])(real))
            _get(hub, "bo", "/records/Task")
        return len(asked)

    before = reads()
    upgrade(hub, tmp_path)
    after = reads()
    print(f"reads for a list of 200 tasks: {before} before, {after} after")
    assert after <= before, (before, after)


def test_an_own_workflow_edited_after_the_upgrade_keeps_its_states_and_ways(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=True)
    own_workflow(hub, "yard-errand", title="A yard job")
    set_access(hub, "yard-errand", start=["everyone"], exits={"drop": ["everyone"]}, by="finn", approved_by="una")
    refs = in_each_state(hub, reviewed(hub, "Loft", workflow="yard-errand"), approve=False)
    was = table(hub, refs, PEOPLE), moves(hub, refs), stored_states(hub, refs)
    upgrade(hub, tmp_path)
    own_workflow(hub, "yard-errand", title="A yard job, said again")   # written and approved after: still the older kind
    assert (table(hub, refs, PEOPLE), moves(hub, refs), stored_states(hub, refs)) == was
    fresh = in_each_state(hub, reviewed(hub, "Barn", workflow="yard-errand"), approve=False)
    assert list(stored_states(hub, fresh).values()) == list(was[2].values())


def test_with_the_older_type_unreadable_nobody_gains_a_way(tmp_path, monkeypatch):
    """The older version of the type is where an organization's own workflow's states are read from; one that is not as it was
    approved is left out (#768). Tasks under the module's workflow are read and moved as before; under the organization's own, they
    open with no more ways than before, without the ones only that version said, and what is stored is left alone."""
    hub = the_yard(tmp_path, monkeypatch, old=True)
    own_workflow(hub, "yard-errand", title="A yard job")
    set_access(hub, "yard-errand", start=["everyone"], exits={"drop": ["everyone"]}, by="finn", approved_by="una")
    plain = in_each_state(hub, space(hub, "Barn"), approve=False)
    own = in_each_state(hub, reviewed(hub, "Loft", workflow="yard-errand"), approve=False)
    could, was = moves(hub, plain + own), stored_states(hub, plain + own)
    upgrade(hub, tmp_path)
    row = hub.db.type_versions.find_one({"type_id": "Task", "version": 1})
    hub.db.type_versions.set(row["_id"], {"source": row["source"] + " "})   # changed under its seal
    hub._defs_reset()
    assert hub._former_states("Task") is None
    assert stored_states(hub, plain + own) == was
    now = moves(hub, plain + own)   # (each the states that may not be written: more of them is fewer ways)
    assert all(now[k] == could[k] for k in now if k[0] in plain), (could, now)
    assert all(now[k] >= could[k] for k in now if k[0] in own), (could, now)
    assert any(now[k] > could[k] for k in now if k[0] in own), (could, now)   # what that version said is not lent
    assert stored_states(hub, plain + own) == was


def test_what_the_type_was_is_read_without_asking_for_every_type(tmp_path, monkeypatch):
    """An older version is read as any stored one is. Checked as a new text would be, it would ask for all the types, itself among them,
    and so on until Python gives up."""
    hub = the_yard(tmp_path, monkeypatch, old=True)
    own_workflow(hub, "tasks-task")   # a workflow of the yard's own: what the type was is asked for
    upgrade(hub, tmp_path)
    asked = []
    real = type(hub).check_type
    monkeypatch.setattr(type(hub), "check_type", lambda self, rt: asked.append(rt.id) or real(self, rt))
    hub._defs_reset()
    assert hub.record_types()["Task"].lifecycle["states"] and hub._former_states("Task")[0].lifecycle and asked == []


def own_views_read(hub, ids) -> dict:
    """What each of the yard's own views, and its saved filters, show: the words of each group, and the records."""
    out = {}
    for vid in ids:
        (d,) = views.compute(hub, M(hub, "una"), hub.view(vid))
        words = d.get("stage_words") or {}
        out[vid] = ([(words.get(k, k).lower().replace(" ", "-").replace("'", ""), len(v)) for k, v in (d.get("groups") or {}).items()],
                    sorted(r["title"] for r in d.get("rows") or []), d.get("total"))
    task_type = hub.record_type("Task")
    for row in listing.saved(hub, "una"):
        lst = listing.parse(hub, M(hub, "una"), task_type, dict(parse_qsl(row["query"])))
        out[row["name"]] = (sorted(r["title"] for r in hub.search_records(M(hub, "una"), "Task", match=lst.match, order=lst.order, limit=None)),
                            lst.problems)
    return out


def test_the_yard_s_own_views_and_filters_show_the_same_tasks_in_the_same_groups(tmp_path, monkeypatch):
    hub = the_yard(tmp_path, monkeypatch, old=True)
    in_each_state(hub, space(hub), approve=False)
    reviewing = in_each_state(hub, reviewed(hub, "Slip"), approve=True)
    widgets = {"board": {"kind": "board", "group_by": "status"}, "chart": {"kind": "chart", "group_by": "status"},
               "done": {"kind": "table", "columns": ["title"], "where": "record.status == 'done'"},
               "left": {"kind": "count", "where": "record.status in ['in-progress', 'in-review']"}}
    for name, w in widgets.items():
        hub.save_view(M(hub, "una"), json.dumps({"id": f"own-{name}", "title": name, "widget": [{"source": "records", "type": "Task", **w}]}))
    listing.save(hub, M(hub, "una"), "Finished", "Task", {"f.status": "done"})
    ids = [f"own-{n}" for n in widgets]
    was = own_views_read(hub, ids)
    shown = views.list_states(hub, hub.record_type("Task"), M(hub, "una"))

    upgrade(hub, tmp_path)

    assert own_views_read(hub, ids) == was
    now = hub.record_type("Task")
    assert views.list_states(hub, now, M(hub, "una")) == shown
    looked = next(r for r in reviewing if hub.records.read(*r.split("/", 1))["status"] == "in-review")
    rec = hub.records.read(*looked.split("/", 1))
    assert export._state_of(hub, now, rec) == mcp._summary(hub, now, rec)["state"] == "in-review"


def test_after_the_upgrade_work_under_way_still_moves_between_the_two_workflows_and_not_to_a_new_state(tmp_path, monkeypatch):
    """The states the type listed are still shared, so a move goes by them with nothing to say (``state_keys.known_by_id``); a workflow
    with a state the type never listed shares none, and whoever moves says where the work goes."""
    hub = the_yard(tmp_path, monkeypatch, old=True)
    upgrade(hub, tmp_path)
    text = (NOW / "workflows" / "tasks-review.json").read_text()
    version = hub.propose_workflow(M(hub, "finn"), json.dumps({**json.loads(text.replace('"in-review"', '"checking"')),
                                                              "id": "tasks-checked", "title": "Checked"}))["version"]
    hub.approve_workflow(M(hub, "una"), "tasks-checked", version)
    sign = task(hub, space(hub), "Paint the sign")
    go(hub, "bo", sign, "begin")
    with pytest.raises(MoveAsks) as asks:
        hub.place(M(hub, "mel"), sign, reviewed(hub, "Barn", workflow="tasks-checked"))
    assert [x["key"] for x in asks.value.ask["states"]] == ["Task|tasks-simple|in-progress"]
    slip = reviewed(hub, "Slip")
    with pytest.raises(MoveAsks) as asks:
        hub.place(M(hub, "mel"), sign, slip)
    assert not asks.value.ask["states"]
    hub.place(M(hub, "mel"), sign, slip, agreed=asks.value.ask["mark"])
    go(hub, "bo", sign, "send")
    assert stored_states(hub, [sign]) == {sign: "in-review"}
