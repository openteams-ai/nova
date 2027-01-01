"""What a type asks its records' pages to add up over everything under them (``totals``, #551): what may be asked, and what is counted."""
import json
from decimal import Decimal

import pytest

from conftest import limit_field
from nova import schema
from test_under_a_record import WORK, approve, page, section, words, yard  # noqa: F401 (yard is a fixture)
from yardspace import BASIN, FAULT, make

HOURS = {"name": "hours", "label": "Hours", "type": "decimal", "scale": 1, "unit": "h"}


def problems(totals) -> str:
    with pytest.raises(schema.DefinitionError) as refused:
        schema.parse(json.dumps({**BASIN, "totals": totals}))
    return " | ".join(refused.value.problems)


# ------------------------------------------------------------------------------------------------ what may be asked
def test_a_total_is_a_label_and_the_sum_the_least_or_the_most_of_one_field():
    rt = schema.parse(json.dumps({**BASIN, "totals": [{"label": "Hours", "measure": "sum(hours)"}, {"label": "Last due", "measure": "max(due)"}]}))
    assert rt.totals == [{"label": "Hours", "fn": "sum", "field": "hours"}, {"label": "Last due", "fn": "max", "field": "due"}]
    for measure in ("avg(hours)", "sum(hours - spare)", "sum(lines.*.hours)", "hours", None):
        assert "totals 1: measure is sum(field), min(field) or max(field)" in problems([{"label": "Hours", "measure": measure}]), measure
    assert "totals 1: label says what the total is" in problems([{"measure": "sum(hours)"}])
    assert 'unknown key "mesure" (did you mean "measure"?)' in problems([{"label": "Hours", "mesure": "sum(hours)"}])
    assert "totals: a list of tables" in problems("sum(hours)")


# ------------------------------------------------------------------------------------------------ what is added up
@pytest.fixture
def timed(yard):  # noqa: F811
    """The yard with hours on its chores and faults, faults also in days' work, and a basin that adds them up."""
    hub, ids = yard
    approve(hub, {**WORK, "field": [*WORK["field"], HOURS]})
    approve(hub, {**FAULT, "field": [*FAULT["field"], HOURS]})
    approve(hub, {**BASIN, "totals": [{"label": "Hours", "measure": "sum(hours)"}, {"label": "Last due", "measure": "max(due)"},
                                      {"label": "First seen", "measure": "min(seen)"}, {"label": "Cost", "measure": "sum(cost)"}]})
    make(hub, "Chore", "Coil the ropes", ids["Harbour"], hours="1.5", due="2026-12-01")
    make(hub, "Chore", "Grease the winch", ids["Shelf"], hours="2.0", due="2026-12-20")
    make(hub, "Fault", "Loose plank", ids["Shelf"], hours="0.5", seen="2026-12-04T02:00:00Z")   # still the 3rd in the yard
    make(hub, "Fault", "Split oar", ids["Shelf"], seen="2026-12-04T09:00:00Z")
    return hub, ids


def added(hub, who: str, r: str) -> dict:
    return {x["label"]: (x["values"], x["partial"]) for x in hub.under(hub.member(who), r).totals}


def test_a_total_is_over_every_level_and_every_type_that_has_the_field(timed):
    hub, ids = timed
    got = added(hub, "una", ids["Harbour"])
    assert got["Hours"] == ({"h": Decimal("4.0")}, False) and got["Last due"] == ({None: "2026-12-20"}, False)
    assert got["First seen"][0] == {None: "2026-12-03"} and got["Cost"] == ({}, False)
    assert added(hub, "una", ids["Shelf"]) == {}   # a locker asks for none
    said = words(section(page(hub, "una", ids["Harbour"])))
    assert "Hours 4.0 h Last due 2026-12-20 First seen 2026-12-03" in said and "Cost" not in said   # nobody has one: it is not shown


def test_numbers_of_different_units_are_not_added_to_each_other(timed):
    hub, ids = timed
    approve(hub, {**FAULT, "field": [*FAULT["field"], {**HOURS, "unit": "days"}]})
    assert added(hub, "una", ids["Harbour"])["Hours"][0] == {"h": Decimal("3.5"), "days": Decimal("0.5")}
    assert "Hours 0.5 days, 3.5 h " in words(section(page(hub, "una", ids["Harbour"])))


def test_a_value_the_reader_may_not_read_is_left_out_and_the_total_says_so(timed):
    hub, ids = timed
    approve(hub, {**FAULT, "field": [*FAULT["field"], HOURS]})
    limit_field(hub, "Fault", "hours", "berths")
    assert added(hub, "una", ids["Harbour"])["Hours"] == ({"h": Decimal("4.0")}, False)
    assert added(hub, "kit", ids["Harbour"])["Hours"] == ({"h": Decimal("3.5")}, True)
    assert "Hours 3.5 h without what is kept from you" in words(section(page(hub, "kit", ids["Harbour"])))


def test_what_was_put_aside_is_not_in_a_total(timed):
    hub, ids = timed
    approve(hub, {**FAULT, "field": [*FAULT["field"], HOURS], "lifecycle": {**FAULT["lifecycle"], "gone": ["dropped"]}})
    rot = make(hub, "Fault", "Dry rot", ids["Harbour"], hours="8.0", seen="2026-12-01T12:00:00Z")
    assert added(hub, "una", ids["Harbour"])["Hours"][0] == {"h": Decimal("12.0")}
    hub.move_record(hub.member("una"), rot, "dropped", comment="Seen twice.")
    got = added(hub, "una", ids["Harbour"])
    assert got["Hours"][0] == {"h": Decimal("4.0")} and got["First seen"][0] == {None: "2026-12-03"}


def test_a_draft_s_numbers_are_added_up_only_for_who_is_shown_the_draft(timed):
    """Undo: ``_as_added`` out of ``Hub.under``, so that what is stored is added up."""
    hub, ids = timed
    approve(hub, {"id": "Method", "key": "MTD", "label": "Method", "scheme": "berths", "title": "{name}", "owner": ["Basin", "Locker"],
                  "field": [{"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in"}, HOURS, {"name": "due", "type": "date"},
                            {"name": "state", "type": "choice", "choices": ["draft", "issued"]}],
                  "lifecycle": {"field": "state", "initial": "draft", "in_use": "issued", "transition": [
                      {"from": ["draft"], "to": "issued"}, {"from": ["issued"], "to": "draft"}]}})
    splice = make(hub, "Method", "Splice a rope", ids["Shelf"], hours="1.0", due="2026-12-21")
    was = added(hub, "bo", ids["Harbour"])   # bo reads the scheme berths, and writes nothing in it
    assert was["Hours"][0] == {"h": Decimal("5.0")} and was["Last due"][0] == {None: "2026-12-21"}
    hub.move_record(hub.member("una"), splice, "issued")
    hub.move_record(hub.member("una"), splice, "draft")
    hub.update_record(hub.member("una"), splice, {"hours": "6.0", "due": "2027-01-15"})
    now = added(hub, "una", ids["Harbour"])
    assert now["Hours"][0] == {"h": Decimal("10.0")} and now["Last due"][0] == {None: "2027-01-15"}
    assert added(hub, "bo", ids["Harbour"]) == was
