"""What is still open in a submission (modules/sbir/lib/screen.py): the card on its own page and the page with the whole list. Each fact is
shown as the files and records have it now, and what is not known is said in words. The organization is the one ``test_sbir`` builds; the
model is a stand-in, the office editor's page count is the test's own, and the clock is set. Everything is invented."""
import re
from datetime import datetime, timezone

import pytest

from conftest import CLOCK_AT, _hashes, snapshot_onto
from nova import reach as reachmod
from nova.hub import Invalid, NotFound
from test_dms_xlsx_fill import S1, blank, book, part, s
from test_sbir import AGENT, COST_NAMES, NOON, decide, firm, package_docs, read, web  # noqa: F401  (the fixtures and helpers shared with the batch tests)
from test_sbir_scores import CRITERIA, profile
from test_sbir_submission import (
    DEF_HEAD, DEFINITIONS, WF, accepted_defined, approve, fill_by_hand, fill_loop, open_item, pf, release, running, settle, stage,
    submitted, to_review, withdraw,
)
from test_dms_templates import docx, para, sdt
from test_sbir_template_missing import accept_only
from test_type_form_in_browser import opened
from test_web import call, token

CARD = PAGE = "sbir.still-open"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CLOSING, OPEN, PRICE, PAGES, SIGNED, SCORE = ("Closing date", "Fields still to fill", "Price against the cap", "Pages against the limit", "Signatures", "Score")
APPROVES, RELEASES = "\u201cI approve this submission for the agency\u201d", "\u201cI approve these documents for release\u201d"
PERSONS = {"pi_name": "Laura Chen", "eligibility": "yes", "signer": "Laura Chen", "approval": "Laura Chen"}   # what only a person answers
MAY = "budget_note"   # the one field its template says may stay empty


def workbook(total='<c r="B12"><v>98000</v></c>', cap='<c r="B13"><v>150000</v></c>', names=(("total_price", "Inputs!$B$12"), ("price_cap", "Inputs!$B$13")), **more):
    """The template's cost workbook, with the two cells Nova reads below its last field: a total and a cap (each a cell's XML)."""
    return book([*COST_NAMES, *names], inputs={
        1: [s("Engagement inputs", "A1")], 2: [s("Client", "A2"), blank("B2")], 3: [s("Rate", "A3"), blank("B3", 2)], 4: [s("Start", "A4"), blank("B4", 1)],
        **({12: [total]} if total else {}), **({13: [cap]} if cap else {})}, **more)


def _documents(h, ref):
    """The defined template's four documents (a cover sheet, a cost workbook with the two cells, certifications, a budget note)."""
    from test_sbir_submission import _defined_documents
    _defined_documents(h, ref)
    priya, at = h.member("priya"), package_docs(h, ref)["Cost workbook"]
    h.update_record(priya, at, {"file": h.add_file(priya, "Document", workbook(template=True), "Cost workbook.xltx", XLSX.replace("sheet.sheet", "sheet.template"))})
    rows = [[*r[:7], "no", *r[8:]] if r[0] == MAY else r for r in DEFINITIONS]
    sheet = next(m for m in h.pack.modules if m.id == "dms").module.lib.xlsx_write.workbook([{"header": c} for c in DEF_HEAD], rows)
    h.update_record(priya, ref, {"field_definitions": h.add_file(priya, "Template", sheet, "definitions.xlsx", XLSX)})


def _ready(h, ref):
    h.ref, h.docs, h.screen = ref, package_docs(h, ref), h._lib.screen
    h.engine._now = NOON
    h.screen._READ.clear()
    h.screen._PAGES.clear()
    return h


@pytest.fixture
def filling(firm):
    """A submission (Ethan's) the analyst agent has not begun to fill."""
    return _ready(firm, snapshot_onto(firm, "sbir:still-open-filling", lambda h: accepted_defined(h, build=_documents)["DEMO-C01-01"]))


def _to_the_sme(h):
    ref = accepted_defined(h, build=_documents)["DEMO-C01-01"]
    fill_loop(h, ref)
    return ref


@pytest.fixture
def drafting(firm):
    """The same submission, filled by the analyst agent and with its SME: what only a person answers is marked."""
    return _ready(firm, snapshot_onto(firm, "sbir:still-open-drafting", _to_the_sme))


def card(h, who="ethan", ref=None):
    """The card as ``who`` is shown it: ``{fact: (tag, tone, detail)}``; None when there is none."""
    ref = ref or h.ref
    got = h.pack.panels[CARD]["show"](h, h.member(who), ref, h.redact(h.member(who), read(h, ref)))
    return got and {r["text"]: (r["tags"][0]["text"], r["tags"][0]["tone"], r["detail"]) for r in got["rows"]}


def said(h, fact, who="ethan", ref=None):
    """One of the six facts, as the page of the one submission says it to ``who``: ``(tag, tone, detail)``."""
    r = rows(page(h, who, of=h.key_of(ref or h.ref)))[fact]
    return r["tags"][0]["text"], r["tags"][0]["tone"], r["detail"]


def page(h, who="ethan", **query):
    return h.pack.pages[PAGE]["show"](h, h.member(who), query)


def rows(shown):
    """Each row of the page by its text."""
    return {r["text"]: r for sec in shown.get("sections") or [] for r in sec["rows"]}


def tags(row):
    return [t["text"] for t in row["tags"]]


def patch(h, ref=None, **fields):
    ref = ref or h.ref
    h.records.update(ref.split("/", 1)[0], ref.split("/", 1)[1], {**read(h, ref), **fields})


def put(h, title, data, name=None):
    """``data`` in place of a document's file, as a person saving it leaves it."""
    was = read(h, h.docs[title])["file"]
    ethan = h.member("ethan")
    h.update_record(ethan, h.docs[title], {"file": h.add_file(ethan, "Document", data, name or was["name"], was["contentType"] if name is None else "application/pdf")})


