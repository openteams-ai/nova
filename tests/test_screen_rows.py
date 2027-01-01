"""A shipped screen says what it is shown for (``"as"``), and Nova puts that line into its Standard screen specification when
the screen arrives (#766): once, never over a line that is there, and not again after a person took it out. The module loans is
the one of ``test_screens_shipped.py``, its type without a word of any screen."""
import json

import pytest

import specs
from conftest import M, remove_module
from nova.hub import Invalid
from specs import RECORDS, SCREENS, approve, change, draft, space
from test_module_kept import shipped_modules
from test_screens_shipped import INTAKE, LOAN, ship

STANDARD = f"{SCREENS}/standard"
BARE = {k: v for k, v in LOAN.items() if k != "screens"}
PLACED = {**BARE, "owner": ["Space"]}
SAID = {**INTAKE, "for": "Loan", "as": ["create"], "tab": [{"label": "Tool", "fields": ["item", "borrower", "owned_by"]}]}


@pytest.fixture
def mods(hub, tmp_path, monkeypatch):
    """Once the workshop is open: the modules that come with Nova are a folder this test writes the loans into."""
    return shipped_modules(tmp_path, monkeypatch)


def put_in(hub, mid="loans"):
    """The module as it is on disk, its code approved by one policy owner and put in by another."""
    hub.approve_module_code(M(hub, "amara"), mid)
    how = hub.upgrade_module if mid in hub.installed_modules() else hub.install_module
    return how(M(hub, "rana"), mid)


def rows(hub) -> list[tuple]:
    return [(r["type"], r.get("action"), r["screen"]) for r in hub.records.read(SCREENS, "standard").get("screens") or ()
            if r["type"] == "Loan"]


def shown_on(hub, name="create") -> list | None:
    sc = hub.screen_for(hub.record_type("Loan"), name)
    return sc and sc.fields


@pytest.fixture
def shop(hub, mods):

    specs.lending(hub)   # (something is kept in spaces, so there is a screen specification)
    ship(mods, types=[PLACED], screens=[SAID])
    put_in(hub)
    return hub


def test_a_module_s_screen_is_named_in_standard_when_it_is_installed(shop):
    assert rows(shop) == [("Loan", "create", "loans-intake")]
    assert shown_on(shop) == ["item", "borrower", "owned_by"] and shop.record_type("Loan").shared_screens == {}
    assert shop.verify()["problems"] == []


def test_a_line_a_person_took_out_does_not_come_back(shop, mods):
    change(shop, STANDARD, screens=[r for r in shop.records.read(SCREENS, "standard")["screens"] if r["type"] != "Loan"])
    approve(shop, STANDARD)
    ship(mods, "2", types=[PLACED], screens=[{**SAID, "title": "Intake"}])
    put_in(shop)
    shop.keep_own_types()
    assert rows(shop) == [] and shown_on(shop) is None


def test_a_change_of_standard_that_waits_keeps_waiting_with_the_line_in_it(hub, mods):

    specs.lending(hub)
    change(hub, STANDARD, about="Ours, as we are writing it")
    ship(mods, types=[PLACED], screens=[SAID])
    put_in(hub)
    now = hub.records.read(SCREENS, "standard")
    assert now["status"] == "draft" and now["about"] == "Ours, as we are writing it" and rows(hub) == [("Loan", "create", "loans-intake")]
    assert shown_on(hub) == ["item", "borrower", "owned_by"]   # in force without the change
    approve(hub, STANDARD)
    assert rows(hub) == [("Loan", "create", "loans-intake")]


def test_a_screen_a_person_proposes_puts_nothing_into_standard(shop):
    shop.approve(M(shop, "amara"), "screen", "loans-intake", shop.propose("screen", M(shop, "rana"), json.dumps(
        {**SAID, "as": ["create", "edit"]}))["version"])
    shop.keep_own_types()
    assert rows(shop) == [("Loan", "create", "loans-intake")]


def test_a_module_with_such_a_screen_can_be_taken_out(shop):

    remove_module(shop, M(shop, "amara"), "loans")
    assert rows(shop) == [] and "loans" not in shop.installed_modules()


def test_what_a_screen_is_shown_for_needs_a_type(hub):
    with pytest.raises(Invalid) as no:
        hub.propose("screen", M(hub, "rana"), json.dumps({k: v for k, v in SAID.items() if k != "for"}))
    assert any("says which type too" in p for p in no.value.problems)


def test_a_module_whose_screen_cannot_be_shown_as_it_says_is_not_installed(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[PLACED], screens=[{**SAID, "tab": INTAKE["tab"]}])
    with pytest.raises(Invalid) as no:
        put_in(hub)
    assert any("owned_by is required on Loan" in p for p in no.value.problems), no.value.problems
    assert "loans" not in hub.installed_modules()


DRAWN = {**PLACED, "screen": [
    {"id": "register", "on": ["create", "edit"], "tab": [{"label": "Tool", "fields": ["item", "borrower", "owned_by"]},
                                                        {"label": "More", "fields": ["note"]}]},
    {"id": "view", "tab": [{"label": "Where", "fields": ["owned_by", "item"]}]}]}


def pages(hub, *recs) -> dict:
    rt = hub.record_type("Loan")
    return {(i, name): (sc := hub.screen_for(rt, name, rec)) and sc.tabs for i, rec in enumerate(recs) for name in ("create", "edit", "view")}


def test_what_a_module_s_type_no_longer_draws_is_on_the_same_forms_in_every_space(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[DRAWN], screens=[])
    put_in(hub)
    records = approve(hub, draft(hub, RECORDS, name="Shed's own"))
    own = approve(hub, draft(hub, SCREENS, name="Own", record_specification={"reference": records}))
    spaces = [space(hub, "Yard"), space(hub, "Shed", record_specification=records, screen_specification=own)]
    recs = [{"resourceType": "Loan", "owned_by": {"reference": s}} for s in spaces] + [None]
    before = pages(hub, *recs)
    assert [t["label"] for t in before[0, "create"]] == ["Tool", "More"] and before[1, "view"]
    # the next version ships one of the two as a screen of its own; the other is made one by the upgrade
    form = {"id": "loans-intake", "title": "Register", "for": "Loan", "as": ["create", "edit"], "shows": False, "tab": DRAWN["screen"][0]["tab"]}
    ship(mods, "2", types=[PLACED], screens=[form])
    put_in(hub)
    assert hub.record_type("Loan").screens == {}
    assert pages(hub, *recs) == before
    assert hub.screen_for(hub.record_type("Loan"), "create", recs[1]).id == "loans-intake"
    assert hub.screen_for(hub.record_type("Loan"), "view", recs[1]).id == "loan-view"
    assert hub.verify()["problems"] == []


def test_a_type_that_still_says_its_own_screen_keeps_it_though_a_module_ships_one(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[DRAWN], screens=[SAID])
    put_in(hub)
    assert rows(hub) == []
    assert [t["label"] for t in hub.screen_for(hub.record_type("Loan"), "create").tabs] == ["Tool", "More"]
