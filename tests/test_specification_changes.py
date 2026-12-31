"""What a change of a specification does to the spaces that use it (#774): said on the draft's page, from which it is sent for approval, and where it is
approved, by what then holds and not by how it is written."""
import re

import pytest

import specs
from conftest import M, private
from nova import approved, specifications
from nova import specification_effects as effects
from nova.space_panel import HEADING, KIND, OUTLINE, VIEW, VIEWS
from nova.web.server import App
from specs import RECORDS, SCREENS, WORKFLOWS, approve, change, draft, follows, offers, space
from test_carried_workflow import HAND, POST
from test_module_added_pages import _get
from test_screens import put
from test_space_panel import SHORT

ALL = offers("EquipmentLoan", "LoanNote", "Sketch")


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def bare(html: str) -> str:
    return re.sub(r"\s+([.,:])", r"\1", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))).strip()


def does(hub, ref: str, who: str = "liam") -> str:
    """The section of a draft's page that says what it would do."""
    found = re.search(r'<section class="children spec-does".*?</section>', _get(hub, who, f"/records/{ref}"), re.S)
    return bare(found.group(0)) if found else ""


def over(hub, ref: str, who: str, to: str) -> str:
    """What the dialog of a move says before it is made."""
    page = _get(hub, who, f"/records/{ref}/move?to={to}")
    found = re.search(r'<div class="signs-over">.*?</div>', page, re.S)
    assert found, page[:600]
    return bare(found.group(0))


def loan(hub, at: str, item: str, who: str = "sam") -> str:
    return f"EquipmentLoan/{hub.create_record(M(hub, who), 'EquipmentLoan', {'item': item, 'owned_by': {'reference': at}})['id']}"


# ------------------------------------------------------------------------------------------------ what holds then and not now
def test_the_steps_are_what_then_holds_and_not_how_it_is_written(yard):
    steps = lambda kind, was, now: effects.steps(yard, kind, was, now)   # noqa: E731
    listed = lambda *t: {"offers": "listed", "types": offers(*t)}   # noqa: E731
    assert steps(RECORDS, listed("EquipmentLoan", "LoanNote"), listed("EquipmentLoan", "Sketch")) == [("out", ["LoanNote"]), ("in", ["Sketch"])]
    assert steps(RECORDS, listed("EquipmentLoan", "Sketch"), listed("Sketch", "EquipmentLoan")) == [("order", ["Sketch", "EquipmentLoan"])]
    assert steps(WORKFLOWS, {}, {"workflows": follows(EquipmentLoan=HAND)}) == []   # the one it follows anyway
    assert steps(WORKFLOWS, {}, {"workflows": follows(EquipmentLoan=POST)}) == [("workflow", "EquipmentLoan", HAND, POST)]
    put(yard, "screen", SHORT)
    row = {"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}
    assert steps(SCREENS, {"screens": [row]}, {}) == [("screen", "EquipmentLoan", "view", "loan-short", None)]
    assert steps(SCREENS, {}, {"panel": [dict(r) for r in specifications.KINDS[SCREENS].standard(yard)["panel"]]}) == []


# ------------------------------------------------------------------------------------------------ said before anybody approves it
def test_types_offered_no_more_and_newly_are_said_with_what_becomes_of_those_there(yard):
    ref = approve(yard, draft(yard, RECORDS, types=ALL))
    shed = space(yard, "Shed", record_specification=ref)
    assert does(yard, ref) == ""                        # in force: nothing is changed by it
    loan(yard, shed, "Ladder", "liam"), loan(yard, shed, "Tent", "liam")
    change(yard, ref, types=offers("Sketch"))
    said = does(yard, ref)
    assert said.startswith("What this change does No longer offered: Equipment loans and loan notes. Nobody can make one there any more. The 2 you may open there stay, "
                           "and can be worked on as before.") and said.endswith("It counts once it is approved.")
    assert "Offered from then on" not in said
    page = _get(yard, "liam", f"/records/{ref}").partition("<main")[2]
    assert page.index("Send for review") < page.index("Spaces that use it") < page.index("What this change does") < page.index("What the draft says")   # before it is sent
    yard.move_record(M(yard, "liam"), ref, approved.REVIEW)
    signs = over(yard, ref, "amara", approved.IN_FORCE)
    assert "It sets up 1 space." in signs and "Shed" in signs and "No longer offered: Equipment loans and loan notes" in signs
    assert "No longer offered" in does(yard, ref, "amara")
    yard.approve_record(M(yard, "amara"), ref, approved.IN_FORCE)
    assert does(yard, ref) == ""


def test_a_new_workflow_is_said_with_the_one_before_and_who_keeps_it(yard):
    ref = approve(yard, draft(yard, WORKFLOWS))
    shed = space(yard, "Shed", workflow_specification=ref)
    change(yard, ref, workflows=follows(EquipmentLoan=POST))
    words = "Equipment loans: a new one follows Lend by post instead of Lend equipment."
    assert f"{words} Those there keep the workflow they began with." in does(yard, ref)   # (none the reader may open: no number)
    loan(yard, shed, "Ladder", "liam"), loan(yard, space(yard, "Another", workflow_specification=f"{WORKFLOWS}/standard"), "Tent", "liam")   # (that one goes by Standard)
    assert f"{words} The one you may open there keeps the workflow it began with." in does(yard, ref)


def test_one_that_no_space_uses_is_compared_with_standard_and_says_nothing_of_records(yard):
    ref = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST))
    said = does(yard, ref)
    assert "Compared with Standard" in said and "a new one follows Lend by post instead of Lend equipment." in said and "Those there" not in said
    assert "In a space the same holds as by Standard." in does(yard, draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=HAND)))