def named(h, title):
    return f"{h.key_of(h.docs[title])} {title}"


# ===================================================================================================================== the card
def test_the_card_names_only_what_is_open_or_over_at_each_stage_and_is_gone_when_nothing_is(drafting):
    """The price stays on it, whatever it is, while a workbook has one: where else it is said waits for the owner (#600)."""
    h = drafting
    at = lambda: (stage(h, h.ref), card(h) and sorted(card(h)))   # noqa: E731 - None: no card at all, not one with nothing on it
    assert at() == ("drafting", [OPEN, PRICE])
    fill_by_hand(h, h.ref, PERSONS)
    assert at() == ("drafting", [PRICE])
    put(h, "Cost workbook", h.db.get_file(read(h, h.docs["Budget note"])["file"]["blob"])[0], "Cost.docx")      # none of its files gives a price now
    assert at() == ("drafting", None)
    to_review(h, h.ref)
    assert at() == ("review", None)
    approve(h, h.ref)
    assert at() == ("controller", None)
    release(h, h.ref)
    assert at() == ("released", None)
    submitted(h, h.ref)
    assert at() == ("with-agency", None)


def test_the_card_says_what_waits_for_the_agent_while_it_fills_the_documents(filling):
    h = filling
    assert stage(h, h.ref) == "filling" and sorted(card(h)) == [OPEN, PRICE] and "the SBIR analyst agent (3)" in card(h)[OPEN][2]


# ======================================================================================================================= its details
FULL = {"approver": "daniel", "returned_because": "The budget is thin.", "gaps": "No letter of support.", "branch": "Harbour office", "fit": "strong", "reason": "It is what the firm makes.",
        "manager": "daniel", "submitted_on": "2027-01-20", "confirmation": "DEMO-9", "result": "selected", "result_on": "2027-03-01", "result_note": "Well argued.",
        "dossier_note": "Read before the fill.", "withdrawn_reason": "No longer asked for.", "limits": {"pages": {"Cover sheet": 2}}}


def details(h, web, who="ethan"):
    """``[(tab, [label])]`` of the submission's fields, as the tabs of its page draw them."""
    def read_tab(query=""):
        status, html = call(web, "GET", f"/records/{h.ref}{query}", token(h, who))
        assert status == 200
        return html
    first = read_tab()
    tabs = re.findall(r'<a href="(\?tab=(?:details|screen-[\w-]+))#tabs"[^>]*>(.*?)</a>', first)
    out = []
    for query, name in tabs:
        kv = read_tab(query).split('<div class="rec-tab"', 1)[1].split("<table class='kv rec-details'>", 1)[1].split('<div class="kv-foot"', 1)[0]
        kv = re.split(r"<tr><th>(?:Assignee|Reporter|Followers)</th>", kv)[0]   # (what every record's tab ends in)
        out.append((name, [re.sub("<[^>]+>", "", x) for x in re.findall(r"<tr(?: class='kv-\w+')?><th(?: colspan=2 scope=colgroup)?>(.*?)</th>(?=<td|</tr>)", kv)]))
    return out


def test_the_fields_are_on_tabs_and_every_field_shown_before_is_still_shown(drafting, web, monkeypatch):  # noqa: F811
    h = drafting
    assert [name for name, _ in details(h, web)] == ["Submission", "Topic", "Agent review", "More"]             # nothing is with the agency yet: no tab for it
    dossier = h.add_file(h.member("priya"), "SbirPackage", b"%PDF-1.4 study", "Study.pdf", "application/pdf")
    patch(h, **FULL, dossier=dossier, portal_checklist=[{"name": "Cover page"}])
    got = details(h, web)
    assert [name for name, _ in got] == ["Submission", "Topic", "Agent review", "Agency", "More"]
    assert got[0][1][:2] == ["Closes", "SME"] or got[0][1][:3] == ["Name", "Closes", "SME"]
    assert "Typed into the portal" in got[3][1] and "Deep research (internal, not checked by a person)" in got[2][1]
    rt, view = h.record_type("SbirPackage"), h.screen_for(h.record_type("SbirPackage"), "view")
    assert {f["name"] for f in rt.fields if f.get("show", True) is not False and f["name"] != "status"} <= set(view.fields)   # with no value on it too
    real = h.screen_for
    monkeypatch.setattr(h, "screen_for", lambda rt, name, rec=None: None if name == "view" else real(rt, name, rec))
    ((_, before),) = details(h, web)                                                                              # as the type drew them with no screen
    assert len(before) >= 25 and set(before) <= {x for _, labels in got for x in labels}
    assert sorted(x for _, labels in got for x in labels) == sorted({x for _, labels in got for x in labels})      # each once


@pytest.mark.integration   # a browser
def test_all_eight_tabs_of_a_submission_fit_a_phone(drafting):
    """Each tab can be seen and none makes the page wider than the screen. (Undo: ``nav.tabs`` with no ``flex-wrap``.)"""
    h = drafting
    patch(h, **FULL, portal_checklist=[{"name": "Cover page", "guidance": "At most 250 words, with no figures. " * 6}])
    with opened(h, window=(390, 800)) as at:
        at.go(f"/records/{h.ref}", "ethan")
        tabs = at.run("[...document.querySelectorAll('#tabs a')].map((a) => [a.textContent.replace(/ \\d+$/, ''), a.getAttribute('href')])")
        assert [name for name, _ in tabs] == ["Submission", "Topic", "Agent review", "Agency", "More", "Linked", "History", "Work"]   # (nobody has signed it: no tab for that)
        for name, href in tabs:
            at.go(f"/records/{h.ref}{href}")
            assert at.run("document.documentElement.scrollWidth <= window.innerWidth"), name
            assert at.run("[...document.querySelectorAll('#tabs a')].every((a) => a.getBoundingClientRect().right <= window.innerWidth)"), name


