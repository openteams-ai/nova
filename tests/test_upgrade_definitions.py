"""What an upgrade does to the definitions in force (``nova/upgrades.py``): the version's come into force with it, for its review is their
approval; what the organization chose for itself stays, and the version's text waits beside it.

The organization is "harbour" with the module loans (tests/test_screens_shipped.py)."""
import json

import pytest

import defs
from conftest import M
from nova import approved, cli, specifications
from nova.hub import Invalid
from nova.web.server import App
from test_definitions_elsewhere import asks
from test_module_kept import _overlay, _put_in, mods  # noqa: F401 - a fixture
from test_screens_shipped import INTAKE, LOAN, hub, in_force, named, ship, shown, upgrade, with_shelf, write  # noqa: F401 - hub is a fixture

NOTED = named(LOAN, id="Rental", key="RN", label="Rental", plural="Rentals", extends="Loan", field=[], title="{note}", screens={})
PLAIN = named(LOAN, field=[f for f in LOAN["field"] if f["name"] != "note"])


def ours(hub, doc, kind="type"):  # noqa: F811
    """The organization's own version of it, in force."""
    hub.approve(M(hub, "lee"), kind, doc["id"], hub.propose(kind, M(hub, "kai"), json.dumps(doc))["version"])


def test_the_reviewer_is_told_what_each_changed_definition_changes(hub, mods, capsys):  # noqa: F811
    ours(hub, named(LOAN, id="Repair", key="RP", label="Repair", plural="Repairs", screens={}))
    ship(mods, "2", [with_shelf(LOAN)], [with_shelf(INTAKE)])
    page = asks(App(hub, dev=True), "lee", "/modules/loans")[1]
    changed = page.partition("Changed: in force with the upgrade")[2]
    assert "type Loan" in changed and "New field Shelf (required" in changed and "It shows shelf too." in changed
    cli.main(["--state", str(hub.state_dir), "module", "plan", "loans"])
    assert "New field Shelf (required" in capsys.readouterr().out
    assert _put_in(hub, "loans")["changed"] == ["screen loans-intake", "type Loan"]


def test_a_version_whose_own_definitions_do_not_fit_one_another_leaves_nothing(hub, mods):  # noqa: F811
    before = hub.db.events.count({})
    ship(mods, "2", [with_shelf(LOAN)], [INTAKE])
    with pytest.raises(Invalid, match="the type Loan would have problems") as err:
        _put_in(hub, "loans")
    assert any("shelf is required on Loan" in p for p in err.value.problems)
    assert hub.module_version("loans") == "1" and not hub.record_type("Loan").field("shelf")
    since = [e["action"] for e in hub.db.events.find({}, sort="seq")][before:]
    assert sorted(since) == ["approval.owners_told", "module.code_approved"]   # its review, and nothing of the upgrade


def test_a_type_waits_that_would_leave_one_of_the_organization_s_unread(hub, mods):  # noqa: F811
    ours(hub, NOTED)
    got = upgrade(hub, mods, "2", [PLAIN])
    assert set(got) == {("type", "Loan")} and hub.record_type("Rental") and hub.record_type("Loan").field("note")
    assert "Rental would no longer hold" in hub.db.type_versions.get(f"Loan@{got['type', 'Loan']}")["note"]


def test_a_screen_waits_that_a_space_shows_on_a_type_of_the_organization_s_own(hub, mods):  # noqa: F811
    ours(hub, named(LOAN, id="Repair", key="RP", label="Repair", plural="Repairs", screens={}))
    approved.put(hub, [(specifications.SCREENS, "desk", {"name": "Front desk", "screens": [
        {"type": "Repair", "action": "create", "screen": "loans-intake"}]})])
    got = upgrade(hub, mods, "2", [with_shelf(LOAN)], [with_shelf(INTAKE)])
    assert set(got) == {("type", "Loan"), ("screen", "loans-intake")} and shown(hub) == ["item", "borrower"]
    note = hub.db.screen_versions.get(f"loans-intake@{got['screen', 'loans-intake']}")["note"]
    assert "a screen specification gives it to a type that can't show it" in note and "Front desk" not in note   # read by others than its author


def test_a_type_waits_that_a_space_shows_on_a_screen_with_what_it_drops(hub, mods):  # noqa: F811
    ours(hub, {"id": "noted", "title": "What we noted", "tab": [{"label": "Loan", "fields": ["note"]}]}, "screen")
    approved.put(hub, [(specifications.SCREENS, "desk", {"name": "Front desk", "screens": [{"type": "Loan", "action": "view", "screen": "noted"}]})])
    got = upgrade(hub, mods, "2", [PLAIN])
    assert set(got) == {("type", "Loan")} and hub.record_type("Loan").field("note")
    note = hub.db.type_versions.get(f"Loan@{got['type', 'Loan']}")["note"]
    assert "the screen What we noted, which a screen specification gives it" in note and "Front desk" not in note


def test_a_proposal_the_next_version_replaces_is_closed(hub, mods):  # noqa: F811
    ours(hub, NOTED)
    [(_, v)] = upgrade(hub, mods, "2", [PLAIN]).items()
    ours(hub, named(NOTED, title="{item}"))
    assert upgrade(hub, mods, "3", [named(PLAIN, summary="What is lent.")]) == {}
    row = hub.db.type_versions.get(f"Loan@{v}")
    assert row["status"] == "withdrawn" and row["replaced_by"] == hub._active_row("type", "Loan")["version"]
    assert not hub.record_type("Loan").field("note") and hub.waiting_approvals(M(hub, "lee")) == []


def test_what_the_organization_declined_is_proposed_again_and_never_put_in_force(hub, mods):  # noqa: F811
    ours(hub, NOTED)
    [(_, v)] = upgrade(hub, mods, "2", [PLAIN]).items()
    hub.withdraw(M(hub, "lee"), "type", "Loan", v, "we write notes")
    ours(hub, named(NOTED, title="{item}"))   # nothing is in its way any more but that they said no
    assert set(upgrade(hub, mods, "3", [named(PLAIN, summary="What is lent.")])) == {("type", "Loan")}
    assert hub.record_type("Loan").field("note")


def test_an_overlay_s_next_version_puts_its_own_over_a_module_s_definition(hub, mods, tmp_path):  # noqa: F811
    def next_version(n, **docs):
        write(_overlay(tmp_path), **docs)
        defs.edit(_overlay(tmp_path) / "pack", lambda d: d["organization"].update(version=n, requires=["kit", "loans"]))
        hub.review_pack(M(hub, "lee"), str(_overlay(tmp_path)))
        return hub.upgrade_pack(M(hub, "kai"))
    turned = named(INTAKE, tab=[{"label": "Who", "fields": ["borrower", "item"]}])
    assert next_version("2", screens=[turned])["changed"] == ["screen loans-intake"] and shown(hub) == ["borrower", "item"]
    assert [(o["kind"], o["id"], o["newer"]) for o in hub.overlay_overrides()] == [("screen", "loans-intake", False)]
    assert upgrade(hub, mods, "2", screens=[named(INTAKE, title="Intake")]) == {} and shown(hub) == ["borrower", "item"]
    # one the organization changed itself is not written over by its overlay either
    ours(hub, named(LOAN, summary="As we say it."))
    out = next_version("3", types=[named(LOAN, summary="As the overlay says it.")])
    assert [(p["kind"], p["id"]) for p in out["proposed"]] == [("type", "Loan")] and out["changed"] == []
    assert hub.record_type("Loan").summary == "As we say it." and in_force(hub) == 2