def test_screens_and_the_left_panel_are_said_each_by_what_is_seen(yard):
    put(yard, "screen", SHORT)
    row = {"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}
    ref = approve(yard, draft(yard, SCREENS, panel=[{"shows": VIEWS}, {"shows": OUTLINE}]))
    space(yard, "Shed", screen_specification=ref)
    change(yard, ref, screens=[row], panel=[{"shows": VIEWS}, {"shows": KIND, "type": "Sketch"}, {"shows": VIEW, "view": "Board"}])
    said = does(yard, ref)
    assert "Equipment loans, its page: shown on Loan, short instead of the one built from its fields, also those there now." in said
    assert "Left panel: it no longer lists its outline and lists sketches and the view “Board” from then on." in said
    yard.update_record(M(yard, "liam"), ref, {"screens": [], "panel": [{"shows": HEADING, "text": "All"}, {"shows": OUTLINE}, {"shows": VIEWS}]})
    assert "Left panel: it has other headings, or another order." in does(yard, ref)


def test_a_change_of_its_words_alone_says_that_nothing_a_space_follows_changes(yard):
    ref = approve(yard, draft(yard, RECORDS, types=ALL))
    change(yard, ref, about="Said better")
    assert "Nothing a space follows: its name, or what it is for." in does(yard, ref)
    same = approve(yard, draft(yard, WORKFLOWS, name="Usual"))
    change(yard, same, workflows=follows(EquipmentLoan=HAND))
    assert "It is said in another way, and what holds in a space stays the same." in does(yard, same)


def test_only_what_the_reader_may_open_is_counted_and_named(yard, monkeypatch):
    ref = approve(yard, draft(yard, WORKFLOWS))
    shed, vault = space(yard, "Shed", workflow_specification=ref), private(yard, space(yard, "Vault", workflow_specification=ref), ["rana", "liam"])
    for at, item in ((shed, "Ladder"), (vault, "Safe keys"), (vault, "Lamp")):
        loan(yard, at, item, "liam")
    change(yard, ref, workflows=follows(EquipmentLoan=POST))
    page = _get(yard, "amara", f"/records/{ref}")
    assert "The 3 you may open there keep the workflow they began with." in does(yard, ref) and "The one you may open there keeps" in does(yard, ref, "amara")
    assert "Shed" in page and "It sets up 1 space." in page
    assert "Vault" not in page and "space you may not open" not in page   # (of a private one nothing is said)
    monkeypatch.setattr(App, "_shut_definition", lambda self, me, kind, did: did == POST)
    assert "a new one follows a workflow you may not open instead of Lend equipment." in does(yard, ref) and "Lend by post" not in _get(yard, "liam", f"/records/{ref}")


def test_its_form_says_first_which_spaces_go_by_it(yard):
    ref = approve(yard, draft(yard, RECORDS, types=ALL))
    space(yard, "Shed", record_specification=ref)
    change(yard, ref)
    form = _get(yard, "liam", f"/records/{ref}?edit=1").partition("<main")[2]
    assert form.index("It sets up 1 space. A change counts there once it is approved.") < form.index("Shed") < form.index('id="edit"')
    assert "A change counts there" not in _get(yard, "liam", f"/records/{draft(yard, RECORDS, types=ALL)}?edit=1") + _get(yard, "liam", f"/records/{RECORDS}/new")


def test_the_grids_do_not_say_the_draft_s_change_a_second_time(yard):
    ref = approve(yard, draft(yard, WORKFLOWS))
    change(yard, ref, workflows=follows(EquipmentLoan=POST), about="Said better")
    page = _get(yard, "liam", f"/records/{ref}").partition("<main")[2]
    assert page.count("Lend by post") == 2, page.count("Lend by post")   # what it does, and what it says
    assert "Said better" in page
