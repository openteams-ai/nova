"""What the record type form draws, reads back and refuses, with no organization behind it (tests/type_desk.py): a field a type has
from the type above it changed for this type only, the order of a screen's fields (#571), where a type's records are
kept and what a field holds (#549)."""

import re

import pytest

from test_type_form import _from
from type_desk import Desk, controls, filled, kept, placed, row, ticks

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


# ---- the order of the fields on a screen's tab
def test_a_field_is_moved_up_on_a_tab_and_the_text_and_the_screen_follow():
    desk = Desk()
    doc = {**ENTRY, "screen": [{"id": "create", "on": ["create"], "tab": [
        {"label": "Main", "fields": ["title", "due", "parent"]}, {"label": "More", "fields": ["body"]}]}]}
    page = desk.show(doc)
    assert page.count('class="fb-order"') == 1, "one field has no order"
    assert re.findall(r'id="b-s0-t0-o(\d-\w+)"', page) == ["0-down", "1-up", "1-down", "2-up"], "no button that would do nothing"
    page = desk.press(controls(page), "up-on:0.0.2")
    assert '<details class="fb-order" open>' in page and re.search(r'id="b-s0-t0-o1-up"[^>]* autofocus', page)
    page = desk.press(controls(page), "up-on:0.0.1")
    assert re.search(r'id="b-s0-t0-o0-down"[^>]* autofocus', page), "first now: the button it still has"
    form = controls(page)
    made = desk.text(form)
    assert made["screen"][0]["tab"] == [{"label": "Main", "fields": ["parent", "title", "due"]}, {"label": "More", "fields": ["body"]}]
    assert Desk(made).types["LogEntry"].own_screen("create").tabs[0]["fields"] == ["parent", "title", "due"]
    for gone in ("up-on:0.0.0", "down-on:0.0.2", "up-on:0.5.1", "down-on:7.0.0", "up-on:0"):
        assert desk.text(controls(desk.press(form, gone))) == made, f"{gone} moves nothing"


def test_every_button_of_a_tab_works_on_the_one_a_screen_writes_as_its_own_fields():
    """Undo: ``_screen_tabs`` in ``_tab_fields``, ``own`` in ``del-tab``, or the screen's own fields in ``_without_field``."""
    desk = Desk()
    own, more = {"id": "create", "on": ["create"], "label": "Main", "fields": ["title", "due", "parent"]}, {"label": "More", "fields": ["body"]}
    says = lambda form, op: desk.text(controls(desk.press(form, op)))["screen"]   # noqa: E731
    one, two = (controls(desk.show({**ENTRY, "screen": [x]})) for x in (own, {**own, "tab": [more]}))
    assert says(one, "up-on:0.0.2") == [{**own, "fields": ["title", "parent", "due"]}]
    assert says(one, "add-tab:0") == [{**own, "tab": [{"fields": []}]}]
    assert says(controls(desk.press(one, "add-tab:0")), "del-tab:0.1") == [own], "as it was"
    assert says(two, "del-tab:0.0") == [{"id": "create", "on": ["create"], "tab": [more]}]
    assert says(two, "del-tab:0.1") == [own] and says(two, "del-tab:0.2") == [{**own, "tab": [more]}]
    # a field that goes with the type's owner is taken out of the screen too
    kept_in = {**PLAIN, "owner": ["Yard"], "screen": [{"id": "create", "on": ["create"], "fields": ["title", "owned_by"]}]}
    desk = Desk(YARD, spaces=["Yard"])
    assert desk.text(placed(controls(desk.show(kept_in)), "own")) == {**PLAIN, "screen": [{"id": "create", "on": ["create"], "fields": ["title"]}]}


# ---- where a type's records are kept (#549, phase 1)
YARD = {"id": "Yard", "label": "Yard", "plural": "Yards", "key": "YARD", "scheme": "plain", "field": [{"name": "name", "required": True}]}
PLAIN = {"id": "Chore", "label": "Chore", "plural": "Chores", "key": "CHOR", "scheme": "plain", "field": [{"name": "title", "required": True}]}
PAGE = {"id": "Chore", "extends": "Page", "label": "Chore", "plural": "Chores", "key": "CHOR", "scheme": "plain"}
BOTH = pytest.mark.parametrize("doc", [PLAIN, PAGE], ids=["of-its-own", "a-kind-of-page"])


