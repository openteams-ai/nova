"""A module's action that makes a space takes the limit (``limits_from``) only of a space its own module ships with one, by the id it was made
under at the install: never by a name, never another part's. The module and the organization are test_shipped_private_spaces'."""
import json
import re

import pytest

from conftest import M, set_access
from nova import limits
from nova import pack as packmod
from nova.contract import CORE_CONTRACT
from test_shipped_private_spaces import CREW, ROOM, hub, limit_of, modules, quay  # noqa: F401 - fixtures too
from test_shipped_records import upgrade, write

NAMED = "Space/quay-room"


def action(modules, *, source=NAMED, named=(NAMED,), n="1"):
    quay(modules, n=n)
    doc = json.loads((modules / "quay" / "module.json").read_text())
    write(modules / "quay" / "module.json", {"module": {**doc["module"], "requires": ["yard"]}})
    write(modules / "quay" / "actions" / "open.json", {"id": "quay.open", "title": "Open a second room", "record": "Checklist", "reads": [],
                                                       "writes": {"create": ["Space"]}, "limits_from": list(named), "output": []})
    (modules / "quay" / "actions" / "open.py").write_text(
        "def run(input, nova):\n    return {'create': [{'type': 'Space', 'data': {'name': 'Second room'}, 'limits_from': %r}]}\n" % source)
    write(modules / "quay" / "workflows" / "quay-open.json", {
        "id": "quay-open", "title": "Open a room", "record": "Checklist", "trigger": {},
        "start": {"to": "making", "do": [{"id": "make", "title": "Make it", "action": "quay.open", "on_fail": "failed"}]},
        "state": [{"id": "making", "label": "Making", "work": [{"id": "look", "title": "Look", "kind": "task",
                                                                 "fields": [{"name": "found", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}],
        "edge": [{"id": "ok", "from": "making", "to": "done", "label": "Go on"}]})


def run(hub, who="lee"):
    if not hub.records.read("Checklist", "first"):
        hub.create_record(M(hub, "lee"), "Checklist", {"id": "first", "name": "First"})
        set_access(hub, "quay-open", start=["yard-lead", "yard-hand"], by="lee", approved_by="kai")
    started = hub.engine.start(M(hub, who), "quay-open", record="Checklist/first")
    return hub.engine.run(started["id"])["steps"]["make"]


def second(hub):
    return next((r for r in hub.records.search("Space", limit=None) if r["name"] == "Second room"), None)


def test_in_an_empty_organization_the_module_s_action_makes_a_second_space_with_the_same_limit(hub, modules):
    action(modules)
    assert not hub.records.search("Space", limit=None)
    upgrade(hub, "quay")
    st = run(hub)
    assert st["state"] == "done", st
    made = f"Space/{second(hub)['id']}"
    assert limit_of(hub, made)["groups"] == limit_of(hub)["groups"] == ["yard-lead", "quay-crew"] and limit_of(hub, made)["people"] == []
    assert hub.may(M(hub, "lee"), "view", made) and not hub.may(M(hub, "ada"), "view", made)


def test_whoever_installs_reads_that_the_action_copies_that_limit(hub, modules):
    action(modules)
    (said,) = hub.module_plan("quay")["code_says"]
    assert "a space it makes takes the limit of the space Tide room (Space/quay-room), which the module brings for yard-lead, quay-crew" in said


def test_a_renamed_space_is_still_the_one_and_another_of_its_old_name_does_not_stand_in(hub, modules):
    action(modules)
    upgrade(hub, "quay")
    hub.update_record(M(hub, "lee"), ROOM, {"name": "Flood room"})
    hub.create_record(M(hub, "lee"), "Space", {**hub.space_defaults("Space"), "name": "Tide room"})   # open to all
    assert run(hub)["state"] == "done"
    assert limit_of(hub, f"Space/{second(hub)['id']}")["groups"] == ["yard-lead", "quay-crew"]


@pytest.mark.parametrize("what, says", [("gone", "the quay module has put no space Space/quay-room here"),
                                        ("opened", "is open to everyone who may see spaces now")])
def test_one_gone_or_opened_to_all_fails_the_action_in_words(hub, modules, what, says):
    action(modules)
    upgrade(hub, "quay")
    if what == "gone":
        hub.delete_record(M(hub, "lee"), ROOM, "Not needed.")
    else:
        hub.take_limit_off(limits.NOVA, ROOM, limits.SEE, "Open to all now.")
    st = run(hub)
    assert st["state"] == "failed" and second(hub) is None, st
    assert re.search(says, str(st["error"])), st["error"]


def test_a_space_that_was_there_under_that_id_before_the_install_is_not_taken_for_the_module_s(hub, modules):
    hub.create_record(limits.NOVA, "Space", {**hub.space_defaults("Space"), "name": "Ours", "id": "quay-room"})
    hub.write_limit(limits.NOVA, ROOM, limits.SEE, ["lee"], [])
    action(modules)
    upgrade(hub, "quay")
    st = run(hub)
    assert st["state"] == "failed" and second(hub) is None and "has put no space" in str(st["error"]), st


def test_one_not_on_the_space_s_limit_makes_nothing(hub, modules):
    action(modules)
    upgrade(hub, "quay")
    st = run(hub, "ada")
    assert st["state"] == "failed" and second(hub) is None and "there is no space" in str(st["error"]), st


def test_it_takes_from_no_space_its_file_does_not_name(hub, modules):
    action(modules, named=())
    upgrade(hub, "quay")
    st = run(hub)
    assert st["state"] == "failed" and second(hub) is None and "does not name" in str(st["error"]), st


@pytest.mark.parametrize("named", ["Space/other-room", "Space/Tide room"])
def test_a_module_names_only_a_space_it_ships_with_a_limit(modules, named):
    action(modules, named=(named,))
    with pytest.raises(ValueError, match="names only a space the module ships with a limit"):
        packmod.load_module("quay")


def test_one_it_ships_without_a_limit_is_not_named_either(modules):
    action(modules)
    write(modules / "quay" / "records" / f"{ROOM}.json", {"name": "Tide room"})
    with pytest.raises(ValueError, match="with a limit"):
        packmod.load_module("quay")