# ================================================================================================================ the closing date
def test_the_days_left_are_counted_in_the_organizations_own_day_and_said_in_words(filling):
    h = filling
    assert read(h, h.ref)["close_date"] == "2027-01-22"
    for now, want in ((datetime(2026, 12, 1, 9, 0), ("In 52 days", "")), (datetime(2027, 1, 14, 9, 0), ("In 8 days", "waiting")),
                      (datetime(2027, 1, 21, 23, 59), ("In 1 day", "attention")), (datetime(2027, 1, 22, 9, 0), ("Today", "attention")),
                      (datetime(2027, 1, 23, 0, 1), ("1 day ago", "attention")), (datetime(2027, 1, 30, 9, 0), ("8 days ago", "attention")),
                      # three in the morning of the 21st in Greenwich is still the evening of the 20th in Toronto
                      (datetime(2027, 1, 21, 3, 0, tzinfo=timezone.utc), ("In 2 days", "attention"))):
        h.engine._now = now
        assert said(h, CLOSING) == (*want, "2027-01-22"), now
    patch(h, close_date=None)
    assert said(h, CLOSING) == ("Not known", "attention", "No closing date is written on this submission.")


# =========================================================================================================== what is still to fill
def test_what_is_open_is_said_by_document_and_by_who_must_answer_while_the_agent_fills_it(filling):
    h = filling
    tag, tone, detail = card(h)[OPEN]
    left = pf(h).still_to_fill(h, h.ref, required_only=True)                                        # what stops it from being sent on
    n = sum(len(f) for _, _, f in left)
    assert (tag, tone) == (f"{n} open", "attention") and n == 7
    assert detail == f"In {len(left)} documents, for Ethan Bouchard (4) and the SBIR analyst agent (3). 1 more field may stay empty."
    shown = rows(page(h, of=h.key_of(h.ref)))
    assert {shown[named(h, h_)]["ref"] for h_ in ("Cover sheet", "Cost workbook", "Certifications", "Budget note")} == {r for r, _, _ in left}
    assert shown[named(h, "Cover sheet")]["lines"] == ["The SBIR analyst agent: Technical abstract", "Ethan Bouchard: Principal investigator"]
    assert tags(shown[named(h, "Cover sheet")]) == ["2 open"]
    assert shown[named(h, "Certifications")]["lines"] == ["Ethan Bouchard: Eligibility claim, Signer"]
    assert shown[named(h, "Cost workbook")]["lines"] == ["The SBIR analyst agent: Rate, Start"]


def test_once_the_agent_has_filled_what_it_can_the_rest_is_its_smes_and_nothing_else_is_listed(drafting):
    h = drafting
    assert card(h)[OPEN] == ("4 open", "attention", "In 3 documents, for Ethan Bouchard (4).")
    shown = page(h, of=h.key_of(h.ref))
    assert named(h, "Cost workbook") not in rows(shown) and shown["sections"][1]["lines"] == ["1 document has nothing open and is not listed."]
    fill_by_hand(h, h.ref, PERSONS)
    assert OPEN not in card(h) and said(h, OPEN) == ("None", "done", "")
    assert page(h, of=h.key_of(h.ref))["sections"][1] == {"title": f"{h.key_of(h.ref)} documents, and who must answer", "lines": ["No document has anything open."], "rows": []}
    put(h, "Cost workbook", workbook())                                                             # a field emptied now is the SME's: the agent is done with this submission
    assert card(h)[OPEN] == ("3 open", "attention", "In 1 document, for Ethan Bouchard (3).")


def test_an_open_field_waits_for_a_person_when_no_agent_can_answer_it(filling):
    h = filling
    agents = "the SBIR analyst agent (3)"
    assert agents in card(h)[OPEN][2]
    item = open_item(h, running(h, h.ref), "fill")
    h.db.items.set(item["id"], {"persons_only": 1, "assignee": "ethan"})                           # the agent gave it up to the SME
    assert card(h)[OPEN][2].startswith("In 4 documents, for Ethan Bouchard (7).")
    h.db.items.set(item["id"], {"assignee": None})                                                  # for a person, whoever takes it
    assert card(h)[OPEN][2].startswith("In 4 documents, for Ethan Bouchard (7).")
    h.db.items.set(item["id"], {"persons_only": 0})
    assert agents in card(h)[OPEN][2]
    h.db.members.set(AGENT, {"status": "suspended"})                                               # and with no agent at work, nobody else is left
    assert card(h)[OPEN][2].startswith("In 4 documents, for Ethan Bouchard (7).")
    patch(h, sme=None)                                                                              # no person is named: the group
    assert "for anyone in SBIR subject-matter expert (7)" in card(h)[OPEN][2]


def test_a_field_that_signs_is_a_persons_even_when_the_template_does_not_say_so(filling, monkeypatch):
    h = filling
    monkeypatch.setattr(pf(h), "definitions_of", lambda hub, pkg: {})                              # a template that defines none of its fields
    put(h, "Certifications", docx(para("Eligible: ", sdt(11, "eligibility", "Eligibility claim")), para("By: ", sdt(12, "signer", "Signature of the signer"))))
    assert rows(page(h, of=h.key_of(h.ref)))[named(h, "Certifications")]["lines"] == ["The SBIR analyst agent: Eligibility claim", "Ethan Bouchard: Signature of the signer"]


def test_only_an_agents_fields_open_asks_nothing_of_a_person_yet(filling):
    h = filling
    fill_by_hand(h, h.ref, PERSONS)
    assert card(h)[OPEN][:2] == ("3 open", "waiting")