@BOTH
def test_a_type_is_kept_in_a_space_or_under_its_own_kind_with_the_form_alone(doc):
    """The text says the owners and what makes owner and parent one place, and both follow an id changed before the first save."""
    desk = Desk(TRIP, YARD, spaces=["Yard"])
    page = desk.show(doc)
    assert kept(page) == "own"
    offered = [v for v, _, _ in ticks(page, "t.in")]
    assert offered[0] == "Yard" and "Trip" in offered and "Chore" not in offered, "kinds of space first"
    page = desk.press(placed(controls(page), "in", "Yard", own=True), "check")
    assert ACCEPTED in page and kept(page) == "in" and ticks(page, "t.in")[0] == ("Yard", "Yard", True)
    form = controls(page)
    holds = {"parent": "owned_by"} if doc is PLAIN else {"field": [{"name": "parent", "target": ["Chore"]}]}
    assert desk.text(form) == {**doc, "owner": ["Yard", "Chore"], **holds}
    renamed = desk.text(filled(form, t_id="Errand"))
    assert renamed["owner"] == ["Yard", "Errand"]
    assert renamed["parent"] == "owned_by" if doc is PLAIN else renamed["field"] == [{"name": "parent", "target": ["Errand"]}]


@BOTH
def test_the_last_place_taken_away_leaves_a_type_on_its_own_and_nothing_of_its_owner(doc):
    desk = Desk(YARD, spaces=["Yard"])
    form = controls(desk.press(placed(controls(desk.show(doc)), "in", "Yard", own=True), "form"))
    for button in ("change-field:owned_by", "add-screen", "add-unique"):
        form = controls(desk.press(form, button))
    form += [("u.0.fields", "title"), ("u.0.fields", "owned_by")]
    made = desk.text(form)
    assert "owned_by" in made["screen"][0]["tab"][0]["fields"] and made["unique"] == [["title", "owned_by"]]
    for gone in (placed(form, "own", "Yard", own=True), placed(form, "in")):  # another answer, or every tick taken away
        page = desk.press(gone, "check")
        assert ACCEPTED in page and kept(page) == "own"
        assert desk.text(controls(page)) == {
            **doc, "screen": [{"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": ["title"]}]}], "unique": [["title"]]}
    # its own kind alone taken away: the space stays, and it is no tree any more
    assert desk.text(placed(form, "in", "Yard")) == {
        **doc, "owner": ["Yard"], "field": [*doc.get("field", []), {"name": "owned_by"}], "screen": made["screen"], "unique": made["unique"]}


def test_a_row_button_pressed_as_its_type_leaves_its_place_acts_on_no_other_row():
    desk = Desk(YARD)
    doc = {**PLAIN, "owner": "Yard", "field": [{"name": "owned_by", "label": "Kept in"}, {"name": "title"}, {"name": "size"}, {"name": "due"}]}
    page = desk.press(placed(controls(desk.show(doc)), "own"), "del-field:1")
    assert [f["name"] for f in desk.text(controls(page))["field"]] == ["title", "size", "due"]


@pytest.mark.parametrize("op", ["check", "propose"])
def test_a_type_kept_only_under_its_own_kind_is_refused_in_the_form(op):
    desk = Desk(YARD)
    page = desk.press([*placed(controls(desk.show(PLAIN)), "in", own=True), ("note", "chores")], op)
    assert "a chore kept only under another chore would have no first one" in page and 'href="#b-in"' in page


def test_a_type_that_is_only_a_part_is_shown_so_and_saved_word_for_word():
    desk = Desk(TRIP)
    form = controls(desk.press(filled(controls(desk.show(PLAIN)), t_kept="part", t_owner="Trip"), "form"))
    part = {**PLAIN, "part_of": "trip", "field": [*PLAIN["field"], {"name": "trip", "type": "reference", "required": True, "target": "Trip"}]}
    assert desk.text(form) == part and kept(desk.show(part)) == "part"
    assert desk.text(placed(form, "own")) == PLAIN, "on its own again: the field the form added for it goes too"
    # one whose field says more keeps it, as a link
    said = {**part, "field": [PLAIN["field"][0], {**part["field"][1], "label": "Trip it is for"}]}
    assert desk.text(placed(controls(desk.show(said)), "own")) == {k: v for k, v in said.items() if k != "part_of"}
    # the newer way to say it: an owner through which alone its records are reached
    hidden = {**PLAIN, "owner": "Trip", "hidden": True}
    page = desk.show(hidden)
    assert kept(page) == "in" and "Reached only through the record it is kept in" in page and desk.text(controls(page)) == hidden
    assert desk.text(placed(controls(page), "own")) == PLAIN


def test_a_kind_is_kept_where_its_parent_is_or_in_fewer_of_its_places():
    desk = Desk(YARD, TRIP, {**PLAIN, "owner": ["Yard", "Trip", "Chore"], "parent": "owned_by"})
    kind = {"id": "Repair", "extends": "Chore", "label": "Repair", "plural": "Repairs"}
    page = desk.show(kind)
    assert [v for v, _, on in ticks(page, "t.in") if on] == ["Yard", "Trip", "Chore"] and 'name="t.in_own"' not in page
    form = controls(page)
    assert desk.text(form) == kind
    fewer = [p for p in form if p != ("t.in", "Trip")]
    assert ACCEPTED in desk.press(fewer, "check") and desk.text(fewer) == {**kind, "owner": ["Yard", "Chore"]}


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
