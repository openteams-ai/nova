"""What the record type form draws, reads back and refuses, with no organization behind it (tests/type_desk.py): a field a type has
from the type above it changed for this type only, and what a field holds (#549)."""

import json
import re

import pytest

from test_type_form import _from
from type_desk import Desk, controls, filled, row, ticks

ENTRY = {"id": "LogEntry", "label": "Log entry", "plural": "Log entries", "extends": "Page", "key": "LOG", "scheme": "plain",
         "field": [{"name": "due", "type": "date"}]}
TRIP = {"id": "Trip", "label": "Trip", "plural": "Trips", "key": "TRIP", "scheme": "plain", "field": [
    {"name": "title", "required": True}, {"name": "size", "label": "Size", "type": "choice", "choices": ["small", "medium", "large"]},
    {"name": "on", "type": "date", "default": "today"}, {"name": "cost", "type": "decimal", "scale": 2},
    {"name": "status", "type": "choice", "choices": ["open", "done"]}, {"name": "after", "type": "reference", "target": ["Trip"]}],
    "lifecycle": {"field": "status", "initial": "open", "transition": [{"from": ["open"], "to": "done"}]}}
TOUR = {"id": "Tour", "extends": "Trip", "label": "Tour", "plural": "Tours"}
ACCEPTED = "Nova accepts this"


# ---- an inherited field changed for this type only
def test_page_s_title_and_keeper_are_relabelled_in_the_form_and_the_text_holds_only_that():
    desk = Desk()
    page = desk.press(controls(desk.show(ENTRY)), "change-field:title")
    title = row(page, 1)
    assert "<b>2. Title</b>" in title and "Left blank: Title, as Page has it." in title and "Leave it as Page has it" in title
    assert re.search(r'<input name="f\.1\.label" value="" id="b-f1-label"[^>]* autofocus', title) and "<details open>" in title
    # its name and kind are words, and Page's own rule stays on
    assert 'name="f.1.type"' not in title and '<input name="f.1.name"' not in title and "<code>title</code>: Short text, as Page has it" in title
    assert re.search(r'<input type="checkbox" class="switch" checked disabled> Required', title) and "Page requires it." in title
    assert not any(c in title for c in ("Decimal places", "What people name a record by", "Add choices", "Add a column", "Points at"))
    page = desk.press(filled(controls(page), f_1_label="Subject"), "change-field:keeper")
    keeper = row(page, 2)
    assert "Left blank: Owner, as Page has it." in keeper and "Page requires it." not in keeper
    form = filled(controls(page), f_2_label="Assignee")
    assert [name for _, name, _ in _from(desk.press(form, "form"))] == ["body", "parent", "made_from"]
    doc = {**ENTRY, "field": [*ENTRY["field"], {"name": "title", "label": "Subject"}, {"name": "keeper", "label": "Assignee"}]}
    assert ACCEPTED in desk.press(form, "check") and desk.text(form) == doc
    rt = Desk(doc).types["LogEntry"]
    assert (rt.field("title")["label"], rt.field("title")["required"], rt.field("keeper")["type"]) == ("Subject", True, "member")
    # left as Page has it: the text is as it was before
    page = desk.press(controls(desk.press(form, "del-field:2")), "del-field:1")
    assert desk.text(controls(page)) == ENTRY


def test_an_inherited_field_made_required_and_moved_first_is_so_in_the_type_and_the_keyboard_follows_it():
    desk = Desk()
    form = controls(desk.show(ENTRY))
    for name in ("parent", "title"):
        form = controls(desk.press(form, f"change-field:{name}"))
    page = desk.press([*form, ("f.1.required", "1")], "up-field:2")
    assert re.search(r'id="b-f1-up"[^>]* autofocus', page), "the keyboard stays on the button of the field it moved"
    page = desk.press(controls(page), "up-field:1")
    assert 'id="b-f0-up"' not in page and re.search(r'id="b-f0-down"[^>]* autofocus', page), "first now: its other button"
    form = controls(page)
    assert ACCEPTED in desk.press(form, "check")
    doc = desk.text(form)
    assert doc["field"] == [{"name": "title"}, {"name": "due", "type": "date"}, {"name": "parent", "required": True}]
    rt = Desk(doc).types["LogEntry"]
    assert [f["name"] for f in rt.fields][:3] == ["title", "due", "parent"] and rt.field("parent")["required"]


def test_a_kind_unticks_a_choice_of_its_parent_and_all_ticked_writes_nothing():
    desk = Desk(TRIP)
    page = desk.press(controls(desk.show(TOUR)), "change-field:size")
    form = controls(page)
    assert ticks(page, "f.0.choices") == [("small", "small", True), ("medium", "medium", True), ("large", "large", True)]
    assert desk.text(form)["field"] == [{"name": "size"}]
    fewer = [p for p in form if p != ("f.0.choices", "medium")]
    page = desk.press(fewer, "check")
    assert ACCEPTED in page and ticks(page, "f.0.choices")[-1] == ("medium", "medium", False)
    assert desk.text(fewer)["field"] == [{"name": "size", "choices": ["small", "large"]}]
    # ticked again: as its parent has it, and none ticked is said, never read as all
    assert desk.text([*controls(page), ("f.0.choices", "medium")])["field"] == [{"name": "size"}]
    page = desk.press([p for p in form if p[0] != "f.0.choices"], "check")
    assert "a choice needs choices" in page and not any(on for _, _, on in ticks(page, "f.0.choices"))


