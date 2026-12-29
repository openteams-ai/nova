"""An upgrade is whole, or it did not happen: whichever of its transactions is lost, the database, the process that made it and one
that opens after it are all as they were before (``CatalogMixin._definitions_change``), and made again it is whole: the definitions it
changes are in force too, and the records are as it leaves them.

The organization: "harbour" with the modules kit and pump (tests/test_module_kept.py). Each upgrade brings a type, a group and new
code; the overlay's attaches a connector too (tests/packs/connectors/beacon)."""
import json
import shutil

import pytest

import defs
from conftest import M
from nova import cli
from nova import connectors as conn
from nova import specifications
from nova.db import SHAPES
from nova.groups import GROUP_TYPE
from nova.hub import Denied, Hub, Invalid
from nova.store import Store, TooMuch
from test_change_apart import runs
from test_module_kept import AUTOMATION, HERE, IGNORE, _organization, _overlay, _pump, _says, mods  # noqa: F401
from test_specification_kinds import TIDE, names


class Lost(Exception):
    pass


def everything(hub) -> dict:
    """All the database holds, but the marks its processes work by."""
    return {name: sorted(json.dumps(d, sort_keys=True, default=str) for d in hub.db[name].find({}))
            for name in SHAPES if name not in ("locks", "cache_gens")}


def losing(monkeypatch, at: int):
    """The store loses its ``at``th commit from here on; 0: none. How many it was asked for is counted."""
    asked, commit = [], Store._commit

    def counted(self, session):
        asked.append(self)
        if len(asked) == at:
            raise Lost
        return commit(self, session)
    monkeypatch.setattr(Store, "_commit", counted)
    return asked


def whole_or_not_at_all(state, monkeypatch, change) -> Hub:
    """``change(hub)`` by a server that runs, once for each transaction it makes with that one lost, then with none lost."""
    hub = Hub(state)
    before, ran, at = everything(hub), runs(hub), 0
    while True:
        at += 1
        with monkeypatch.context() as patched:
            asked = losing(patched, at)
            try:
                change(hub)
                break   # it makes fewer than that: none was lost
            except Lost:
                pass
        assert everything(hub) == before and runs(hub) == ran, f"{at} lost"
        hub.sync_modules()
        assert runs(hub) == ran, f"{at} lost, at the next request"
        assert runs(Hub(state)) == ran and everything(hub) == before, f"{at} lost, opened again"
    assert len(asked) == 1 and everything(hub) != before and hub.track.verify()["ok"]
    assert runs(hub) == runs(Hub(state)) != ran   # what runs is what would after a restart
    return hub


def groups(hub) -> set:
    """The groups that have a record of their own."""
    return {r["data"]["name"] for r in hub.db.records.find({"type": GROUP_TYPE})}


NOTED = """

def noted(hub, actor):
    rows = hub.db.records.find({"type": "Pump", "_id": {"$gt": hub.upgrade_state.get("after") or ""}}, sort="_id", limit=hub.UPGRADE_BATCH)
    for r in rows:
        hub.update_record(actor, r["_id"], {"note": "looked at"})
        hub.upgrade_state["after"] = r["_id"]
    return {"noted": len(rows), "more": len(rows) == hub.UPGRADE_BATCH}


UPGRADES = {"pump-noted": noted}
"""


def pump_2(mods):  # noqa: F811
    """The pump module at version 2: a field, a type and a group more, code that says so, and a note for each pump there is."""
    d = _pump(mods, "2")
    pump = json.loads((d / "types" / "Pump.json").read_text())
    (d / "types" / "Pump.json").write_text(json.dumps({**pump, "field": [*pump["field"], {"name": "note"}]}))
    (d / "types" / "Valve.json").write_text(json.dumps({**pump, "id": "Valve", "key": "VAL", "label": "Valve", "plural": "Valves"}))
    defs.edit(d / "module", lambda m: m.update(groups=[{"id": "pump-hand", "name": "Pump hand", "description": "Turns it."}]))
    (d / "pack.py").write_text((d / "pack.py").read_text() + NOTED)


def three_pumps(hub, monkeypatch) -> list[str]:
    """Three pumps on file, of which an upgrade changes two at a time."""
    monkeypatch.setattr(Hub, "UPGRADE_BATCH", 2)
    return [f"Pump/{hub.create_record(AUTOMATION, 'Pump', {'name': n})['id']}" for n in ("North", "South", "West")]


