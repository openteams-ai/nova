"""Where a definition is used (#623, phase 3): the definitions that name it, the spaces it counts in and the records it holds for, on its page
and to whoever approves a change of it, and what each space is set up by, on Setup's page (nova/where_used.py)."""
import re

import pytest

import specs
from conftest import M, private
from nova import approved, permission_lines, schema, specifications
from nova.setup_space import SETUP_REF
from nova.where_used import Reach
from specs import HOME, RECORDS, SCREENS, STD, WORKFLOWS, approve, change, draft, follows, offers, space
from test_by_space import specification
from test_carried_workflow import BY_HAND, HAND, POST
from test_module_added_pages import _get
from test_screens import but, put
from test_spaces_follow import lend


def plain(hub, name: str = "Yard", **by) -> str:
    """A space that goes by Standard's workflows: named, since another specification is written for the same record specification."""
    return space(hub, name, **{"workflow_specification": f"{WORKFLOWS}/standard", **by})


@pytest.fixture
def yard(hub):
    """Two spaces: the yard as everything works, and the shed, whose loans go by post. Three loans in the yard, one with a note, and one in
    the shed."""
    hub = specs.lending(hub)
    by_post = approve(hub, draft(hub, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    hub.home, hub.shed = plain(hub), space(hub, "Shed", workflow_specification=by_post)
    hub.by_post, hub.loans = by_post, [lend(hub, hub.home, w) for w in ("ladder", "saw", "drill")] + [lend(hub, hub.shed, "kayak")]
    hub.create_record(M(hub, "amara"), "LoanNote", {"words": "Oiled.", "owned_by": hub.loans[0]})
    return hub


def both(hub) -> tuple[str, ...]:
    return tuple(sorted([hub.home, hub.shed]))


def reach(hub, *parts) -> tuple[tuple[str, ...], int]:
    got = hub.reach_of(list(parts))
    assert isinstance(got, Reach)
    return got.spaces, got.records


# ------------------------------------------------------------------------------------------ what it reaches
def test_the_spaces_and_the_records_a_definition_reaches_are_those_it_holds_for(yard):
    assert reach(yard, ("type", "EquipmentLoan")) == (both(yard), 4)
    assert reach(yard, ("workflow", HAND)) == ((yard.home,), 3) and reach(yard, ("workflow", POST)) == ((yard.shed,), 1)
    assert reach(yard, ("type", "LoanNote")) == (both(yard), 1)   # kept in a loan, and both spaces have loans: a new one may come in either
    assert reach(yard, ("workflow", HAND), ("workflow", POST), ("type", "EquipmentLoan")) == (both(yard), 4)   # together, each record once
    yard.records.set_deleted(*yard.loans[1].split("/"), {"at": "2026-01-01", "by": "amara", "why": "x"})
    assert reach(yard, ("workflow", HAND)) == ((yard.home,), 2)


def test_a_space_is_reached_by_what_a_new_record_would_follow(yard):
    pier = plain(yard, "Pier")   # nothing in it yet
    assert pier in reach(yard, ("workflow", HAND))[0] and pier not in reach(yard, ("workflow", POST))[0]
    mail = space(yard, "Mail", workflow_specification=yard.by_post)   # what the space is set up by comes before what the type says
    assert mail in reach(yard, ("workflow", POST))[0] and mail not in reach(yard, ("workflow", HAND))[0]
    only = approve(yard, draft(yard, RECORDS, name="Sketches", types=offers("Sketch")))
    quay = space(yard, "Quay", record_specification=only)
    assert quay not in reach(yard, ("workflow", HAND))[0] and quay not in reach(yard, ("type", "EquipmentLoan"))[0]
    assert quay in reach(yard, ("type", "Sketch"))[0]


def test_spaces_set_up_alike_are_asked_about_once_however_many_there_are(yard, monkeypatch):
    asked, real = [], type(yard)._workflow_of_new
    monkeypatch.setattr(type(yard), "_workflow_of_new", lambda hub, t, space: asked.append(t) or real(hub, t, space))

    def often() -> int:
        asked.clear()
        reach(yard, ("workflow", HAND))
        return len(asked)
    plain(yard, "Pier")   # one with nothing in it yet
    few = often()
    more = [plain(yard, f"Pier {n}") for n in range(6)]
    assert often() == few > 0 and set(more) < set(reach(yard, ("workflow", HAND))[0])


def test_each_definition_says_which_name_it(yard):
    assert [k for k, _ in yard.used_by("type", "EquipmentLoan")].count("workflow") == 2
    assert ("type", "EquipmentLoan") in yard.used_by("workflow", HAND) and yard.used_by("workflow", POST) == [tuple(yard.by_post.split("/"))]


def test_a_specification_reaches_the_spaces_that_follow_it(yard):
    kind, sid = yard.by_post.split("/")
    assert reach(yard, (kind, sid)) == ((yard.shed,), 1) == (tuple(specifications.spaces_using(yard, yard.by_post)), 1)
    none = approve(yard, draft(yard, RECORDS, name="Nothing yet", types=offers("Sketch")))
    assert reach(yard, tuple(none.split("/"))) == ((), 0)


def test_a_shared_screen_reaches_the_records_whose_pages_show_it(yard):
    put(yard, "screen", *({"id": i, "title": t, "shows": True, "tab": [{"label": "Loan", "fields": ["item"]}]} for i, t in (("loan-usual", "Usual"), ("loan-short", "Short"))))
    put(yard, "type", but({**BY_HAND, **HOME}, screens={"view": "loan-usual"}))
    short = approve(yard, draft(yard, SCREENS, name="Short", screens=[{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]))
    pier = plain(yard, "Pier", screen_specification=short)
    rt, at_pier = yard.record_type("EquipmentLoan"), lend(yard, pier, "rope")
    of = {r: yard.shared_screen_of(rt, "view", yard.records.read(*r.split("/")))[0] for r in [*yard.loans, at_pier]}   # as its page asks
    assert of == {**dict.fromkeys(yard.loans, "loan-usual"), at_pier: "loan-short"}
    assert reach(yard, ("screen", "loan-usual")) == (both(yard), 4) and reach(yard, ("screen", "loan-short")) == ((pier,), 1)


# ------------------------------------------------------------------------------------------ who is told
def used(page: str) -> str:
    return re.search(r'<div class="section" id="used">.*?</div>', page, re.S).group(0)


def test_its_page_says_where_it_is_used_and_nothing_of_a_space_that_is_private_to_others(yard):
    private(yard, yard.shed, ["rana"])
    page = used(_get(yard, "amara", "/define/types/EquipmentLoan"))
    assert "1 space and 4 records." in page and "you may not open" not in page and f'href="/records/{yard.home}"' in page
    assert "Shed" not in page and yard.shed not in page
    assert "2 spaces and 4 records." in used(_get(yard, "rana", "/define/types/EquipmentLoan"))
    assert "record" not in re.search(r"<p>(.*?)</p>", used(_get(yard, "liam", "/define/types/EquipmentLoan"))).group(1)   # no policy owner
    assert f'<a href="/records/{yard.by_post}">By post</a>' in used(_get(yard, "liam", f"/workflows/{POST}"))


def test_whoever_approves_a_change_is_told_what_it_reaches(yard):
    src = yard._active_row("workflow", HAND)["source"].replace("Equipment loan", "Loan of equipment", 1)
    n = yard.propose_workflow(M(yard, "liam"), src)["version"]
    card = lambda who: re.search(rf"Proposed: v{n}.*?</table>|Proposed: v{n}.*", _get(yard, who, f"/workflows/{HAND}"), re.S).group(0)   # noqa: E731
    assert re.search(r'<div class="reach">.*?1 space and 3 records\.', card("amara"), re.S)
    assert '<div class="reach">' not in card("liam")
    yard.withdraw_workflow(M(yard, "liam"), HAND, n, "")
    both_of = yard.propose_together(M(yard, "liam"), [{"kind": "workflow", "id": HAND, "source": src}, {"kind": "type", "id": "Sketch", "source": yard._active_row(
        "type", "Sketch")["source"].replace("Sketches", "Drawings")}], "words")["together"]
    whole = _get(yard, "amara", f"/define/together/{both_of}")
    assert re.search(r'<div class="reach">.*?2 spaces and 3 records\.', whole, re.S)
    change(yard, yard.by_post, about="In the post")
    yard.move_record(M(yard, "liam"), yard.by_post, approved.REVIEW)
    assert "1 record follows it." in _get(yard, "amara", f"/records/{yard.by_post}/move?to={approved.IN_FORCE}")


def test_setups_page_lists_every_space_with_what_it_is_set_up_by_and_counts_those_whose_lists_keep_the_reader_out(yard):
    private(yard, yard.shed, ["rana"])
    said = lambda who: re.search(r'<section class="children contents setup-spaces".*?</section>', _get(yard, who, f"/records/{SETUP_REF}"), re.S).group(0)   # noqa: E731
    row = re.search(r'<tr><th scope="row">(?:(?!</tr>).)*Shed.*?</tr>', said("rana"), re.S).group(0)
    mine = schema.ref_of(yard.records.read(*yard.shed.split("/"))["space_specification"])
    assert all(f'href="/records/{ref}"' in row for ref in (mine, STD, yard.by_post, permission_lines.STANDARD)), row   # its five, but for screens,
    assert f"/records/{SCREENS}/" not in row and 'href="/records//"' not in row   # which it leaves to the usual
    assert "you may not open" not in said("amara") and "Shed" not in said("amara") and "Yard" in said("amara")
    managers = {a: ["workshop-manager"] for a in ("view", "create", "edit", "move", "delete")}
    plain(yard, "Cold store", permission_specification=specification(yard, "Managers' spaces", Space=managers))
    assert "1 space you may not open" in said("amara") and "Cold store" not in said("amara") and "Cold store" in said("rana")
