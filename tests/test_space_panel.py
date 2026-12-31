"""What the left panel lists inside a space is said by the space's screen specification (``nova/space_panel.py``, part of #754): what one may
say, what is refused and in which words, and which structure holds for a space."""
import json

import pytest

import specs
from conftest import M, private
from nova import approved, space_panel, specifications
from nova.hub import Invalid
from nova.setup_space import SETUP_ID, SETUP_TYPE
from nova.space_panel import HEADING, KIND, KINDS, OUTLINE, VIEW, VIEWS, Entry, structure
from nova.specifications import SCREENS
from specs import approve, change, draft, space

STANDARD = (Entry(HEADING, text="Views", under=(Entry(VIEWS),)), Entry(HEADING, text="Contents", under=(Entry(OUTLINE), Entry(KINDS))))
SHORT = {"id": "loan-short", "title": "Loan, short", "shows": True, "tab": [{"label": "Loan", "fields": ["item"]}]}
BOARD = {"shows": VIEW, "view": "Board"}


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def row(shows: str, **says) -> dict:
    return {"shows": shows, **says}


def refused(hub, *rows, who: str = "liam") -> str:
    with pytest.raises(Invalid) as no:
        draft(hub, SCREENS, who, panel=list(rows))
    return "; ".join(no.value.problems)


def given(hub, ref: str, who: str = "rana") -> tuple:
    return structure(hub, hub.read_record(M(hub, who), ref))


# ------------------------------------------------------------------------------------------------ what one may say
def test_each_kind_of_section_is_read_with_what_it_names(yard):
    by = approve(yard, draft(yard, SCREENS, panel=[
        BOARD, row(HEADING, text="Out now"), row(KIND, type="EquipmentLoan", view="Calendar"), row(KIND, type="Sketch"), row(HEADING, text="The rest"),
        row(OUTLINE), row(VIEWS), row(KINDS)]))
    assert given(yard, space(yard, record_specification=by)) == (
        Entry(VIEW, view="Board"),
        Entry(HEADING, text="Out now", under=(Entry(KIND, "EquipmentLoan", "Calendar"), Entry(KIND, "Sketch"))),
        Entry(HEADING, text="The rest", under=(Entry(OUTLINE), Entry(VIEWS), Entry(KINDS))))


@pytest.mark.parametrize("rows, why", [
    ([row(VIEW, view="Tide plan")], "there is no view called “Tide plan” in a space that you may open: make one there first, or name one that every "
                                    "space has: List, Board or Calendar"),
    ([row(KIND, type="Sketch", view="Tide plan")], "there is no view called “Tide plan”"),
    ([row(KIND, type="Space")], "'Space' is not one of"),
    ([row("shelf")], "'shelf' is not one of"),
    ([row(space_panel.PAGE, text="Track")], "'page' is not one of"),   # a page is Nova's to give
    ([row(KIND)], "“One type of record” says which: choose the type of record"),
    ([row(VIEW)], "“One view” says which: give the view's name"),
    ([row(HEADING), row(VIEWS)], "a heading has words"),
    ([row(HEADING, text="Plans")], "nothing is under the heading “Plans”: put a section after it, or take it out"),
    ([row(HEADING, text="Plans"), row(HEADING, text="Loans"), row(VIEWS)], "nothing is under the heading “Plans”"),
    ([row(VIEWS), row(OUTLINE), row(VIEWS)], "“Its views” is there twice: keep one of them"),
    ([row(KIND, type="Sketch"), row(KIND, type="Sketch")], "Sketch has two lines of its own: keep one of them"),
    ([BOARD, row(VIEW, view="board")], "the view “Board” has two lines of its own: keep one of them"),
    ([row(VIEWS, type="Sketch")], "“Its views” has a type of record, which only “One type of record” has: take it out"),
    ([row(OUTLINE, view="Board")], "“Its outline” has a view's name, which only “One view” or “One type of record” has: take it out"),
    ([row(KINDS, text="More")], "“Every other type of record” has words, which only a heading has: take them out"),
])
def test_what_cannot_be_drawn_is_refused_in_words_that_say_what_to_do(yard, rows, why):
    assert why in refused(yard, *rows)


def test_a_view_is_named_by_whoever_may_open_it_and_one_in_a_closed_space_is_as_none(yard):
    vault = private(yard, space(yard, "Vault"), ["rana"])
    yard.save_view(M(yard, "rana"), json.dumps({"id": "vault-keys", "title": "Keys held", "widget": [{"kind": "table", "title": "Keys", "type": "Record"}]}), space=vault)
    named = row(VIEW, view="keys held")
    assert refused(yard, named) == refused(yard, row(VIEW, view="No such")).replace("No such", "keys held")   # Liam is told what he is told of any name
    ref = draft(yard, SCREENS, "rana", panel=[named])
    assert approve(yard, ref, by="rana")   # and it is judged for everybody once it goes for approval


