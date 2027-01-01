"""The forms and pages of the specifications that are written for a record specification (#785): each shows that one's types, in its order,
and the record specification's own page lists what is written for it. All invented: the yard of ``tests/specs.py``."""
import html
import re
import urllib.parse

import pytest

import specs
from nova import specifications, written_for
from nova.web.server import App
from specs import RECORDS, SCREENS, WORKFLOWS, approve, browser_form, change, draft, follows, held, offers, send
from test_module_added_pages import _at
from test_screens import put
from test_space_panel import SHORT

PERMISSIONS = "PermissionSpecification"
POST = "lend-by-post"


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", SHORT)
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("LoanNote", "EquipmentLoan")))
    return hub


def page(hub, path: str, who: str = "liam") -> str:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    assert code == 200, (code, said[:300])
    return html.unescape(said.decode())


def new(kind: str, records: str, more: str = "") -> str:
    return f"/records/{kind}/new?record_specification={urllib.parse.quote(records, safe='')}{more}"


def lines(text: str) -> list[str]:
    """The types a specification's form or page has a line for, by their names, in order."""
    return re.findall(r'<li class="spec-line"><span class="spec-what">.*?<b>([^<]+)</b>', text, re.S)


def saved(hub, kind: str, name: str, records: str) -> str:
    fields = browser_form(hub, "liam", new(kind, records))
    return urllib.parse.unquote(send(hub, "liam", f"/records/{kind}", {**fields, "name": name}).removeprefix("/records/")).partition("?")[0]


def test_a_new_screen_specification_or_a_copy_of_standard_has_no_line_for_a_type_no_space_holds(yard):
    standard = f"{SCREENS}/{specifications.STANDARD}"
    rows = specifications.says(yard, standard)["screens"]
    may = specifications.screened(yard)
    assert [r for r in rows if not may(r["type"])]   # (Standard has some)
    for more in ("", f"&copy={urllib.parse.quote(standard, safe='')}"):
        fields = browser_form(yard, "liam", new(SCREENS, f"{RECORDS}/{specifications.STANDARD}", more))
        ref = urllib.parse.unquote(send(yard, "liam", f"/records/{SCREENS}", {**fields, "name": f"Mine{len(more)}"}).removeprefix("/records/"))
        assert all(may(r["type"]) for r in held(yard, ref.partition("?")[0]).get("screens") or [])


@pytest.mark.parametrize("kind", [WORKFLOWS, SCREENS])
def test_a_new_one_shows_the_types_of_its_record_specification_in_its_order(yard, kind):
    text = page(yard, new(kind, yard.loans))
    assert lines(text) == ["Loan note", "Equipment loan"]
    assert re.search(rf'<select name="record_specification"[^>]*>(?:(?!</select>).)*<option value="{yard.loans}" selected', text, re.S)
    ref = saved(yard, kind, "Mine", yard.loans)
    assert written_for.linked(held(yard, ref)) == yard.loans
    assert lines(page(yard, f"/records/{ref}")) == ["Loan note", "Equipment loan"]
    again = page(yard, f"/records/{ref}?edit=1")
    assert 'name="record_specification"' not in again and lines(again) == ["Loan note", "Equipment loan"]


def test_what_is_left_says_the_usual_one(yard):
    assert "Its usual workflow:</small> <b>Lend equipment</b>" in page(yard, new(WORKFLOWS, yard.loans))
    assert "Its usual screens" in page(yard, new(SCREENS, yard.loans))


def test_a_type_added_to_the_record_specification_is_in_all_three(yard):
    mine = [saved(yard, kind, "Mine", yard.loans) for kind in (WORKFLOWS, SCREENS)]
    permissions = specs.written_for(yard, yard.loans)
    approve(yard, change(yard, yard.loans, types=offers("LoanNote", "EquipmentLoan", "Sketch")))
    for ref in mine:
        assert lines(page(yard, f"/records/{ref}?edit=1"))[-1] == "Sketch"
    said = page(yard, f"/records/{permissions}", "amara").partition('id="who-may-h"')[2]
    assert "Sketch" in said, re.sub(r"<[^>]+>", " ", said)[:700]


