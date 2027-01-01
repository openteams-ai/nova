"""A space a module ships may say which groups it is limited to (``@limited_to`` in its file, ``nova/shipped.py``): private from its first
write, never touched again, and nothing of the organization's opened or changed. The yard and its files are test_shipped_records'."""
import json

import pytest

from conftest import M
from nova import limits
from nova import pack as packmod
from nova.contract import CORE_CONTRACT
from nova.hub import Hub, Invalid
from test_shipped_records import the, the_yard, upgrade, version, write

ROOM = "Space/quay-room"
CREW = {"id": "quay-crew", "name": "Quay crew", "description": "Works the quay."}


def quay(modules, *, n="1", limit=("yard-lead", "quay-crew"), name="Tide room", **more):
    write(modules / "quay" / "module.json", {"module": {"requires_core": CORE_CONTRACT, "id": "quay", "name": "Quay", "version": n,
                                                        "summary": "A quay.", "needs_groups": [CREW]}})
    write(modules / "quay" / "records" / f"{ROOM}.json", {"name": name, **({"@limited_to": list(limit)} if limit is not None else {}), **more})


@pytest.fixture
def modules(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", d := tmp_path / "modules")
    write(d / "yard" / "module.json", {"module": {"requires_core": CORE_CONTRACT, "id": "yard", "name": "Yard", "version": "1", "summary": "A yard."},
                                      "schemes": [{"id": "yard-data", "name": "Yard", "record_types": ["Checklist"]}]})
    write(d / "yard" / "types" / "Checklist.json", {"id": "Checklist", "key": "CHK", "label": "Checklist", "plural": "Checklists", "scheme": "yard-data",
                                                    "title": "{name}", "field": [{"name": "name", "type": "string"}]})
    return d


def yard_org(tmp_path, *extra, groups=()):
    """test_shipped_records' organization, which lets everyone work with spaces."""
    d = the_yard(tmp_path, *extra)
    doc = json.loads((d / "pack.json").read_text())
    doc["access"]["schemes"]["spaces"] = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
    write(d / "pack.json", {**doc, "groups": [*doc["groups"], *groups]})
    return d


@pytest.fixture
def hub(tmp_path, modules):
    d = yard_org(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    return h


def limit_of(hub, ref=ROOM):
    return (hub.row_of(ref) or {}).get("limits", {}).get(limits.SEE)


def test_it_is_private_from_its_first_write_and_only_its_groups_open_it(hub, modules, monkeypatch):
    quay(modules)
    seen = []
    told = hub.engine.on_record

    def watch(what, rt, rec, *a):   # what follows from the making, asked after the record is written
        if rec.get("id") == "quay-room" and what == "created":
            seen.append(limit_of(hub))
        return told(what, rt, rec, *a)
    monkeypatch.setattr(hub.engine, "on_record", watch)
    upgrade(hub, "quay")
    assert [s["groups"] for s in seen] == [["yard-lead", "quay-crew"]] and limit_of(hub)["people"] == []
    assert hub.may(M(hub, "lee"), "view", ROOM) and not hub.may(M(hub, "ada"), "view", ROOM)
    assert "@limited_to" not in the(hub, ROOM) and the(hub, ROOM)["name"] == "Tide room"


def test_whoever_installs_reads_which_space_and_who_will_open_it(hub, modules):
    quay(modules)
    plan = hub.module_plan("quay")["records"]
    assert plan == [f"{ROOM}: made private: only Yard lead (yard-lead), Quay crew (quay-crew) may open it"]


def test_a_later_version_never_touches_who_may_see_it(hub, modules):
    quay(modules)
    upgrade(hub, "quay")
    hub.write_limit(limits.NOVA, ROOM, limits.SEE, ["lee"], [])   # (the organization changes its space itself)
    quay(modules, n="2", limit=("yard-hand",), name="Tide room two")
    upgrade(hub, "quay")
    assert the(hub, ROOM)["name"] == "Tide room two"   # the new text is taken
    assert limit_of(hub)["people"] == ["lee"] and limit_of(hub)["groups"] == []


def test_a_limit_the_organization_took_off_stays_off(hub, modules):
    quay(modules)
    upgrade(hub, "quay")
    hub.take_limit_off(limits.NOVA, ROOM, limits.SEE, "Open to all now.")
    quay(modules, n="2", name="Tide room two")
    upgrade(hub, "quay")
    assert the(hub, ROOM)["name"] == "Tide room two" and limit_of(hub) is None


def test_a_group_that_is_not_there_is_refused_by_name_before_anything_is_written(hub, modules):
    quay(modules, limit=("yard-lead", "divers"))
    plan = hub.module_plan("quay")
    assert plan["records_refused"] == [f"{ROOM}: there is no group 'divers'"]
    with pytest.raises(Invalid) as refused:
        hub.approve_module_code(M(hub, "lee"), "quay")
    assert "divers" in " ".join([str(refused.value), *refused.value.problems])
    assert "quay" not in hub.installed_modules() and the(hub, ROOM) is None and "quay-crew" not in hub.role_ids()


def test_a_space_of_that_name_that_is_there_is_left_alone_and_said(hub, modules):
    mine = hub.create_record(limits.NOVA, "Space", {**hub.space_defaults("Space"), "name": "tide  Room"})
    quay(modules)
    assert hub.module_plan("quay")["records"] == [f"{ROOM}: not made: a space of that name is there already, and it is left alone"]
    out = upgrade(hub, "quay")
    assert the(hub, ROOM) is None and limit_of(hub, f"Space/{mine['id']}") is None
    why = "a space of that name is there already: it is left alone, and this one is not made"
    assert hub.shipped_waiting("quay") == [(ROOM, why)] and out["records_left_out"] == [f"{ROOM}: {why}"]


@pytest.mark.parametrize("limit, says", [
    (("everyone",), "does not take everyone"),
    (("member:ada",), "nobody is named one by one"),
    ([], "a list of groups by their ids"),
    ({"people": ["ada"]}, "a list of groups by their ids"),
])
def test_only_groups_are_said_never_people_and_never_everyone(modules, limit, says):
    quay(modules, limit=None)
    write(modules / "quay" / "records" / f"{ROOM}.json", {"name": "Tide room", "@limited_to": list(limit) if isinstance(limit, tuple) else limit})
    with pytest.raises(ValueError, match=says):
        packmod.load_module("quay")


def test_a_part_that_only_adds_to_a_record_says_nothing_of_who_sees_it(modules):
    quay(modules)
    write(modules / "quay" / "extends" / "records" / f"{ROOM}.json", {"@limited_to": ["yard-hand"]})
    with pytest.raises(ValueError, match="said by the part that ships it"):
        packmod.load_module("quay")


def test_only_a_space_may_say_who_sees_it(hub, modules):
    quay(modules, limit=None)
    write(modules / "quay" / "records" / "Checklist" / "quay-list.json", {"name": "A list", "@limited_to": ["yard-lead"]})
    with pytest.raises(Invalid) as refused:
        upgrade(hub, "quay")
    assert "only a space may say who sees it" in " ".join([str(refused.value), *refused.value.problems])
    assert hub.records.read("Checklist", "quay-list") is None


def test_the_organization_s_own_file_in_place_of_a_module_s_opens_nothing(tmp_path, hub, modules):
    quay(modules)
    write(tmp_path / "overlays" / "yardco" / "records" / f"{ROOM}.json", {"name": "Our tide room"})
    parts = [("quay", packmod.load_module("quay")), ("", packmod.load(str(tmp_path / "overlays" / "yardco")))]
    hub._shipping_parts = lambda: parts
    said = hub._shipped_text()[ROOM]
    assert said["text"] == {"name": "Our tide room"} and said["limit"] == ["yard-lead", "quay-crew"]


def test_a_new_organization_is_not_made_with_a_space_for_a_group_nobody_defines(tmp_path, modules):
    quay(modules, limit=("divers",))
    d = yard_org(tmp_path, "quay", groups=[CREW])
    h = Hub(tmp_path / "other", pack=str(d))
    with pytest.raises(Invalid) as refused:
        h.install(str(d))
    assert "there is no group 'divers'" in " ".join(refused.value.problems)
    assert h.records.read("Space", "quay-room") is None
