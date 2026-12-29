"""Shared screens in files (issue #592): a module, a connector or an organization's overlay ships them in ``screens/*.json``
beside the record types that name them, and an upgrade treats one as it treats a type: a new one and a
changed one are in force with it, and what the organization changed itself stays as it is, the new one proposed beside it.

The organization is "harbour" (``test_module_kept.py``); beside it the module loans, written here: a workshop that lends its
tools, and mends them."""

import copy
import json
import shutil

import pytest

from conftest import M, remove_module
from nova import definitions
from nova import pack as packmod
from nova.hub import Hub, Invalid
from test_module_kept import _overlay, _put_in, mods  # noqa: F401 - mods is a fixture

INTAKE = {"id": "loans-intake", "title": "Loan intake", "tab": [{"label": "Tool", "fields": ["item", "borrower"]}]}
LOAN = {"id": "Loan", "key": "LN", "label": "Loan", "plural": "Loans", "scheme": "loans", "title": "{item}",
        "field": [{"name": "item", "label": "Item", "required": True}, {"name": "borrower", "label": "Borrower"},
                  {"name": "note", "label": "Note"}],
        "screens": {"create": "loans-intake"}}
SHELF = {"name": "shelf", "label": "Shelf", "required": True}


def with_shelf(doc):
    """The type, or the screen, with a field more: neither fits the other as it was."""
    doc = copy.deepcopy(doc)
    if "field" in doc:
        doc["field"].append(SHELF)
    else:
        doc["tab"][0]["fields"].append("shelf")
    return doc


def named(doc, **keys):
    return {**copy.deepcopy(doc), **keys}


def write(folder, **definitions):
    for kind, docs in definitions.items():
        (folder / kind).mkdir(parents=True, exist_ok=True)
        for doc in docs:
            (folder / kind / f"{doc['id']}.json").write_text(json.dumps(doc))


def ship(mods, version="1", types=(LOAN,), screens=(INTAKE,)):  # noqa: F811
    """The module as it comes with Nova at ``version``."""
    d = mods / "loans"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    (d / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.1", "id": "loans", "name": "Loans", "version": version, "summary": "Tools on loan."},
        "schemes": [{"id": "loans", "name": "Loans", "record_types": [t["id"] for t in types]}]}))
    write(d, types=types, screens=screens)
    return d


@pytest.fixture
def hub(tmp_path, mods):  # noqa: F811
    d = _overlay(tmp_path)
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    ship(mods)
    _put_in(hub, "loans")
    return hub


def upgrade(hub, mods, version, types=(LOAN,), screens=(INTAKE,)):  # noqa: F811
    """What the module's next version proposes, as (kind, id): what the organization has of its own is in its way."""
    ship(mods, version, types, screens)
    return {(p["kind"], p["id"]): p["version"] for p in _put_in(hub, "loans")["proposed"]}


def shown(hub, rtype="Loan", name="create"):
    sc = hub.screen_for(hub.record_type(rtype), name)
    return sc and sc.fields


def in_force(hub, sid="loans-intake"):
    row = hub._active_row("screen", sid)
    return row and row["version"]


# ----------------------------------------------------------------------------------------------------- a module
def test_a_module_s_screens_are_in_force_with_the_types_that_name_them(hub):
    assert shown(hub) == ["item", "borrower"] and hub._owner_of("screen", "loans-intake") == "loans"
    assert hub._screen_problems(hub.record_type("Loan")) == [] and hub.verify()["problems"] == []


@pytest.mark.parametrize("types, screens, said", [
    ([LOAN], [], "screens: create: there is no screen 'loans-intake'"),
    ([with_shelf(LOAN)], [INTAKE], "shelf is required on Loan, so its create screen, Loan intake, shows it"),
    ([LOAN], [with_shelf(INTAKE)], "Loan has no field 'shelf', which its create screen, Loan intake, shows"),
    ([LOAN], [named(INTAKE, tab=[])], "tab: a list of the screen's tabs"),
])
def test_a_module_whose_types_cannot_show_its_screens_is_not_installed(tmp_path, mods, types, screens, said):  # noqa: F811
    d = _overlay(tmp_path)
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    ship(mods, types=types, screens=screens)
    with pytest.raises(Invalid) as err:
        _put_in(hub, "loans")
    assert any(said in p for p in err.value.problems), err.value.problems
    assert "loans" not in hub.installed_modules() and in_force(hub) is None


def test_a_module_s_screen_ids_start_with_its_own(mods):  # noqa: F811
    ship(mods, screens=[INTAKE, named(INTAKE, id="desk-intake")])
    with pytest.raises(ValueError, match="screen ids start with 'loans-': desk-intake"):
        packmod.load_module("loans")