def notes(hub, refs) -> list:
    return [hub.records.read(*r.split("/")).get("note") for r in refs]


@pytest.fixture
def organization(tmp_path, mods):  # noqa: F811
    return _organization(tmp_path, mods)


def test_a_module_that_comes(organization, mods, monkeypatch):  # noqa: F811
    state, hub = organization
    _pump(mods, mid="winch", label="Winch")
    defs.edit(mods / "winch" / "module", lambda m: m.update(groups=[{"id": "winch-hand", "name": "Winch hand", "description": "Winds it."}]))
    hub.approve_module_code(M(hub, "lee"), "winch")
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.install_module(M(h, "kai"), "winch"))
    assert _says(hub, "winch") == "version 1" and hub.record_type("Winch") and "Winch hand" in groups(hub)


def test_what_the_spaces_of_a_module_are_set_up_by_comes_with_it(organization, mods, monkeypatch):  # noqa: F811
    """The first type of spaces that asks for a kind of specification: Nova's type of it, and its first one, are part of that one step."""
    monkeypatch.setitem(specifications.KINDS, TIDE.type, TIDE)
    state, hub = organization
    winch = _pump(mods, mid="winch", label="Winch", requires_core="1.176") / "types" / "Winch.json"
    says = json.loads(winch.read_text())
    winch.write_text(json.dumps({**says, "space": True, "field": [*says["field"], names(TIDE, "tides")]}))
    hub.approve_module_code(M(hub, "lee"), "winch")
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.install_module(M(h, "kai"), "winch"))
    assert hub.record_type(TIDE.type) and specifications.says(hub, f"{TIDE.type}/{specifications.STANDARD}")["name"] == "Standard"


def test_a_module_upgrade(organization, mods, monkeypatch):  # noqa: F811
    state, hub = organization
    refs = three_pumps(hub, monkeypatch)
    pump_2(mods)
    hub.approve_module_code(M(hub, "lee"), "pump")
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.upgrade_module(M(h, "kai"), "pump"))
    assert notes(hub, refs) == ["looked at"] * 3
    assert _says(hub) == "version 2" and hub.record_type("Valve") and "Pump hand" in groups(hub)
    assert hub.record_type("Pump").field("note") and Hub(state).record_type("Pump").field("note")


def test_what_an_upgrade_cannot_do_to_a_record_undoes_it_all(organization, mods, monkeypatch):  # noqa: F811
    state, hub = organization
    refs = three_pumps(hub, monkeypatch)
    pump_2(mods)
    (mods / "pump" / "pack.py").write_text((mods / "pump" / "pack.py").read_text().replace(
        '    return {"noted"', '    if len(rows) == 1:\n        raise KeyError("depth")\n    return {"noted"'))
    hub.approve_module_code(M(hub, "lee"), "pump")
    before, ran = everything(hub), runs(hub)
    with pytest.raises(Invalid, match="does to the records there does not go through, so nothing was changed: KeyError: 'depth'"):
        hub.upgrade_module(M(hub, "kai"), "pump")
    assert everything(hub) == before and runs(hub) == runs(Hub(state)) == ran and notes(hub, refs) == [None] * 3


def test_a_transaction_that_is_to_stay_small_is_refused_whatever_catches_it(organization):
    db = organization[1].db
    with pytest.raises(TooMuch):
        with db, db.at_most(2) as tally:
            for i in range(4):
                try:
                    db.records.set(f"Pump/{i}", {"looked": 1})
                except TooMuch:
                    pass
    assert tally.over and tally.types == {"Pump"}
    with db, db.at_most(2) as tally:
        db.records.update({"type": "Pump"}, {"$set": {"looked": 1}}, many=True)
        db.settings.replace({"_id": "looked", "value": 1})
    assert not tally.over and db.get_setting("looked") == 1


def test_a_module_that_goes(organization, monkeypatch):
    state, hub = organization
    hub.uninstall_module(M(hub, "lee"), "pump", "not used")
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.approve_module_removal(M(h, "kai"), "pump"))
    assert _says(hub) is None and not hub.record_type("Pump")


