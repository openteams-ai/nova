"""Modules as records (nova/module_records.py, #755): one for each module the organization has installed or was given, found in Setup, in step with
what is installed, and written by nobody. The organization and the packages are tests/test_module_added.py's: lee and kai are its policy owners."""
import json
import re

import pytest

from conftest import M, notices_told
from nova.hub import Denied, Hub, Invalid
from nova.live import live_of
from nova.module_records import MODULE_TYPE, brings
from test_module_added import _add, keys, made, trust  # noqa: F401 - fixtures too
from test_module_added_pages import _get
from test_module_kept import _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture

PUMP = f"{MODULE_TYPE}/pump"


def rec(hub, ref=PUMP, who="wren"):
    return hub.read_record(M(hub, who), ref)


def says(hub, mid="pump"):
    r = rec(hub, f"{MODULE_TYPE}/{mid}")
    return r["status"], r.get("version"), r.get("waiting")


def versions(hub, mid="pump"):
    return hub.db.record_versions.count({"type": MODULE_TYPE, "id": mid})


def refused(do, says):
    with pytest.raises((Invalid, Denied)) as exc:
        do()
    said = " ".join([str(exc.value), *getattr(exc.value, "problems", ())])
    assert re.search(says, said), said


# ------------------------------------------------------------------------------------------- in step with what is installed
def test_each_installed_module_has_a_record_in_setup_with_its_version_and_what_it_brings(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    ids = {r["id"] for r in hub.search_records(M(hub, "wren"), MODULE_TYPE)}
    assert ids == set(hub.installed_modules()) >= {"kit", "pump"}   # one that only comes with Nova has none
    pump = rec(hub)
    assert (pump["name"], pump["about"], pump["brings"], pump["version"]) == ("Pump", "Pumps.", "1 record type, 1 action", "1")
    assert says(hub) == ("installed", "1", None) and hub.assignee_of(pump) == "kai"   # who installed it looks after it
    assert hub.found_in_setup(PUMP) and not hub.ruled_by_setup(PUMP) and MODULE_TYPE in hub.fixed_types()
    assert hub.sync_module_records() == {"made": [], "changed": []}
    assert hub.verify()["ok"], hub.verify()["problems"]


def test_the_record_moves_as_a_module_is_added_reviewed_installed_upgraded_dropped_and_removed(tmp_path, mods, made):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("5", "siren"))
    assert says(hub, "siren") == ("waiting", None, "5") and rec(hub, f"{MODULE_TYPE}/siren")["name"] == "Siren"
    assert hub.assignee_of(rec(hub, f"{MODULE_TYPE}/siren")) == "lee"   # who added it
    hub.approve_module_code(M(hub, "lee"), "siren")
    assert says(hub, "siren") == ("waiting", None, "5")   # reviewed, and not in force
    hub.install_module(M(hub, "kai"), "siren")
    assert says(hub, "siren") == ("installed", "5", None)

    _add(hub, made("2"))
    assert says(hub) == ("waiting", "1", "2")   # version 1 counts until then
    hub.drop_module_package(M(hub, "kai"), "pump")
    assert says(hub) == ("installed", "1", None)
    _add(hub, made("2", summary="Pumps and hoses."))
    _put_in(hub, "pump")
    assert says(hub) == ("installed", "2", None) and rec(hub)["about"] == "Pumps and hoses."

    live_of(hub).comment(M(hub, "wren"), PUMP, "It feeds the second dock.")
    hub.uninstall_module(M(hub, "lee"), "pump", "sold")
    assert says(hub) == ("installed", "2", None)   # asked for, and not done
    hub.approve_module_removal(M(hub, "kai"), "pump")
    assert says(hub) == ("not-installed", None, None) and rec(hub)["name"] == "Pump"   # kept, with what was said on it
    assert "It feeds the second dock." in _get(hub, "wren", f"/records/{PUMP}")
    _add(hub, made("3", "horn"))
    hub.drop_module_package(M(hub, "lee"), "horn")
    assert says(hub, "horn") == ("not-installed", None, None)
    assert hub.sync_module_records() == {"made": [], "changed": []} and hub.verify()["ok"]


def test_a_module_that_is_not_put_in_leaves_its_record_as_it_was(tmp_path, mods, made, monkeypatch):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    hub.approve_module_code(M(hub, "lee"), "pump")
    before = versions(hub)

    def broken(*a, **k):
        raise RuntimeError("the disk is full")
    monkeypatch.setattr(hub, "_modules_noted", broken)
    with pytest.raises(RuntimeError):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert says(hub) == ("waiting", "1", "2") and versions(hub) == before