def test_a_line_of_a_type_that_was_taken_out_is_marked(yard):
    ref = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST),
                              record_specification={"reference": yard.loans}))
    approve(yard, change(yard, yard.loans, types=offers("Sketch")))
    text = page(yard, f"/records/{ref}")
    assert lines(text) == ["Sketch", "Equipment loan"] and text.count("Not used: the record specification doesn't list this type") == 1


def test_one_is_begun_with_the_lines_of_another_for_the_types_both_have(yard):
    by_post = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST),
                                  record_specification={"reference": yard.loans}))
    notes = approve(yard, draft(yard, RECORDS, name="Notes", types=offers("Sketch")))
    copy = f"&copy={urllib.parse.quote(by_post, safe='')}"
    other = approve(yard, draft(yard, RECORDS, name="Also loans", types=offers("EquipmentLoan")))
    assert ("workflows.0.workflow", [POST]) in browser_form(yard, "liam", new(WORKFLOWS, other, copy)).items()
    assert POST not in str(browser_form(yard, "liam", new(WORKFLOWS, notes, copy)))


def test_the_record_specification_lists_what_is_written_for_it_and_offers_what_is_missing(yard):
    text = page(yard, f"/records/{yard.loans}", "amara")   # (a policy owner: they alone write who may do what)
    section = text.partition('id="for-h"')[2].partition("</section>")[0]
    assert section.count("None yet.") == 3 and section.count("Write one</a>") == 3
    for kind in (PERMISSIONS, WORKFLOWS, SCREENS):
        assert new(kind, yard.loans) in section
    saved(yard, WORKFLOWS, "Mine", yard.loans)
    assert page(yard, f"/records/{yard.loans}", "amara").partition("<main")[2].count(">Mine</a>") == 1   # (said once)
    section = page(yard, f"/records/{yard.loans}", "amara").partition('id="for-h"')[2].partition("</section>")[0]
    assert section.count("Write one</a>") == 2 and "Mine" in section and "not in force yet" in section
    chosen = page(yard, new(PERMISSIONS, yard.loans), "amara")
    assert re.search(rf'(value="{yard.loans}"[^>]*(selected|checked))|((selected|checked)[^>]*value="{yard.loans}")', chosen), chosen[chosen.find("record_spec"):][:600]
    assert specifications.split(yard)


def test_one_the_reader_may_not_open_is_counted_not_named_and_nothing_is_copied_from_it(yard, monkeypatch):
    secret = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST),
                                 record_specification={"reference": yard.loans}))
    closed = App._record_closed
    monkeypatch.setattr(App, "_record_closed", lambda self, me, r: r == secret or closed(self, me, r))
    section = page(yard, f"/records/{yard.loans}").partition('id="for-h"')[2].partition("</section>")[0]
    assert "By post" not in section and secret not in section and "1 you may not open" in section
    copy = f"&copy={urllib.parse.quote(secret, safe='')}"
    assert "By post" not in page(yard, new(WORKFLOWS, yard.loans)).partition('class="spec-link"')[2].partition("</form>")[0]
    assert POST not in str([v for k, v in browser_form(yard, "liam", new(WORKFLOWS, yard.loans, copy)).items() if k.endswith(".workflow")])


def test_the_record_specification_of_one_written_cannot_be_changed_by_what_the_form_sends(yard):
    ref = saved(yard, WORKFLOWS, "Mine", yard.loans)
    fields = browser_form(yard, "liam", f"/records/{ref}?edit=1")
    assert "record_specification" not in fields
    send(yard, "liam", f"/records/{ref}/edit", fields)
    assert written_for.linked(held(yard, ref)) == yard.loans
