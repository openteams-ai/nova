"""The screen of cards beside a record's page (#770): a screen definition given under the name "beside", whose widgets stand after the
record's content. A module ships one, Nova names it in every screen specification, and it holds for the kinds under a type until a line
of their own says otherwise. The module loans is the one of ``test_screens_shipped.py``."""
import pytest

import specs
from conftest import M
from nova.hub import Invalid
from nova.web import screen_kind
from specs import SCREENS, approve, change, draft, space
from test_module_added_pages import _get
from test_screen_rows import PLACED, in_it, mods, own_specification, put_in, rows  # noqa: F401 - mods is a fixture
from test_screens_shipped import ship

STANDARD = f"{SCREENS}/standard"
BIG = {"id": "BigLoan", "key": "BIG", "label": "Big loan", "plural": "Big loans", "extends": "Loan"}
LENT = {**PLACED, "scheme": "workshop-service"}   # which who makes spaces may write


def beside(sid="loans-beside", of="Loan", *widgets, **more):
    return {"id": sid, "title": sid, "for": of, "shows": True, "as": ["beside"], **more,
            "tab": [{"label": "Beside", "fields": list(widgets or [{"widget": "details", "title": "Who has it", "fields": ["borrower"]}])}]}


@pytest.fixture
def shop(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[LENT, BIG], screens=[beside()])
    put_in(hub)
    return hub


def a_record(hub, kind="Loan", **fields) -> str:
    return f"{kind}/{hub.create_record(M(hub, 'noor'), kind, {'item': 'Drill', 'owned_by': {'reference': space(hub)}, **fields})['id']}"


def page(hub, ref: str) -> str:
    return _get(hub, "noor", f"/records/{ref}")


def test_a_module_s_screen_stands_beside_the_pages_of_its_type_and_of_the_kinds_under_it(shop):
    for kind in ("Loan", "BigLoan"):
        got = page(shop, a_record(shop, kind, borrower="Marc Roy"))
        assert '<div class="rec-cards"><section class="side-block">' in got and "Who has it" in got and "Marc Roy" in got


def test_a_card_with_nothing_to_say_is_not_there_its_title_neither(shop):
    assert "Who has it" not in page(shop, a_record(shop))


def test_a_kind_s_own_line_says_another(shop, mods):  # noqa: F811
    own = beside("loans-big", "BigLoan", {"widget": "details", "title": "What it is", "fields": ["item"]})
    ship(mods, "2", types=[LENT, BIG], screens=[beside(), own])
    put_in(shop)
    got = page(shop, a_record(shop, "BigLoan", borrower="Marc Roy"))
    assert "What it is" in got and "Who has it" not in got
    assert "Who has it" in page(shop, a_record(shop, borrower="Marc Roy"))


def test_every_screen_specification_there_is_takes_the_line_and_one_taken_out_drops_the_cards_there(hub, mods):  # noqa: F811
    specs.lending(hub)
    own = own_specification(hub)
    ship(mods, types=[LENT], screens=[beside()])
    put_in(hub)
    line = ("Loan", "beside", "loans-beside")
    assert line in rows(hub) and in_it(hub, own) == [line]
    picked = space(hub, "Shed", screen_specification=own)
    ref = f"Loan/{hub.create_record(M(hub, 'noor'), 'Loan', {'item': 'Saw', 'borrower': 'Marc Roy', 'owned_by': {'reference': picked}})['id']}"
    assert "Who has it" in page(hub, ref)
    change(hub, own, screens=[r for r in hub.records.read(*own.split("/"))["screens"] if r["action"] != "beside"])
    approve(hub, own)
    assert "Who has it" not in page(hub, ref)


def test_the_page_does_not_draw_a_card_it_places_itself(hub, mods):  # noqa: F811
    specs.lending(hub)
    widget = {"widget": "details", "title": "Who has it", "fields": ["borrower"]}
    view = {"id": "loans-page", "title": "Loan page", "for": "Loan", "shows": True, "as": ["view"],
            "tab": [{"label": "Details", "fields": ["item", widget]}]}
    ship(mods, types=[LENT], screens=[beside(), view])
    put_in(hub)
    assert page(hub, a_record(hub, borrower="Marc Roy")).count("Who has it") == 1


def test_a_field_beside_the_page_is_refused(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[LENT], screens=[beside("loans-beside", "Loan", "borrower")])
    hub.approve_module_code(M(hub, "amara"), "loans")
    with pytest.raises(Invalid) as no:
        hub.install_module(M(hub, "rana"), "loans")
    assert "holds widgets only" in str(getattr(no.value, "problems", no.value))


def test_a_list_with_no_row_draws_nothing_and_one_with_a_row_does(hub, mods):  # noqa: F811
    specs.lending(hub)
    chit = {"id": "Chit", "key": "CHIT", "label": "Chit", "plural": "Chits", "scheme": "workshop-service", "title": "{words}",
            "field": [{"name": "words", "label": "Words", "required": True}, {"name": "loan", "label": "Loan", "type": "reference", "target": ["Loan"]}]}
    ship(mods, types=[LENT, chit], screens=[beside("loans-beside", "Loan", {"widget": "list", "type": "Chit", "via": "loan", "title": "Its chits"})])
    put_in(hub)
    ref = a_record(hub)
    assert "Its chits" not in page(hub, ref)
    hub.create_record(M(hub, "noor"), "Chit", {"words": "Handed back", "loan": {"reference": ref}})
    got = page(hub, ref)
    assert "Its chits" in got and "Handed back" in got


def test_a_widget_with_when_is_there_while_it_holds_of_the_record(hub, mods):  # noqa: F811
    specs.lending(hub)
    widget = {"widget": "details", "title": "Who has it", "fields": ["borrower"], "when": "record.note == 'out'"}
    ship(mods, types=[LENT], screens=[beside("loans-beside", "Loan", widget)])
    put_in(hub)
    assert "Who has it" not in page(hub, a_record(hub, borrower="Marc Roy", note="back"))
    assert "Who has it" in page(hub, a_record(hub, borrower="Marc Roy", note="out"))


@pytest.mark.parametrize("when, words", [("record.nothing == 1", "has no field 'nothing'"), ("record.note ==", "when is a condition")])
def test_a_when_that_cannot_be_asked_is_refused(hub, mods, when, words):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[LENT], screens=[beside("loans-beside", "Loan", {"widget": "details", "title": "Who", "fields": ["borrower"], "when": when})])
    hub.approve_module_code(M(hub, "amara"), "loans")
    with pytest.raises(Invalid) as no:
        hub.install_module(M(hub, "rana"), "loans")
    assert words in str(getattr(no.value, "problems", no.value)) + str(no.value)


def test_a_when_may_ask_the_stage_of_a_record_s_workflow(hub, mods):  # noqa: F811
    specs.lending(hub)
    ship(mods, types=[LENT], screens=[beside("loans-beside", "Loan", {"widget": "details", "fields": ["borrower"], "when": "record.stage == 'out'"})])
    put_in(hub)
    assert ("Loan", "beside", "loans-beside") in rows(hub)


def test_a_field_given_another_name_is_called_by_it_in_a_when():
    sc = {"tab": [{"fields": [{"widget": "details", "fields": ["note"], "when": "record.note == 'out' and record.at_start"}]}]}
    [one] = screen_kind._renamed(sc, {"note": "remarks"})["tab"][0]["fields"]
    assert one["fields"] == ["remarks"] and one["when"] == "record.remarks == 'out' and record.at_start"