def test_a_screen_s_remark_is_no_change_of_the_module(mods):  # noqa: F811
    d = ship(mods)
    before = definitions.meaning_digest(d)
    write(d, screens=[named(INTAKE, remark="Asked at the counter.")])
    assert definitions.meaning_digest(d) == before
    write(d, screens=[with_shelf(INTAKE)])
    assert definitions.meaning_digest(d) != before


def test_an_upgrade_puts_a_changed_screen_in_force_and_the_organization_s_own_stays(hub, mods):  # noqa: F811
    wider = named(INTAKE, tab=[{"label": "Tool", "fields": ["item", "borrower", "note"]}])
    assert upgrade(hub, mods, "2", screens=[wider]) == {} and shown(hub) == ["item", "borrower", "note"] and in_force(hub) == 2
    # the organization turns it round for itself: the module's next one waits beside it
    ours = named(INTAKE, tab=[{"label": "Who", "fields": ["borrower", "item"]}])
    hub.approve(M(hub, "lee"), "screen", "loans-intake", hub.propose("screen", M(hub, "kai"), json.dumps(ours))["version"])
    ship(mods, "3", screens=[named(wider, title="Intake")])
    assert hub.module_plan("loans")["kept"] == ["screen loans-intake"]
    assert upgrade(hub, mods, "3", screens=[named(wider, title="Intake")]) == {("screen", "loans-intake"): 4}
    assert shown(hub) == ["borrower", "item"] and in_force(hub) == 3


def test_a_screen_and_a_type_that_need_each_other_come_into_force_as_one(hub, mods):  # noqa: F811
    assert upgrade(hub, mods, "2", [with_shelf(LOAN)], [with_shelf(INTAKE)]) == {}
    assert shown(hub) == ["item", "borrower", "shelf"] and hub.record_type("Loan").field("shelf")
    assert hub._owner_of("screen", "loans-intake") == "loans" and hub.module_plan("loans")["same"] == ["screen loans-intake", "type Loan"]


def test_a_screen_and_a_type_that_need_each_other_and_wait_are_approved_as_one(hub, mods):  # noqa: F811
    """The organization's own Repair is shown by the same screen, which can't ask for a shelf it doesn't have: the screen waits, and so does
    the type that needs it."""
    ours = named(LOAN, id="Repair", key="RP", label="Repair", plural="Repairs")
    hub.approve(M(hub, "lee"), "type", "Repair", hub.propose("type", M(hub, "kai"), json.dumps(ours))["version"])
    got = upgrade(hub, mods, "2", [with_shelf(LOAN)], [with_shelf(INTAKE)])
    assert set(got) == {("screen", "loans-intake"), ("type", "Loan")} and shown(hub) == ["item", "borrower"]
    note = hub.db.screen_versions.get(f"loans-intake@{got['screen', 'loans-intake']}")["note"]
    assert "it does not fit with what the organization has of its own: Repair has no field 'shelf'" in note
    hub.approve(M(hub, "lee"), "type", "Repair", hub.propose("type", M(hub, "kai"), json.dumps(named(ours, screens={})))["version"])
    [tid] = {hub.db[hub.KINDS[k][0]].get(f"{did}@{v}")["together"] for (k, did), v in got.items()}
    with pytest.raises(Invalid, match="they are approved together"):
        hub.approve(M(hub, "lee"), "type", "Loan", got["type", "Loan"])
    hub.approve_together(M(hub, "lee"), tid)
    assert shown(hub) == ["item", "borrower", "shelf"] and hub.record_type("Loan").field("shelf")


def test_one_the_organization_changed_is_never_approved_with_the_module_s_type(hub, mods):  # noqa: F811
    ours = named(INTAKE, tab=[{"label": "Who", "fields": ["borrower", "item"]}])
    hub.approve(M(hub, "lee"), "screen", "loans-intake", hub.propose("screen", M(hub, "kai"), json.dumps(ours))["version"])
    got = upgrade(hub, mods, "2", [with_shelf(LOAN)], [with_shelf(INTAKE)])
    for (kind, did), v in got.items():
        assert "together" not in hub.db[hub.KINDS[kind][0]].get(f"{did}@{v}")
    assert set(got) == {("screen", "loans-intake"), ("type", "Loan")}