def test_a_document_whose_file_cannot_be_read_is_never_said_to_be_filled(drafting):
    h = drafting
    fill_by_hand(h, h.ref, PERSONS)
    was = read(h, h.docs["Cover sheet"])["file"]
    broken = h.add_file(h.member("ethan"), "Document", b"PK\x03\x04 not a Word document", was["name"], was["contentType"])
    patch(h, h.docs["Cover sheet"], file=broken)
    assert card(h)[OPEN] == ("Not known", "attention", f"{named(h, 'Cover sheet')} could not be read.")
    assert tags(rows(page(h, of=h.key_of(h.ref)))[named(h, "Cover sheet")]) == ["Could not be read"]


def test_a_document_left_blank_on_purpose_is_not_open(drafting):
    h = drafting
    patch(h, h.docs["Certifications"], left_blank=True, blank_because="Not asked for in this phase.")
    assert next(m for m in h.pack.modules if m.id == "dms").module.lib.left_blank.is_blank(read(h, h.docs["Certifications"]))
    assert card(h)[OPEN] == ("2 open", "attention", "In 2 documents, for Ethan Bouchard (2).")
    assert named(h, "Certifications") not in rows(page(h, of=h.key_of(h.ref)))


def test_a_submission_that_may_be_sent_with_fields_open_says_so(drafting):
    h = drafting
    patch(h, every_field_required=False)
    assert card(h)[OPEN][2] == "In 3 documents, for Ethan Bouchard (4). It may be sent on with fields open."


# ==================================================================================================================== the price
def test_the_price_and_the_cap_are_the_workbooks_own_cells(drafting):
    h, at = drafting, named(drafting, "Cost workbook")
    assert card(h)[PRICE] == ("98,000 of 150,000", "done", f"From {at}.")
    for total, cap, want in (
            ('<c r="B12"><f>B3*2</f><v>150000.5</v></c>', '<c r="B13"><v>150000</v></c>', ("0.50 over", "attention", f"150,000.50, and the cap is 150,000. From {at}.")),
            ('<c r="B12"><v>150000</v></c>', '<c r="B13"><v>150000</v></c>', ("150,000 of 150,000", "done", f"From {at}.")),
            ('<c r="B12"><f>B3*2</f></c>', '<c r="B13"><v>150000</v></c>', ("Not known", "attention", f"The cell total_price of {at} is empty, or the workbook has not worked it out yet.")),
            ('<c r="B12" t="e"><f>B3*2</f><v>#VALUE!</v></c>', '<c r="B13"><v>150000</v></c>',
             ("Not known", "attention", f"The cell total_price of {at} shows #VALUE!: a cell it is worked out from holds no number.")),
            ('<c r="B12" t="inlineStr"><is><t>{REQUIRES INPUT}</t></is></c>', '<c r="B13"><v>150000</v></c>', ("Not known", "attention", f"The cell total_price of {at} holds {{REQUIRES INPUT}}.")),
            ('<c r="B12" t="inlineStr"><is><t>to be agreed</t></is></c>', '<c r="B13"><v>150000</v></c>', ("Not known", "attention", f"The cell total_price of {at} holds no number.")),
            ('<c r="B12" t="inlineStr"><is><t>98 000,50</t></is></c>', '<c r="B13"><v>150000</v></c>', ("Not known", "attention", f"The cell total_price of {at} holds no number.")),
            ('<c r="B12" t="inlineStr"><is><t>$ 98,000.50</t></is></c>', '<c r="B13"><v>1.5E5</v></c>', ("98,000.50 of 150,000", "done", f"From {at}.")),
            ('<c r="B12"><v>98000</v></c>', None, ("98,000, cap not known", "waiting", f"From {at}. The cell price_cap of {at} is empty, or the workbook has not worked it out yet."))):
        put(h, "Cost workbook", workbook(total, cap))
        assert card(h)[PRICE] == want, total


def test_a_price_whose_workbook_has_cells_left_empty_for_a_person_is_said_to_be_so_far(drafting):
    """The total adds up without them (#483), so it is no longer an error, and it is not the price either."""
    h, at = drafting, named(drafting, "Cost workbook")
    dms = next(m for m in h.pack.modules if m.id == "dms").module.lib
    short = "2 cells are left empty for a person to fill, so the total may be short."

    def worked_out(total: int) -> bytes:
        """The workbook with its rate and its start marked, then worked out by the office editor."""
        out = dms.xlsx_fill.fill(workbook('<c r="B12"><f>B3*2</f></c>'), {}, mark=["rate", "start"])
        return dms.office_flip.rewrite(out, {S1: part(out, S1).replace("<f>B3*2</f>", f"<f>B3*2</f><v>{total}</v>").encode()})
    put(h, "Cost workbook", worked_out(98000))
    assert card(h)[PRICE] == ("98,000 of 150,000 so far", "attention", f"From {at}. {short}")
    put(h, "Cost workbook", worked_out(160000))
    assert card(h)[PRICE] == ("10,000 over", "attention", f"160,000, and the cap is 150,000. From {at}. {short}")
    names = (("fill_total_price", "Inputs!$B$12"), ("price_cap", "Inputs!$B$13"))
    put(h, "Cost workbook", dms.xlsx_fill.fill(workbook('<c r="B12" s="2"/>', names=names), {}, mark=["total_price"]))
    assert card(h)[PRICE] == ("Not known", "attention", f"The cell total_price of {at} holds {{REQUIRES INPUT}}.")