def test_a_connector_waits_for_a_module_that_is_not_installed_and_the_overlay_does_not(organization, mods, tmp_path, monkeypatch, capsys):  # noqa: F811
    state, _ = organization
    outside = shutil.copytree(HERE / "connectors" / "beacon", tmp_path / "outside" / "beacon", ignore=IGNORE)
    defs.edit(outside / "connector", lambda c: c["connector"].update(needs=["kit", "winch"]))
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [outside.parent])
    _pump(mods, mid="winch", label="Winch")
    defs.edit(_overlay(tmp_path) / "pack", lambda p: (p["organization"].update(requires=["kit", "winch"]), p.update(version="2", connectors=["beacon"]),
                                                      p["access"]["schemes"].update(beacon={"view": ["beacon-reader", "kit-lead"]})) and None)
    hub = Hub(state)
    hub.review_pack(M(hub, "lee"))
    hub.approve_connector_code(M(hub, "lee"), "beacon")
    monkeypatch.setattr(cli, "_need_overlay", lambda args: None)   # (it was not put in by ``nova init``)
    cli.main(["--state", str(state), "overlay", "upgrade", "--as", "kai"])
    said = capsys.readouterr().out
    assert " 2 is in force. A Nova that runs" in said
    assert "the beacon connector needs winch: install it first, then upgrade the overlay again" in said
    hub = Hub(state)
    with pytest.raises(Invalid, match="beacon connector needs winch: install it first"):
        hub.upgrade_overlay(M(hub, "kai"))
    hub.approve_module_code(M(hub, "lee"), "winch")
    hub.install_module(M(hub, "kai"), "winch")
    done = hub.upgrade_overlay(M(hub, "kai"))
    assert done["overlay"] is None and [c["connector"] for c in done["connectors"]] == ["beacon"] and not done["waiting"]


@pytest.fixture
def overlay_2(organization, tmp_path, monkeypatch):
    """``state`` and a hub whose overlay waits at version 2 with a connector: a type and a group more, and the connector's own."""
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors"])
    state, _ = organization
    d = _overlay(tmp_path)
    buoy = {"id": "Buoy", "key": "BUO", "label": "Buoy", "plural": "Buoys", "scheme": "widgets", "title": "{name}", "field": [{"name": "name"}]}
    (d / "types").mkdir(exist_ok=True)
    (d / "types" / "Buoy.json").write_text(json.dumps(buoy))

    def second(p):
        p["version"] = "2"
        p.setdefault("groups", []).append({"id": "buoy-hand", "name": "Buoy hand", "description": "Minds them."})
        p["connectors"] = ["beacon"]
        p["access"]["schemes"].update(beacon={"view": ["beacon-reader", "kit-lead"]})
    defs.edit(d / "pack", second)
    return state, Hub(state)


def test_an_overlay_upgrade_with_its_connector(overlay_2, monkeypatch):
    state, hub = overlay_2
    hub.review_pack(M(hub, "lee"))
    with pytest.raises(Denied, match="beacon connector as it is on disk has not been reviewed"):
        hub.upgrade_overlay(M(hub, "kai"))
    assert not hub.record_type("Buoy")   # the overlay doesn't go ahead of its connector
    hub.approve_connector_code(M(hub, "lee"), "beacon")
    hub = whole_or_not_at_all(state, monkeypatch, lambda h: h.upgrade_overlay(M(h, "kai")))
    assert hub.record_type("Buoy") and hub.record_type("BeaconSignal") and {"Buoy hand", "Beacon reader"} <= groups(hub)
    with pytest.raises(Invalid, match="is the one in force"):
        hub.upgrade_overlay(M(hub, "kai"))
    assert "beacon.ping" in hub.pack.actions


def test_the_owner_upgrades_the_overlay_with_its_connector_alone_on_their_own_review(overlay_2):
    """Their own review, and a reason, put both into force; without the reason nothing is, and each event says it was done alone (#121)."""
    _, hub = overlay_2
    lee = M(hub, "lee")
    hub.review_pack(lee)
    hub.approve_connector_code(lee, "beacon")
    with pytest.raises(Denied, match="reviewed by another"):
        hub.upgrade_overlay(lee)
    assert not hub.record_type("Buoy")
    hub.upgrade_overlay(lee, "the other owner is away")
    assert hub.record_type("Buoy") and hub.record_type("BeaconSignal")
    for action in ("organization.upgraded", "connector.installed"):
        data = hub.track.trusted({"action": action})[-1]["data"]
        assert data["alone"] == "owner" and "approved alone" in data["signed"]["meaning"], action
