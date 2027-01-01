"""One action puts everything that waits into force: the modules, the overlay and its connectors, together or not at all
(``Hub.upgrade_all_that_waits``), on the command line (``nova upgrade``) and on the modules page.

The organization is tests/test_upgrade_whole.py's. What waits: version 2 of the module pump; version 2 of the module valve, which
needs that one; version 2 of the overlay, whose type is new; and a connector that this overlay attaches."""
import json

import pytest

import defs
from conftest import M
from nova import cli, lockout
from nova import connectors as conn
from nova import store as st
from nova.hub import Denied, Hub, Invalid
from test_change_apart import runs
from test_module_added_pages import LIST, _fields, _get, _post
from test_module_kept import HERE, _organization, _overlay, _pump, _put_in, _says, mods  # noqa: F401
from test_upgrade_whole import everything, notes, pump_2, three_pumps, whole_or_not_at_all


@pytest.fixture
def waits(tmp_path, mods, monkeypatch):  # noqa: F811
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors"])
    state, hub = _organization(tmp_path, mods)
    _pump(mods, mid="anchor", label="Anchor", requires=["pump"])   # (named so as to come first by its name)
    _put_in(hub, "anchor")
    refs = three_pumps(hub, monkeypatch)
    pump_2(mods)
    _pump(mods, "2", mid="anchor", label="Anchor", requires=["pump>=2"])
    d = _overlay(tmp_path)
    buoy = {"id": "Buoy", "key": "BUO", "label": "Buoy", "plural": "Buoys", "scheme": "widgets", "title": "{name}", "field": [{"name": "name"}]}
    (d / "types").mkdir(exist_ok=True)
    (d / "types" / "Buoy.json").write_text(json.dumps(buoy))
    defs.edit(d / "pack", lambda p: (p.update(version="2", connectors=["beacon"]),
                                     p["access"]["schemes"].update(beacon={"view": ["beacon-reader", "kit-lead"]})) and None)
    return state, hub, refs


def reviewed(hub, *but) -> None:
    lee = M(hub, "lee")
    for mid in {"anchor", "pump"} - set(but):
        hub.approve_module_code(lee, mid)
    if "overlay" not in but:
        hub.review_pack(lee)
        hub.approve_connector_code(lee, "beacon")


def in_force(hub, refs) -> None:
    assert _says(hub) == _says(hub, "anchor") == "version 2" and notes(hub, refs) == ["looked at"] * 3
    assert hub.record_type("Buoy") and hub.record_type("Valve") and "beacon.ping" in hub.pack.actions
    assert hub.what_waits()["parts"] == []


def test_all_of_it_or_none(waits, monkeypatch):
    state, hub, refs = waits
    reviewed(hub)
    assert [x["id"] for x in hub.what_waits()["parts"]] == ["pump", "anchor", "marina", "beacon"]
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.upgrade_all_that_waits(M(h, "kai")))
    in_force(hub, refs)
    with pytest.raises(Invalid, match="there is nothing to upgrade"):
        hub.upgrade_all_that_waits(M(hub, "kai"))


@pytest.mark.parametrize("but, named", [(["anchor"], "the anchor module, version 2"), (["overlay"], "the overlay, version 2")])
def test_each_is_reviewed_by_another_policy_owner_first(waits, but, named):
    state, hub, refs = waits
    reviewed(hub, *but)
    before, ran = everything(hub), runs(hub)
    with pytest.raises(Denied, match=f"another policy owner has not reviewed .*{named}"):
        hub.upgrade_all_that_waits(M(hub, "kai"))
    with pytest.raises(Denied, match="has not reviewed the pump module"):   # whoever reviewed it is not another one
        hub.upgrade_all_that_waits(M(hub, "lee"))
    assert everything(hub) == before and runs(hub) == ran


def test_the_owner_puts_all_of_it_in_force_alone_on_their_own_review(waits):
    """With a reason: without one it is refused (above), and each part's event says that it was done alone (#121)."""
    _, hub, refs = waits
    reviewed(hub)
    hub.upgrade_all_that_waits(M(hub, "lee"), "the other owner is away")
    in_force(hub, refs)
    for action, n in (("module.upgraded", 2), ("organization.upgraded", 1), ("connector.installed", 1)):
        for data in [e["data"] for e in hub.track.trusted({"action": action})[-n:]]:
            assert data["alone"] == "owner" and "approved alone" in data["signed"]["meaning"], (action, data.get("module"))


def test_the_command_line_upgrades_past_a_record_nobody_has_read(waits):
    """``nova upgrade`` is on no page: it changes the record as before, and the agent's mark stays on it."""
    state, hub, refs = waits
    pump = refs[0] if isinstance(refs, (list, tuple)) else next(iter(refs.values()))
    hub.records.mark_unread(*pump.split("/"), {"by": "an agent", "step": "Write", "run": "none", "at": "2026-12-01T00:00:00Z",
                                               "n": 1, "fields": ["name"], "words": False})
    reviewed(hub)
    cli.main(["--state", str(state), "upgrade", "--as", "kai"])
    hub = Hub(state)
    assert hub.what_waits()["parts"] == [] and hub.records.read(*pump.split("/"))["meta"]["unread"]["n"] == 1