def test_going_back_from_an_upgrade_proposes_as_one_what_came_into_force_as_one(hub, mods):  # noqa: F811
    repair = named(LOAN, id="Repair", key="RP", label="Repair", plural="Repairs")
    upgrade(hub, mods, "2", [LOAN, repair])
    upgrade(hub, mods, "3", [with_shelf(LOAN), with_shelf(repair)], [with_shelf(INTAKE)])
    got = hub.roll_back_module(M(hub, "kai"), "loans")
    assert sorted((x["kind"], x["id"]) for x in got["proposed"]) == [("screen", "loans-intake"), ("type", "Loan"), ("type", "Repair")]
    [tid] = {x["together"] for x in got["proposed"]}
    assert got["withdrawn"] == [] and shown(hub) == ["item", "borrower", "shelf"]
    hub.approve_together(M(hub, "lee"), tid)
    assert shown(hub) == shown(hub, "Repair") == ["item", "borrower"] and hub.record_type("Loan").field("shelf") is None


def test_an_upgrade_s_new_types_find_their_screens_new_or_changed(hub, mods):  # noqa: F811
    bench = {"id": "loans-bench", "title": "Bench", "tab": [{"fields": ["item", "note"]}]}
    repair = named(LOAN, id="Repair", key="RP", label="Repair", plural="Repairs", screens={"create": "loans-bench"})
    assert upgrade(hub, mods, "2", [LOAN, repair], [INTAKE, bench]) == {}
    assert shown(hub, "Repair") == ["item", "note"] and in_force(hub, "loans-bench") == 1
    # one that needs what the module changed on a screen in force
    recall = named(with_shelf(LOAN), id="Recall", key="RC", label="Recall", plural="Recalls")
    assert upgrade(hub, mods, "3", [with_shelf(LOAN), repair, recall], [with_shelf(INTAKE), bench]) == {}
    assert shown(hub, "Recall") == shown(hub) == ["item", "borrower", "shelf"]


def test_a_screen_a_new_version_drops_goes_with_the_type_that_showed_it(hub, mods):  # noqa: F811
    plain = {k: v for k, v in LOAN.items() if k != "screens"}
    assert upgrade(hub, mods, "2", [plain], []) == {} and shown(hub) is None and in_force(hub) is None


def test_removing_the_module_retires_its_screens_after_its_types(hub):
    remove_module(hub, M(hub, "kai"), "loans")
    assert in_force(hub) is None and hub._active_row("type", "Loan") is None
    assert "loans" not in hub.installed_modules()


# ----------------------------------------------------------------------------------------- an organization's overlay
def test_an_overlay_ships_screens_and_replaces_a_module_s(tmp_path, mods):  # noqa: F811
    ship(mods)
    d = _overlay(tmp_path)
    doc = json.loads((d / "pack.json").read_text())
    doc["organization"]["requires"] = ["kit", "loans"]
    (d / "pack.json").write_text(json.dumps(doc))
    ours = named(INTAKE, tab=[{"label": "Who", "fields": ["borrower", "item"]}])
    visit = named(LOAN, id="Visit", key="VS", label="Visit", plural="Visits", screens={"create": "visit-desk"})
    write(d, screens=[ours, named(INTAKE, id="visit-desk")], types=[visit])
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    assert shown(hub) == ["borrower", "item"] and shown(hub, "Visit") == ["item", "borrower"]
    assert [(o["kind"], o["id"], o["newer"]) for o in hub.overlay_overrides()] == [("screen", "loans-intake", False)]
    assert upgrade(hub, mods, "2", screens=[named(INTAKE, title="Intake")]) == {}   # the overlay's is left alone, and says so
    assert shown(hub) == ["borrower", "item"] and hub.overlay_overrides()[0]["newer"]
    # the overlay's next version: a new screen and type, and a pair that needs each other
    hand = named(INTAKE, id="hand-in", tab=[{"fields": ["item"]}])
    back = named(LOAN, id="Return", key="RT", label="Return", plural="Returns", screens={"create": "hand-in"})
    write(d, screens=[hand, with_shelf(named(INTAKE, id="visit-desk"))], types=[back, with_shelf(visit)])
    hub.review_pack(M(hub, "lee"))
    got = hub.upgrade_pack(M(hub, "kai"))
    assert {"screen hand-in", "type Return"} <= set(got["added"]) and shown(hub, "Return") == ["item"]
    assert got["changed"] == ["screen visit-desk", "type Visit"] and got["proposed"] == []
    assert shown(hub, "Visit") == ["item", "borrower", "shelf"]


def test_the_base_organization_brings_no_screens(tmp_path):
    (tmp_path / "base.json").write_text("{}")
    (tmp_path / "screens").mkdir()
    with pytest.raises(ValueError, match="screens/ is not allowed there"):
        packmod.check_base_dir(tmp_path)