def test_a_workbook_that_names_no_price_or_no_cap_is_said_in_words_and_no_figure_is_guessed(drafting):
    h = drafting
    put(h, "Cost workbook", workbook(names=(("total_price", "Inputs!$B$12"),)))
    assert card(h)[PRICE] == ("98,000, cap not known", "waiting", f"From {named(h, 'Cost workbook')}. No workbook here has a cell named price_cap.")
    put(h, "Cost workbook", workbook(names=()))
    assert PRICE not in card(h) and said(h, PRICE) == ("Not known", "", "No workbook here has a cell named total_price.")
    for place, why in (("Nowhere!$B$12", "names no cell of the workbook"), ("#REF!", "names no cell of the workbook"), ("Inputs!$B$12:$B$13", "names more than one cell")):
        put(h, "Cost workbook", workbook(names=(("total_price", place),)))
        assert card(h)[PRICE] == ("Not known", "attention", f"The cell total_price of {named(h, 'Cost workbook')} {why}."), place
    put(h, "Cost workbook", workbook(names=(("total_price", "'inputs'!B12:C12"), ("price_cap", "Inputs!$B$13")), merges=("B12:C12",)))
    assert card(h)[PRICE][0] == "98,000 of 150,000"                                                  # a merged cell is one cell


def test_a_price_a_person_or_the_agent_fills_in_is_read_and_two_workbooks_that_differ_are_said(drafting):
    h, S = drafting, drafting.screen
    data = workbook(names=(("fill_total_price", "Inputs!$B$12"), ("Price_Cap", "Inputs!$B$13")))
    dms = next(m for m in h.pack.modules if m.id == "dms").module.lib
    got = S._cells(dms.xlsx_fill, dms.office_flip, data)
    assert {k: str(c["value"]) for k, c in got.items()} == {"total_price": "98000", "price_cap": "150000"}
    read_ = {"cells": [("A", got), ("B", {"total_price": got["price_cap"]})]}
    row = S._price(h, {}, read_)
    assert tags(row) == ["Two prices"] and row["detail"] == "The workbooks differ: 98,000 in A and 150,000 in B."


# ==================================================================================================================== the pages
def counts(h, monkeypatch, **pages):
    """The office editor counts each Word document as ``pages`` says (by its title); how often it was asked."""
    asked = []
    of = {h.db.get_file(read(h, h.docs[t.replace("_", " ")])["file"]["blob"])[0]: n for t, n in pages.items()}
    monkeypatch.setattr(pf(h), "pdf_pages", lambda data, ext: asked.append(1) or of.get(data))
    return asked


def test_the_pages_are_counted_by_the_page_alone_and_as_the_check_that_stops_it_counts_them(drafting, monkeypatch):
    h, one = drafting, {"of": drafting.key_of(drafting.ref)}
    cover, budget = named(h, "Cover sheet"), named(h, "Budget note")
    patch(h, limits={"pages": {"Cover Sheet": 2, "Budget note": 5}})
    asked = counts(h, monkeypatch, Cover_sheet=2, Budget_note=6)
    assert PAGES not in card(h) and not asked                                                          # the card counts none, and names only what is over
    row = rows(page(h, **one))[PAGES]
    assert tags(row) == ["1 document over"] and row["tags"][0]["tone"] == "attention" and row["detail"] == f"{budget}: 6 of 5 and {cover}: 2 of 2."
    assert tags(rows(page(h, **one))[budget]) == ["1 open", "6 pages, limit 5"] and len(asked) == 2                    # counted once, however often it is shown
    assert card(h)[PAGES] == ("1 document over", "attention", f"{budget}: 6 of 5.")                               # and the card knows it from then on: it names what is over
    problems, _ = pf(h).limit_problems(h, read(h, h.ref), h.member("priya"))
    assert problems == [f"{budget} is 6 pages, 1 more than the 5 it may have"]                                     # what stops it says the same
    patch(h, limits={"pages": {"Budget note": 6}})
    assert PAGES not in card(h) and said(h, PAGES) == ("Within it", "done", f"{budget}: 6 of 6.")


def test_pages_that_cannot_be_counted_are_said_never_shown_as_none(drafting, monkeypatch):
    h, one = drafting, {"of": drafting.key_of(drafting.ref)}
    cover, budget, cost = named(h, "Cover sheet"), named(h, "Budget note"), named(h, "Cost workbook")
    patch(h, limits={"pages": {"Cover sheet": 2, "Budget note": 5, "Cost workbook": 3}})
    counts(h, monkeypatch, Budget_note=1)                                                       # the editor makes nothing of the cover sheet
    row = rows(page(h, **one))[PAGES]
    assert tags(row) == ["Not all counted"] and row["detail"] == (
        f"{budget}: 1 of 5. Not a Word document, so not counted: {cost} (at most 3). "
        f"The office editor could not count the pages (it may not be set up): {cover} (at most 2).")
    h.screen._PAGES.clear()
    monkeypatch.setattr(h.screen, "COUNTED", 1)                                                  # a view lays out only so many files: the next one goes on
    asked = counts(h, monkeypatch, Budget_note=6, Cover_sheet=1)
    assert f"Not counted yet: {cover} (at most 2)." in rows(page(h, **one))[PAGES]["detail"] and len(asked) == 1
    assert card(h)[PAGES][2] == (f"{budget}: 6 of 5. Not a Word document, so not counted: {cost} (at most 3). "
                                 "1 document with a limit is not counted yet: the page linked above counts it.")
    assert "Not counted yet" not in rows(page(h, **one))[PAGES]["detail"] and len(asked) == 2


def test_with_no_page_limit_the_reason_is_said(drafting):
    h = drafting
    assert said(h, PAGES) == ("No limit known", "", "Its solicitation has no approved profile, so no page limit is known.")
    profile(h, h.ref, CRITERIA)
    assert said(h, PAGES) == ("No limit known", "", "No page limit is named in the solicitation.")
    profile(h, h.ref, CRITERIA, page_limits=[{"phase": "II", "document": "Cover sheet", "max_pages": 2}])        # the other phase's
    assert said(h, PAGES)[2] == "No page limit is named in the solicitation."
    profile(h, h.ref, CRITERIA, page_limits=[{"phase": "I", "document": "Cover sheet", "max_pages": 2}])
    assert said(h, PAGES)[2] == "The solicitation names page limits, but its profile was approved after this submission was made: nothing checks them here."
    patch(h, limits={"pages": {"Letters of support": 2}})
    assert said(h, PAGES) == ("Not known", "", "The solicitation's page limits name none of the documents you may open here.")
    assert PAGES not in card(h)