def test_a_kind_s_changed_fields_keep_its_parent_s_order_and_say_only_what_may_change():
    """Under another record type nothing of the kind's moves an inherited field, so there is no button for it: only the kind's own
    fields move, past the changed ones. What stays the parent's is not asked."""
    desk = Desk(TRIP)
    doc = {**TOUR, "field": [{"name": "guide", "type": "member"}, {"name": "cost", "label": "Price"}, {"name": "on"}, {"name": "bus"},
                             {"name": "status", "help": "where it stands"}, {"name": "after", "target": ["Tour"]}]}
    page = desk.show(doc)
    for i in (1, 2, 4, 5):
        assert "In Trip's order" in row(page, i) and "Move up" not in row(page, i) and "Move down" not in row(page, i)
    assert "Decimal places" not in row(page, 1) and "Its choices are the states of Trip's lifecycle." in row(page, 4)
    assert re.search(r"checked disabled> A new record starts at today's date", row(page, 2))
    targets = row(page, 5).split('name="f.5.target"')[1].split("</select>")[0]
    assert re.findall(r'value="(.*?)"( selected)?>(.*?)<', targets) == [(".", " selected", "This type"), ("Trip", "", "Trip")]
    form = controls(page)
    assert ACCEPTED in desk.press(form, "check") and desk.text(form) == doc
    assert "Move up" in row(page, 3) and "Move down" not in row(page, 3)
    moved = desk.text(controls(desk.press(form, "up-field:3")))
    assert [f["name"] for f in moved["field"]] == ["bus", "cost", "on", "guide", "status", "after"]
    # the type names itself: a new id is followed
    assert desk.text(filled(form, t_id="Outing"))["field"][-1] == {"name": "after", "target": ["Outing"]}


def test_a_row_the_text_wrote_in_full_is_saved_as_it_was():
    """A narrowing may say again what its parent says, its type and what is required of it: the form keeps each word of it."""
    desk = Desk(TRIP)
    doc = {**TOUR, "field": [
        {"name": "title", "type": "string", "required": True, "label": "Name"},
        {"name": "size", "type": "choice", "choices": ["small", "medium", "large"]},
        {"name": "status", "type": "choice", "choices": ["open", "done"]},
        {"name": "on", "type": "date", "default": "today", "required": False}, {"name": "cost", "type": "decimal", "scale": 2}]}
    form = controls(desk.show(doc))
    assert ACCEPTED in desk.press(form, "check") and desk.text(form) == doc


def test_the_core_s_reference_to_the_owner_takes_a_label_and_help_and_nothing_else():
    desk = Desk(TRIP)
    doc = {"id": "Slip", "label": "Slip", "plural": "Slips", "key": "SLIP", "scheme": "plain", "owner": "Trip", "field": [{"name": "title"}]}
    page = desk.show(doc)
    assert _from(page) == [("Belongs to", "owned_by", "A link to a record, required · its owner")] and "The field that names its owner" in page
    page = desk.press(controls(page), "change-field:owned_by")
    said = row(page, 1)
    assert "Left blank: Belongs to." in said and "Points at" not in said and 'name="f.1.required"' not in said and 'name="f.1.type"' not in said
    form = filled(controls(page), f_1_label="On the file of")
    assert ACCEPTED in desk.press(form, "check")
    assert desk.text(form) == {**doc, "field": [{"name": "title"}, {"name": "owned_by", "label": "On the file of"}]}


PLAIN = {"id": "Chore", "label": "Chore", "plural": "Chores", "key": "CHOR", "scheme": "plain", "field": [{"name": "title", "required": True}]}


# ---- what a field holds (#549, phase 2)
CREW = {**PLAIN, "field": [
    {"name": "title", "required": True}, {"name": "crew", "label": "Crew", "type": "list"}, {"name": "tags", "type": "list"},
    {"name": "checkers", "type": "member"}, {"name": "after", "type": "reference"}]}


def test_a_list_of_people_and_a_field_for_several_of_its_own_type_are_said_in_the_form():
    desk = Desk()
    page = desk.show(CREW)
    assert "What it lists" in row(page, 1) and '<option value=".">This type</option>' in row(page, 4)
    page = desk.press(filled(controls(page), f_1_holds="people", f_3_several="1", f_4_several="1", f_4_target="."), "check")
    assert ACCEPTED in page and "A person (several)" in row(page, 3) and "→ this type" in row(page, 4)
    title, crew, tags, checkers, after = CREW["field"]
    assert desk.text(controls(page))["field"] == [title, {**crew, "people": True}, tags, {**checkers, "list": True},
                                                  {**after, "list": True, "target": "Chore"}]


def test_people_and_several_are_kept_where_the_text_says_them_and_taken_away_in_the_form():
    desk = Desk()
    doc = {**PLAIN, "field": [{"name": "title"}, {"name": "crew", "type": "list", "people": True}, {"name": "said", "people": True},
                              {"name": "checkers", "type": "member", "list": True}, {"name": "codes", "list": True},
                              {"name": "after", "type": "reference", "target": ["Chore"], "list": True}]}
    form = controls(desk.show(doc))
    assert desk.text(form) == doc
    out = desk.text(filled(form, f_1_holds="", f_3_several=None, f_5_several=None))
    assert out["field"] == [{"name": "title"}, {"name": "crew", "type": "list"}, {"name": "said", "people": True}, {"name": "checkers", "type": "member"},
                            {"name": "codes", "list": True}, {"name": "after", "type": "reference", "target": ["Chore"]}]
