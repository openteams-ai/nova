"""A shipped screen says what it is shown for (``"as"``), and Nova puts that line into its Standard screen specification when
the screen arrives (#766): once, never over a line that is there, and not again after a person took it out. The module loans is
the one of ``test_screens_shipped.py``, its type without a word of any screen."""
import json
import re
from urllib.parse import urlencode

import pytest

import specs
from conftest import M, remove_module
from nova.hub import Invalid
from specs import RECORDS, SCREENS, approve, change, draft, space
from nova.web.server import App
from test_module_added_pages import _get
from test_module_kept import shipped_modules
from test_suggested_lines import _at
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


def test_a_screen_a_module_s_type_draws_can_still_be_made_one_of_its_own(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[DRAWN], screens=[SAID])
    put_in(hub)
    assert 'formaction="/define/types/Loan/make-screen"' in _get(hub, "rana", "/define/types/Loan/edit")


def own_specification(hub) -> str:
    """A screen specification of a space's own, beside Standard."""
    records = approve(hub, draft(hub, RECORDS, name="Shed's own"))
    return approve(hub, draft(hub, SCREENS, name="Shed screens", record_specification={"reference": records}))


def in_it(hub, ref) -> list[tuple]:
    return [(r["type"], r.get("action"), r["screen"]) for r in hub.records.read(*ref.split("/")).get("screens") or () if r["type"] == "Loan"]


def test_the_install_page_offers_the_other_screen_specifications_and_puts_the_screens_into_the_ticked(hub, mods):  # noqa: F811
    specs.lending(hub)
    own, other = own_specification(hub), approve(hub, draft(hub, SCREENS, name="Left alone"))
    ship(mods, types=[PLACED], screens=[SAID])
    hub.approve_module_code(M(hub, "amara"), "loans")
    page = _get(hub, "rana", "/modules/loans")
    assert "Screens for the new record types" in page and "Loan: A new one" in page
    assert set(re.findall(r'name="screens_in" value="([^"]+)" checked', page)) == {own, other}
    sent = [("name", "loans"), ("screens_in", own), *((k, v) for k, v in re.findall(
        r'<input type="hidden" name="(digest|settings_digest)" value="([^"]*)"', page))]
    code, _, said = App(hub, dev=True).handle("POST", "/modules", _at(hub, "rana", **{"content-type": "application/x-www-form-urlencoded"}),
                                              urlencode(list(dict(sent).items())).encode())
    assert code == 303, re.sub(r"<[^>]+>|\s+", " ", said.decode().split("<main", 1)[-1])[:600]
    assert rows(hub) == in_it(hub, own) == [("Loan", "create", "loans-intake")] and in_it(hub, other) == []
    remove_module(hub, M(hub, "amara"), "loans")   # what Nova wrote there goes with the module, as in Standard
    assert in_it(hub, own) == [] and rows(hub) == []


def test_a_specification_that_is_not_offered_is_refused_and_nothing_is_installed(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[PLACED], screens=[SAID])
    hub.approve_module_code(M(hub, "amara"), "loans")
    with pytest.raises(Invalid, match="Standard isn't among"):
        hub.install_module(M(hub, "rana"), "loans", screens_in=[STANDARD])
    assert "loans" not in hub.installed_modules()


def test_an_upgrade_offers_only_what_it_brings_anew(shop, mods):
    assert shop.module_plan("loans")["screens"] == []
    own = own_specification(shop)
    ship(mods, "2", types=[PLACED], screens=[{**SAID, "as": ["create", "edit"]}])
    assert [r["action"] for r in shop.module_plan("loans")["screens"]] == ["edit"]
    shop.approve_module_code(M(shop, "amara"), "loans")
    shop.upgrade_module(M(shop, "rana"), "loans", screens_in=[own])
    assert in_it(shop, own) == [("Loan", "edit", "loans-intake")]


def test_a_screen_specification_written_later_starts_with_standard_s_lines(shop):
    for query in ("", f"?record_specification={approve(shop, draft(shop, RECORDS, name='All'))}"):
        page = _get(shop, "rana", f"/records/{SCREENS}/new{query}")
        assert 'value="loans-intake" selected' in page, query
    listed = approve(shop, draft(shop, RECORDS, name="No loans", offers="listed",
                                 types=[{"type": "EquipmentLoan"}]))
    assert 'value="loans-intake" selected' not in _get(shop, "rana", f"/records/{SCREENS}/new?record_specification={listed}")


def test_standard_s_own_form_offers_the_types_nothing_is_kept_of(shop):
    loose = next(t for t in shop.screen_types() if t not in shop.kept_in_spaces())
    label = shop.record_type(loose).label
    page = _get(shop, "rana", f"/records/{STANDARD}?edit=1")
    assert f"<b>{label}</b>" in page and "Not a type of record a space may hold" not in page
    assert f"<b>{label}</b>" not in _get(shop, "rana", f"/records/{SCREENS}/new")


@pytest.mark.parametrize("denied, words", [(("view", "edit"), "a screen specification isn't among"),
                                           (("edit",), "the screen specification Shed screens isn't among")])
def test_a_specification_the_installer_may_not_open_or_change_is_not_written(hub, mods, monkeypatch, denied, words):  # noqa: F811
    specs.lending(hub)
    own = own_specification(hub)
    ship(mods, types=[PLACED], screens=[SAID])
    hub.approve_module_code(M(hub, "amara"), "loans")
    real = type(hub).may   # (who may open or change one of the two alone: the answer to this one question)
    monkeypatch.setattr(type(hub), "may", lambda self, who, act, what, *a, **k: not (what == own and act in denied) and real(self, who, act, what, *a, **k))
    with pytest.raises(Invalid, match=words):
        hub.install_module(M(hub, "rana"), "loans", screens_in=[own])
    assert "loans" not in hub.installed_modules() and in_it(hub, own) == []
    assert "screens_in" not in _get(hub, "rana", "/modules/loans")