# =============================================================================================================== the signatures
def test_the_signatures_still_missing_are_named_with_who_gives_them_and_one_from_before_a_return_does_not_count(drafting):
    h = drafting
    fill_by_hand(h, h.ref, PERSONS)
    both = f"Anyone in SBIR manager has to sign {APPROVES}. Anyone in Document controller has to sign {RELEASES}."
    assert said(h, SIGNED) == ("2 missing", "waiting", both)
    to_review(h, h.ref)
    assert said(h, SIGNED) == ("2 missing", "waiting", both.replace("Anyone in SBIR manager", "Daniel MacDonald"))
    approve(h, h.ref)
    assert said(h, SIGNED) == ("1 missing", "waiting", f"Daniel MacDonald signed {APPROVES} on {CLOCK_AT.date()}. Priya Singh has to sign {RELEASES}.")
    decide(h, "priya", h.ref, WF, "control", "return", comment="The budget note is thin.")
    settle(h, h.ref)
    assert said(h, SIGNED) == ("2 missing", "waiting", both)                                     # the SME picks the manager again
    to_review(h, h.ref)
    approve(h, h.ref)
    release(h, h.ref)
    assert stage(h, h.ref) == "released"                                                          # signed for good, and still to submit: the days still count
    assert said(h, SIGNED)[:2] == ("All given", "done") and said(h, CLOSING)[0] == "In 52 days"


def test_a_signature_whose_submission_changed_since_is_missing_again(drafting):
    h = drafting
    fill_by_hand(h, h.ref, PERSONS)
    approve(h, to_review(h, h.ref))
    assert said(h, SIGNED)[0] == "1 missing"
    patch(h, h.docs["Budget note"], title="Another budget note")                                   # one of the documents the manager signed for
    tag, _, detail = said(h, SIGNED)
    assert tag == "2 missing" and f"Daniel MacDonald has to sign {APPROVES}: what was signed has changed since." in detail


# ==================================================================================================================== the score
def scored(h, *suggestions, rounds=({"n": 1, "closed": True, "criteria": [{"name": "Technical merit", "weight": 2, "score": 4}, {"name": "The team", "weight": 1, "score": 2}]},)):
    patch(h, assessment={"rounds": [{"title": "First score", "checks": [], **r} for r in rounds], "suggestions": [
        {"n": n, "round": 1, "document": h.docs[t], "place": "Team", "about": "The team", "wrong": wrong, "gain": "some", "who": "person", "change": "Name them.", "state": state}
        for n, (t, wrong, state) in enumerate(suggestions, 1)]})


def test_the_score_is_document_controls_total_with_how_many_suggestions_are_open(drafting):
    h = drafting

    score = lambda: [said(h, SCORE)[n] for n in (0, 2)]   # noqa: E731
    assert score() == ["Not scored", "No score was made: no agent here can do it (it needs an active agent in the SBIR reviewer group, with the reviewer's skill)."]
    scored(h)
    assert score() == ["3.3 of 5", "An agent's estimate. No suggestion is open."]
    scored(h, ("Cover sheet", True, "open"), ("Cover sheet", False, "open"), ("Budget note", False, "done"))
    assert score()[1] == "An agent's estimate. 2 suggestions open, 1 about a statement that may be wrong."
    shown = rows(page(h, of=h.key_of(h.ref)))
    assert tags(shown[named(h, "Cover sheet")]) == ["1 open", "2 suggestions"] and tags(shown[named(h, "Budget note")]) == ["1 open"]
    scored(h, rounds=({"n": 1, "closed": True, "criteria": [{"name": "Technical merit", "weight": 2, "score": 4}, {"name": "The team", "weight": 1, "score": None}]},))
    assert score() == ["4.0 of 5", "An agent's estimate. 1 of 2 criteria scored. No suggestion is open."]
    scored(h, rounds=({"n": 1, "closed": False, "criteria": [{"name": "Technical merit", "weight": 2, "score": None}]},))
    assert score() == ["Not scored", "It is being scored."]
    patch(h, assessment=None)
    assert score() == ["Not scored", "No agent has scored it."]


# ================================================================================================== who sees what, and what never happens
def kept_from(monkeypatch, who, *refs):
    """The hub keeps these records out of ``who``'s reach, and of nobody else's."""
    real = reachmod.Reach.kept_by

    def kept_by(self, rec):
        ref = rec if isinstance(rec, str) else f"{(rec or {}).get('resourceType')}/{(rec or {}).get('id')}"
        return "unlisted" if (self.member or {}).get("id") == who and ref in refs else real(self, rec)
    monkeypatch.setattr(reachmod.Reach, "kept_by", kept_by)