def test_what_it_says_is_read_in_the_words_of_its_form(yard):
    said = specifications.in_words(yard, SCREENS, {"panel": [row(HEADING, text="Loans"), row(KIND, type="EquipmentLoan", view="Board"), row(VIEWS)]})
    assert said == ["Every type on its usual screens", "Left panel: A heading: Loans; One type of record: Equipment loan, Board; Its views"]


# ------------------------------------------------------------------------------------------------ which one holds
def test_a_space_has_what_standard_says_until_its_own_specification_says_something(yard):
    plain = approve(yard, draft(yard, SCREENS))
    at = space(yard, record_specification=plain)
    assert given(yard, at) == given(yard, space(yard, "Pier")) == STANDARD
    change(yard, plain, panel=[row(VIEWS)])
    assert given(yard, at) == STANDARD   # not approved yet
    approve(yard, plain)
    assert given(yard, at) == (Entry(VIEWS),) and given(yard, space(yard, "Slip")) == STANDARD


def test_a_change_of_standard_is_a_change_for_every_space_that_says_nothing_else(yard):
    own = approve(yard, draft(yard, SCREENS, panel=[row(OUTLINE)]))
    quiet, loud, usual = space(yard, record_specification=approve(yard, draft(yard, SCREENS))), space(yard, "Pier", record_specification=own), space(yard, "Slip")
    approve(yard, change(yard, f"{SCREENS}/standard", panel=[row(KINDS)]))
    assert given(yard, quiet) == given(yard, usual) == (Entry(KINDS),) and given(yard, loud) == (Entry(OUTLINE),)


def test_setup_has_the_structure_that_nova_gives_whatever_a_specification_says(yard, monkeypatch):
    setup = yard.records.read(SETUP_TYPE, SETUP_ID)
    approve(yard, change(yard, f"{SCREENS}/standard", panel=[row(VIEWS)]))
    assert structure(yard, setup) == space_panel.entries(space_panel.SETUP) and [s.text for s in structure(yard, setup)][:2] == ["People", "How work is done"]
    monkeypatch.setattr(space_panel, "SETUP", (row(HEADING, text="What happened"), row(space_panel.PAGE, page="track"), row(KIND, type="SavedView")))
    assert structure(yard, setup) == (Entry(HEADING, text="What happened", under=(Entry(space_panel.PAGE, page="track"), Entry(KIND, "SavedView"))),)


# ------------------------------------------------------------------------------------------------ what Nova keeps
def before_there_was_one(hub) -> str:
    """Standard as an organization has it that began before a specification said anything of the panel."""
    ref = f"{SCREENS}/standard"
    rec = hub.records.read(*ref.split("/"))
    hub.records.update(*ref.split("/"), {k: v for k, v in rec.items() if k != "panel"})
    approved.put_again(hub, ref, {}, "as it was")
    assert not space_panel.rows_of(specifications.says(hub, ref)) and given(hub, space(hub, "Old")) == STANDARD
    return ref


def test_standard_from_before_says_it_at_the_next_start_and_only_once(yard):
    ref = before_there_was_one(yard)
    specifications.keep(yard)
    said = yard.records.read(*ref.split("/"))
    assert specifications.says(yard, ref)["panel"] == said["panel"] == list(space_panel.STANDARD) and yard.default_differs(SCREENS, "standard") is None
    specifications.keep(yard)
    assert yard.records.read(*ref.split("/"))["meta"]["versionId"] == said["meta"]["versionId"]


def test_a_standard_the_organization_changed_or_is_changing_is_left_as_it_is(yard):
    ref = before_there_was_one(yard)
    change(yard, ref, about="Ours")
    specifications.keep(yard)
    assert not space_panel.rows_of(yard.records.read(*ref.split("/")))   # a draft of its next version is under way
    yard.approve(M(yard, "amara"), "screen", "loan-short", yard.propose("screen", M(yard, "rana"), json.dumps(SHORT))["version"])
    yard.update_record(M(yard, "liam"), ref, {"screens": [{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]})
    approve(yard, ref)
    specifications.keep(yard)
    assert not space_panel.rows_of(specifications.says(yard, ref)) and given(yard, space(yard)) == STANDARD