def test_an_organization_from_before_there_were_such_records_has_them_from_its_next_start(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    for coll, col in (("type_versions", "type_id"), ("records", "type"), ("record_versions", "type")):
        hub.db[coll].delete({col: MODULE_TYPE})
    hub = Hub(state)   # nobody does anything
    assert says(hub) == ("installed", "1", None) and hub.assignee_of(rec(hub)) == "kai"
    n = versions(hub)
    hub = Hub(state)
    assert versions(hub) == n == 1 and hub.verify()["ok"]


def test_a_newer_version_that_comes_with_nova_waits_on_the_record_from_that_start_on(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    hub.following.follow(M(hub, "wren"), PUMP)
    _pump(mods, "2")
    hub = Hub(state)
    assert says(hub) == ("waiting", "1", "2") and rec(hub)["name"] == "Pump"
    told = [i for i in notices_told(hub, {"kind": "notice", "assignee": "wren"}) if (i.get("output") or {}).get("follows") == PUMP]
    assert len(told) == 1 and "Module pump" in told[0]["title"]


def test_a_module_whose_files_are_gone_keeps_what_its_record_said(tmp_path, mods):
    import shutil
    from oldhub import lose_copies
    state, hub = _organization(tmp_path, mods)
    lose_copies(hub)
    shutil.rmtree(mods / "pump")
    hub = Hub(state)
    assert hub.module_status("pump")["state"] == "not_running"
    assert says(hub) == ("installed", "1", None) and rec(hub)["brings"] == "1 record type, 1 action" and hub.verify()["ok"]


def test_verify_says_which_record_does_not_say_what_the_module_does(tmp_path, mods):
    state, hub = _organization(tmp_path, mods)
    hub.db.records.update({"type": MODULE_TYPE, "id": "pump"}, {"$set": {"data.version": "9"}})
    assert any(f"the record {PUMP}" in p for p in hub.verify()["problems"])
    assert says(Hub(state)) == ("installed", "1", None)


# ------------------------------------------------------------------------------------------- nobody writes one
def test_nobody_makes_changes_moves_limits_or_deletes_one(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    kai = M(hub, "kai")
    refused(lambda: hub.create_record(kai, MODULE_TYPE, {"name": "Crane"}), "not made by hand")
    refused(lambda: hub.update_record(kai, PUMP, {"version": "9"}), "may not write modules")
    refused(lambda: hub.move_record(kai, PUMP, "not-installed"), "only its workflow moves it")
    refused(lambda: hub.delete_record(kai, PUMP, "gone"), "not deleted by hand")
    refused(lambda: hub.set_limit(kai, PUMP, "see", ["kai"], [], "ours"), ".")
    robot = {"id": "workflow:tidy", "kind": "automation", "name": "Tidy", "status": "active"}
    refused(lambda: hub.update_record(robot, PUMP, {"version": "9"}), "not changed by hand")
    refused(lambda: hub.update_record(robot, PUMP, {"status": "not-installed"}), "not changed by hand")
    assert says(hub) == ("installed", "1", None) and versions(hub) == 1


def test_its_type_is_novas_own(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    kai, src = M(hub, "kai"), json.loads(hub._active_row("type", MODULE_TYPE)["source"])
    refused(lambda: hub.propose("type", kai, json.dumps({**src, "label": "Part"})), "nobody changes it")
    refused(lambda: hub.propose("type", kai, json.dumps({**src, "id": "MyModule", "key": "MYM"})), "no other type is under")
    refused(lambda: hub.retire(kai, "type", MODULE_TYPE), "Nova keeps its records of the modules as it")


def test_an_organization_with_a_type_of_its_own_by_that_id_keeps_it_and_has_no_such_records(tmp_path, mods, monkeypatch):
    from nova import module_records
    state, hub = _organization(tmp_path, mods)
    monkeypatch.setattr(module_records, "MODULE_TYPE", "Pump")   # as if the module's type had the name of Nova's
    hub = Hub(state)
    assert hub.module_record_type() is None and hub.db.records.count({"type": "Pump"}) == 0
    assert "Pumps" in _get(hub, "lee", "/modules") and "Version 1 is running" in _get(hub, "lee", "/modules/pump")


def test_what_a_module_brings_is_counted_in_words():
    from types import SimpleNamespace as Module
    assert brings(Module(type_sources={"A": "", "B": ""}, workflow_sources={"w": ""}, skills=[1], extensions=[("type", "Job")])) == \
        "2 record types, 1 workflow, 1 skill, additions to 1 other definition"
    assert brings(Module()) == ""