def test_a_document_the_reader_may_not_open_leaves_no_trace_neither_its_title_nor_a_count(drafting, monkeypatch):
    h = drafting
    patch(h, limits={"pages": {"Certifications": 2, "Cost workbook": 3}})
    scored(h, ("Certifications", True, "open"), ("Budget note", False, "open"))
    counts(h, monkeypatch, Certifications=9)
    seen = rows(page(h, "chloe", of=h.key_of(h.ref)))
    assert "9 of 2" in seen[PAGES]["detail"] and tags(seen[named(h, "Certifications")]) == ["2 open", "9 pages, limit 2", "1 suggestion"]
    assert card(h, "chloe")[OPEN][0] == "4 open" and card(h, "chloe")[PRICE][0] == "98,000 of 150,000"
    assert card(h, "chloe")[PAGES][2].startswith(f"{named(h, 'Certifications')}: 9 of 2.")
    kept_from(monkeypatch, "chloe", h.docs["Certifications"], h.docs["Cost workbook"])
    shown, facts = page(h, "chloe", of=h.key_of(h.ref)), card(h, "chloe")
    for text in (str(shown), str(facts)):
        assert "Certifications" not in text and "Cost workbook" not in text and h.key_of(h.docs["Certifications"]) not in text and "98,000" not in text
    assert facts == {OPEN: ("2 open", "attention", "In 2 documents, for Ethan Bouchard (2).")}
    assert said(h, PRICE, "chloe") == ("Not known", "", "No workbook here has a cell named total_price.")
    assert said(h, PAGES, "chloe") == ("Not known", "", "The solicitation's page limits name none of the documents you may open here.")
    assert said(h, SCORE, "chloe")[2] == "An agent's estimate. 1 suggestion open." and "may be wrong" in said(h, SCORE)[2]
    assert shown["sections"][1]["lines"] == [""]                                                    # nor how many have nothing open
    assert card(h, "ethan")[OPEN][0] == "4 open"                                                    # whoever may open them sees them
    kept_from(monkeypatch, "chloe", *h.docs.values())
    assert card(h, "chloe") is None and said(h, OPEN, "chloe") == ("Not known", "", "There is no document here that you may open.")


def test_a_document_being_revised_is_read_as_its_reader_is_shown_it(drafting, monkeypatch):
    h = drafting
    at, was = h.docs["Certifications"], read(h, h.docs["Certifications"])
    filled = {**was, "file": read(h, h.docs["Cost workbook"])["file"]}                             # the revision in force: a file with nothing open
    monkeypatch.setattr(h, "in_force_rows", lambda recs: {at: {"data": filled}} if any(r["id"] == was["id"] for r in recs) else {})
    monkeypatch.setattr(h, "sees_draft", lambda member, ref: member["id"] == "ethan")
    assert card(h, "ethan")[OPEN][0] == "4 open" and card(h, "chloe")[OPEN][0] == "2 open"


def test_nothing_is_written_no_model_is_asked_and_no_file_is_read_twice(drafting, monkeypatch):
    h, dms = drafting, pf(drafting)
    monkeypatch.setattr(type(h.models), "complete", lambda *a, **k: pytest.fail("a model was asked"), raising=False)
    patch(h, limits={"pages": {"Cover sheet": 2}})
    counts(h, monkeypatch, Cover_sheet=1)
    opened, real = [], dms.document_file
    monkeypatch.setattr(dms, "document_file", lambda hub, doc: opened.append(doc["id"]) or real(hub, doc))
    for who in ("ethan", "daniel"):
        h.read_record(h.member(who), h.ref)                                                         # as opening the submission does: the hub writes down that they saw it
    before = _hashes(h.db.name)
    card(h)
    assert sorted(opened) == sorted(r.split("/", 1)[1] for r in h.docs.values())                    # each file opened once for its fields and figures
    card(h), page(h), page(h, "daniel", of=h.key_of(h.ref))
    assert len(opened) == len(h.docs) + 1                                                           # and once more, to be laid out for its pages
    assert _hashes(h.db.name) == before
    last = h.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    page(h, "chloe", of=h.key_of(h.ref))
    assert [(e["action"], e["actor"], e["subject"]) for e in h.db.events.find({"seq": {"$gt": last}})] == [("record.viewed", "chloe", h.ref)]
    put(h, "Certifications", h.db.get_file(read(h, h.docs["Budget note"])["file"]["blob"])[0])      # a saved file is another file: it is read again
    assert card(h)[OPEN][0] == "3 open"


def test_the_documents_are_read_in_one_query_however_many_there_are(drafting, monkeypatch):
    h = drafting
    refs = h.package_contents(h.ref)
    monkeypatch.setattr(h, "package_contents", lambda ref: list(refs))                              # the hub's own walk of a package's contents, not this screen's
    asked, real, many = [], h.records.read, h.records.read_many
    monkeypatch.setattr(h.records, "read", lambda t, i: asked.append(t) or real(t, i))
    monkeypatch.setattr(h.records, "read_many", lambda r: asked.append("many") or many(r))
    h.screen._documents(h, h.member("ethan"), h.ref)
    assert asked == ["many"] and len(refs) == 4


# ================================================================================================================= over, or not begun
def test_a_submission_the_agency_has_or_that_was_withdrawn_shows_no_card_and_its_page_says_which(drafting):
    h, of = drafting, drafting.key_of(drafting.ref)
    fill_by_hand(h, h.ref, PERSONS)
    release(h, approve(h, to_review(h, h.ref)))
    assert card(h) and h.key_of(h.ref) in str(page(h))
    submitted(h, h.ref)
    assert card(h) is None and page(h) == {"lines": ["No submission is being worked on."]}
    (sec,) = page(h, of=of)["sections"]
    assert sec["rows"] == [{"ref": h.ref, "text": "The submission", "detail": "It was submitted to the agency on 2026-12-01. The agency has not answered yet. Nothing is open."}]
    for result, words in (("selected", "The agency selected it for award."), ("not-selected", "The agency did not select it."), ("withdrawn", "It was withdrawn after it was submitted.")):
        patch(h, result=result)
        assert card(h) is None and page(h, of=of)["sections"][0]["rows"][0]["detail"] == f"{words} Nothing is open."


def test_a_withdrawn_submission_shows_no_card(drafting):
    h = drafting
    withdraw(h, h.ref)
    assert read(h, h.ref)["status"] == "withdrawn"
    assert card(h) is None and page(h) == {"lines": ["No submission is being worked on."]}
    assert page(h, of=h.key_of(h.ref))["sections"][0]["rows"][0]["detail"] == "It was withdrawn. Nothing is open."