def test_what_fails_in_one_leaves_all_as_they_were(waits, mods):  # noqa: F811
    state, hub, refs = waits
    kind = mods / "anchor" / "types" / "Anchor.json"
    kind.write_text(kind.read_text().replace('"scheme": "anchor-data"', '"scheme": "nowhere"'))
    reviewed(hub)
    before, ran = everything(hub), runs(hub)
    with pytest.raises(Invalid, match="the type Anchor would have problems") as err:
        hub.upgrade_all_that_waits(M(hub, "kai"))
    assert "nowhere" in str(err.value.problems)
    assert everything(hub) == before and runs(hub) == runs(Hub(state)) == ran and notes(hub, refs) == [None] * 3


@pytest.mark.integration   # an upgrade with everyone locked out: MongoDB's own copies of whole collections (tests/test_locked_out.py)
def test_many_records_are_changed_with_everyone_locked_out(waits, monkeypatch):
    monkeypatch.setattr(st, "WAIT_SECONDS", 0)
    monkeypatch.setattr(Hub, "ONE_STEP", 2)
    state, hub, refs = waits
    reviewed(hub)
    with pytest.raises(Invalid, match="everyone is locked out"):
        hub.upgrade_all_that_waits(M(hub, "kai"))
    hub.upgrade_all_that_waits(M(hub, "kai"), lock_out=True)
    in_force(hub, refs)
    assert not lockout._sides(hub.db) and hub.track.verify()["ok"]


def test_what_is_no_part_of_it_is_named(waits, mods, capsys, monkeypatch):  # noqa: F811
    state, hub, refs = waits
    monkeypatch.setattr(Hub, "packages_waiting", lambda self: ["winch"])
    monkeypatch.setattr(Hub, "module_other_version", lambda self, mid, was=Hub.module_other_version: (
        {"version": "1", "waits": True, "older": False, "words": "version 1 waits"} if mid == "winch" else
        {**was(self, mid), "older": True} if mid == "anchor" else was(self, mid)))
    cli.main(["--state", str(state), "upgrade"])
    said = capsys.readouterr().out
    assert "the pump module: version 2, 1 in force; not reviewed yet" in said and "nova upgrade --as <them>" in said
    assert "no part of it: the winch module is added and not installed" in said
    assert "no part of it: the version of the anchor module that waits is older than the one in force" in said


def test_what_a_new_version_builds_on_is_installed_first(waits, mods, capsys):  # noqa: F811
    state, hub, refs = waits
    _pump(mods, mid="mooring", label="Mooring")
    _pump(mods, "2", mid="anchor", label="Anchor", requires=["pump>=2", "mooring"])
    reviewed(hub)
    cli.main(["--state", str(state), "upgrade"])
    said = capsys.readouterr().out
    assert "First: what waits builds on mooring, which is not installed" in said and "nova module install --as <the other> mooring" in said
    page = _get(hub, "kai", LIST)
    assert "What waits builds on mooring, which is not installed" in page and "Upgrade all of it" not in page
    before, ran = everything(hub), runs(hub)
    with pytest.raises(Invalid, match="what waits builds on mooring, which is not installed"):
        hub.upgrade_all_that_waits(M(hub, "kai"))
    assert everything(hub) == before and runs(hub) == ran
    _put_in(hub, "mooring")
    assert hub.what_waits()["first"] == [] and "Upgrade all of it" in _get(hub, "kai", LIST)
    hub.upgrade_all_that_waits(M(hub, "kai"))
    in_force(hub, refs)


def test_the_command_line(waits, capsys):
    state, hub, refs = waits
    reviewed(hub)
    cli.main(["--state", str(state), "upgrade", "--as", "kai"])
    said = capsys.readouterr().out
    assert "the pump module 2 is in force." in said and "the beacon connector" in said and "changed, in force: type Pump" in said
    hub.sync_modules()   # a server that runs beside it
    in_force(hub, refs)


def test_the_modules_page(waits, mods):  # noqa: F811
    state, hub, refs = waits
    page = _get(hub, "kai", LIST)
    assert "Waiting to be put into force" in page and "It can be upgraded once another policy owner has reviewed" in page
    assert "Upgrade all of it" not in page
    reviewed(hub)
    fields = _fields(_get(hub, "kai", LIST), "/modules/upgrade")
    (mods / "pump" / "pack.py").write_text((mods / "pump" / "pack.py").read_text() + "\n# another\n")
    hub.approve_module_code(M(hub, "lee"), "pump")
    code, _, said = _post(hub, "kai", "/modules/upgrade", **fields)
    assert code == 422 and "has changed since you opened the page" in said and _says(hub) == "version 1"
    code, head, _ = _post(hub, "kai", "/modules/upgrade", **_fields(_get(hub, "kai", LIST), "/modules/upgrade"))
    assert (code, head["Location"]) == (303, "/modules")
    in_force(hub, refs)
    assert "Waiting to be put into force" not in _get(hub, "kai", LIST)