def test_a_submission_with_no_documents_yet_says_why_and_who_has_to_act(firm):
    from test_sbir import assign_topics, kept
    h = firm
    batch = kept(h)
    assign_topics(h, batch, {"DEMO-C01-01": "ethan"})
    accept_only(h, batch)
    (sub,) = h.records.search("SbirPackage", limit=None)
    _ready(h, f"SbirPackage/{sub['id']}")
    assert stage(h, h.ref) == "template-missing" and not h.docs
    assert card(h) is None                                                                          # the strip says what it waits for
    assert said(h, OPEN) == ("No documents yet", "attention", "No released template is for its agency and phase: Priya Singh has to choose one.")
    assert said(h, PRICE)[0] == "Not known" and said(h, SIGNED)[0] == "2 missing" and said(h, CLOSING)[0] == "In 52 days"
    looking = h.screen._open(h, read(h, h.ref), {"documents": [], "at": {"state": "finding"}})        # the moment before, while Nova looks
    assert tags(looking) == ["No documents yet"] and looking["detail"] == "Nova is looking for the template of its agency and phase."
    shown = page(h, of=h.key_of(h.ref))
    assert len(shown["sections"]) == 1 and shown["sections"][0]["rows"][0]["tags"][0]["text"] == "Template missing"
    h.create_record(h.member("sophie"), "Agency", {"identifier": "DOE", "name": "Department of Energy"})
    decide(h, "priya", h.ref, WF, "pick", "new-template")
    assert stage(h, h.ref) == "template-coming" and not h.docs
    assert card(h) is None and said(h, OPEN) == ("No documents yet", "waiting", "A new template for its agency and phase is being made: Priya Singh has it released.")


# ==================================================================================================================== the page
def test_the_page_lists_every_submission_in_work_the_nearest_closing_date_first_and_one_alone_when_asked(drafting, monkeypatch):
    h = drafting
    keys = [h.key_of(h.ref)]
    for n, close in enumerate(("2027-01-10", None), 2):
        rec = h.records.create("SbirPackage", {**{k: v for k, v in read(h, h.ref).items() if k not in ("id", "meta", "resourceType")}, "close_date": close, "title": f"DEMO-C01-0{n} Another"})
        keys.append(h.key_of(f"SbirPackage/{rec['id']}"))
    first = [sec["title"].split(" ", 1)[0] for sec in page(h)["sections"] if "documents" not in sec["title"]]
    assert first == [keys[1], keys[0], keys[2]]                                                     # one with no closing date is last
    monkeypatch.setattr(h.screen, "SHOWN", 2)
    assert "1 more says what is open on its own page" in page(h)["lines"][1] and keys[2] not in str(page(h))
    assert {sec["title"].split(" ", 1)[0] for sec in page(h, of=keys[0])["sections"]} == {keys[0]}
    now = rows(page(h, of=keys[0]))["The submission"]
    assert now["ref"] == h.ref and tags(now) == ["With the SME"]
    assert now["detail"] == "With Ethan Bouchard: Finish the submission's documents, then send them to management, due 2027-01-12 23:59."
    h.engine._now = datetime(2027, 1, 13, 9, 0)
    assert tags(rows(page(h, of=keys[0]))["The submission"]) == ["With the SME", "Late"]


def test_who_has_it_now_is_nova_between_two_steps_and_a_step_that_failed_waits_for_an_owner(drafting):
    h, of = drafting, drafting.key_of(drafting.ref)
    run = running(h, h.ref)
    h.db.items.set(open_item(h, run, "finish")["id"], {"status": "done"})
    assert rows(page(h, of=of))["The submission"]["detail"] == "Nova is working on it."
    steps = h.db.runs.get(run["id"])["steps"]
    h.db.runs.set(run["id"], {"steps": {**steps, "next": {**steps.get("next", {}), "state": "failed"}}})
    assert rows(page(h, of=of))["The submission"]["detail"] == "Stuck: a step did not go through, and an owner of the organization can try it again."


def test_a_submission_that_is_not_there_and_one_out_of_reach_are_answered_alike_and_only_a_person_who_reads_them_may_open_the_page(drafting, monkeypatch):
    h, spec = drafting, drafting.pack.pages[PAGE]
    assert spec["exists"](h) and spec["may"](h, h.member("ethan")) and not spec["may"](h, h.member(AGENT))
    said = set()
    kept_from(monkeypatch, "chloe", h.ref)
    for of in (h.key_of(h.ref), h.ref, "SBIR-999", "SbirPackage/none", h.key_of(h.docs["Cover sheet"])):
        with pytest.raises(NotFound) as e:
            page(h, "chloe", of=of)
        said.add(str(e.value))
    assert said == {"there is no such submission"} and page(h, "chloe") == {"lines": ["No submission is being worked on."]}
    with pytest.raises(Invalid):
        spec["act"](h, h.member("ethan"), "anything", {})


def test_the_record_page_shows_the_card_with_its_link_and_the_link_opens_the_page(drafting, web):  # noqa: F811
    h = drafting
    status, html = call(web, "GET", f"/records/{h.ref}", token(h, "ethan"))
    shown = html.split("<h2>Ready in time?</h2>", 1)[1].split("</section>", 1)[0]
    assert status == 200 and "4 open" in shown and "98,000 of 150,000" in shown and "In 3 documents, for Ethan Bouchard (4)." in shown
    (link,) = re.findall(r'href="([^"]*/pages/sbir/still-open)"', shown)
    status, html = call(web, "GET", link, token(h, "ethan"))
    assert status == 200 and named(h, "Certifications") in html and "Ethan Bouchard: Eligibility claim, Signer" in html
    assert call(web, "GET", f"{link}?of={h.key_of(h.ref)}", token(h, "ethan"))[0] == 200 and call(web, "GET", f"{link}?of=SBIR-999", token(h, "ethan"))[0] == 404
    assert "/pages/sbir/still-open" in call(web, "GET", "/records/SbirPackage?as=list", token(h, "ethan"))[1]
