"""What is still open in a submission (modules/sbir/actions/still-open.py and open-documents.py): the two lists beside its own page, and the
view ``sbir-still-open`` of every submission under way. Each fact is shown as the files and records have it now. The organization is the one
``test_sbir`` builds; the model is a stand-in, the office editor's page count is the test's own, and the clock is set. Everything is invented."""
import re
import urllib.error
import urllib.request
from datetime import datetime

import pytest

from conftest import M, snapshot_onto
from nova import list_actions
from nova.limits import SEE
from test_dms_xlsx_fill import S1, blank, book, part, s
from test_sbir import AGENT, COST_NAMES, NOON, decide, firm, package_docs, read, web  # noqa: F401  (the fixtures and helpers shared with the batch tests)
from test_limits import may_limit
from test_sbir_submission import (
    DEF_HEAD, DEFINITIONS, WF, accepted_defined, approve, fill_by_hand, fill_loop, open_item, pf, release, running, settle, stage,
    submitted, to_review, withdraw,
)
from test_dms_templates import docx, para, sdt
from test_sbir_month_screen import Stay
from test_type_form_in_browser import opened
from test_web import call, token

FACTS, DOCUMENTS, VIEW = "sbir.still-open", "sbir.open-documents", "sbir-still-open"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
OPEN, PRICE, PAGES = "Fields still to fill", "Price against the cap", "Pages against the limit"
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
    h.ref, h.docs = ref, package_docs(h, ref)
    h.engine._now = NOON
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


def listed(h, key, who="ethan", ref=None):
    """The rows of one of the two lists, as ``who`` is shown them on the page of ``ref`` ("": in the view)."""
    return list_actions.worked_out(h, h.member(who), key, h.ref if ref is None else ref)


def card(h, who="ethan", ref=None):
    """The card as ``who`` is shown it: ``{fact: (tag, tone, detail)}``; None when there is none."""
    return {r["cells"][1]: (r["cells"][2], r["tone"], r["cells"][3] or "") for r in listed(h, FACTS, who, ref)["rows"]} or None


def documents(h, who="ethan"):
    """``{name: (what is open, who must answer)}`` of the list of documents, and under None the sentence on the rest."""
    return {r["cells"][0]["text"] if r["cells"][0] else None: (r["cells"][1], r["cells"][2]) for r in listed(h, DOCUMENTS, who)["rows"]}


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


# =========================================================================================================== what is still to fill
def test_what_is_open_is_said_by_document_and_by_who_must_answer_while_the_agent_fills_it(filling):
    h = filling
    tag, tone, detail = card(h)[OPEN]
    left = pf(h).still_to_fill(h, h.ref, required_only=True)                                        # what stops it from being sent on
    n = sum(len(f) for _, _, f in left)
    assert (tag, tone) == (f"{n} open", "attention") and n == 7
    assert detail == f"In {len(left)} documents, for Ethan Bouchard (4) and the SBIR analyst agent (3). 1 more field may stay empty."
    shown = documents(h)
    assert {r["cells"][0]["ref"] for r in listed(h, DOCUMENTS)["rows"]} == {r for r, _, _ in left}
    assert shown[named(h, "Cover sheet")] == ("2 open", "The SBIR analyst agent: Technical abstract; Ethan Bouchard: Principal investigator")
    assert shown[named(h, "Cost workbook")] == ("2 open", "The SBIR analyst agent: Rate, Start")
    assert shown[named(h, "Certifications")][1] == "Ethan Bouchard: Eligibility claim, Signer"


def test_once_the_agent_has_filled_what_it_can_the_rest_is_its_smes_and_nothing_else_is_listed(drafting):
    h = drafting
    assert card(h)[OPEN] == ("4 open", "attention", "In 3 documents, for Ethan Bouchard (4).")
    assert named(h, "Cost workbook") not in documents(h) and documents(h)[None] == (None, "1 document has nothing open and is not listed.")
    fill_by_hand(h, h.ref, PERSONS)
    assert OPEN not in card(h)
    assert documents(h) == {None: (None, "No document has anything open.")}
    put(h, "Cost workbook", workbook())                                                             # a field emptied now is the SME's: the agent is done with this submission
    assert card(h)[OPEN] == ("3 open", "attention", "In 1 document, for Ethan Bouchard (3).")


def test_only_an_agents_fields_open_asks_nothing_of_a_person_yet(filling):
    h = filling
    fill_by_hand(h, h.ref, PERSONS)
    assert card(h)[OPEN][:2] == ("3 open", "waiting")


def test_with_no_person_named_the_fields_wait_for_the_group(filling):
    h = filling
    patch(h, sme=None)
    assert "for anyone in SBIR SME (4) and the SBIR analyst agent (3)" in card(h)[OPEN][2]


def test_a_document_whose_file_cannot_be_read_is_never_said_to_be_filled(drafting):
    h = drafting
    fill_by_hand(h, h.ref, PERSONS)
    put(h, "Cover sheet", b"PK\x03\x04 not a Word document")
    assert card(h)[OPEN] == ("Not known", "attention", f"{named(h, 'Cover sheet')} could not be read.")
    assert documents(h)[named(h, "Cover sheet")][0] == "Could not be read"


def test_a_document_left_blank_on_purpose_is_not_open(drafting):
    h = drafting
    patch(h, h.docs["Certifications"], left_blank=True, blank_because="Not asked for in this phase.")
    assert next(m for m in h.pack.modules if m.id == "dms").module.lib.left_blank.is_blank(read(h, h.docs["Certifications"]))
    assert card(h)[OPEN] == ("2 open", "attention", "In 2 documents, for Ethan Bouchard (2).")
    assert named(h, "Certifications") not in documents(h)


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
    assert PRICE not in card(h)
    for place, why in (("Nowhere!$B$12", "names no cell of the workbook"), ("#REF!", "names no cell of the workbook"), ("Inputs!$B$12:$B$13", "names more than one cell")):
        put(h, "Cost workbook", workbook(names=(("total_price", place),)))
        assert card(h)[PRICE] == ("Not known", "attention", f"The cell total_price of {named(h, 'Cost workbook')} {why}."), place
    put(h, "Cost workbook", workbook(names=(("total_price", "'inputs'!B12:C12"), ("price_cap", "Inputs!$B$13")), merges=("B12:C12",)))
    assert card(h)[PRICE][0] == "98,000 of 150,000"                                                  # a merged cell is one cell


def test_two_workbooks_that_differ_are_said(drafting):
    h = drafting
    put(h, "Certifications", workbook(total='<c r="B12"><v>150000</v></c>'), "Second.xlsx")
    assert card(h)[PRICE][0] == "Two prices" and "98,000 in" in card(h)[PRICE][2] and "150,000 in" in card(h)[PRICE][2]


# ==================================================================================================================== the pages
def counts(h, monkeypatch, **pages):
    """The office editor counts each Word document as ``pages`` says (by its title)."""
    of = {h.db.get_file(read(h, h.docs[t.replace("_", " ")])["file"]["blob"])[0]: n for t, n in pages.items()}
    monkeypatch.setattr("nova.hooks.pages_of", lambda hub, data, name: of.get(data))


def test_the_pages_over_are_said_as_the_check_that_stops_it_counts_them(drafting, monkeypatch):
    h = drafting
    cover, budget = named(h, "Cover sheet"), named(h, "Budget note")
    patch(h, limits={"pages": {"Cover Sheet": 2, "Budget note": 5}})
    counts(h, monkeypatch, Cover_sheet=2, Budget_note=6)
    assert card(h)[PAGES] == ("1 document over", "attention", f"{budget}: 6 of 5.")
    assert documents(h)[budget][0] == "1 open; 6 pages, limit 5" and documents(h)[cover][0] == "1 open"
    monkeypatch.setattr(pf(h), "pdf_pages", lambda data, ext: 6)
    problems, _ = pf(h).limit_problems(h, read(h, h.ref), h.member("priya"))
    assert f"{budget} is 6 pages, 1 more than the 5 it may have" in problems                        # what stops it says the same
    patch(h, limits={"pages": {"Budget note": 6}})
    assert PAGES not in card(h)


# ================================================================================================== who sees what, and what never happens
@pytest.mark.usefixtures("at_a_page")
def test_a_reader_who_may_open_one_of_two_submissions_and_not_all_its_documents_is_told_of_nothing_else(drafting, monkeypatch):
    """Undo: a list that looked with the hub's own eyes would name the second submission, its documents or their figures, or count them."""
    h = drafting
    patch(h, limits={"pages": {"Certifications": 2, "Cost workbook": 3}})
    counts(h, monkeypatch, Certifications=9)
    got = h.records.create("SbirPackage", {**{k: v for k, v in read(h, h.ref).items() if k not in ("id", "meta", "resourceType")}, "title": "Zephyr second"})
    other = f"SbirPackage/{got['id']}"
    kept = {k: v for k, v in read(h, h.docs["Certifications"]).items() if k not in ("id", "meta", "resourceType")}
    h.records.create("Document", {**kept, "title": "Zephyr volume", "owned_by": {"reference": other}})
    for t, who in (("SbirPackage", "sbir-lead"), ("Document", "sbir-lead")):
        may_limit(h, t, who)
    h.set_limit(M(h, "priya"), other, SEE, people=["priya"], why="Not for everybody")
    assert card(h, "chloe")[OPEN][0] == "4 open" and card(h, "chloe")[PRICE][0] == "98,000 of 150,000"
    assert card(h, "chloe")[PAGES][2].startswith(f"{named(h, 'Certifications')}: 9 of 2.")
    assert h.key_of(other) in str(listed(h, FACTS, "priya", ""))
    for title in ("Certifications", "Cost workbook"):
        h.set_limit(M(h, "priya"), h.docs[title], SEE, people=["priya", "ethan"], why="Not for everybody")
    whole = f"{listed(h, FACTS, 'chloe', '')}{listed(h, DOCUMENTS, 'chloe', '')}{listed(h, FACTS, 'chloe')}{listed(h, DOCUMENTS, 'chloe')}"
    for words in ("Zephyr", h.key_of(other), "Certifications", "Cost workbook", h.key_of(h.docs["Certifications"]), "98,000", "more submission"):
        assert words not in whole, words
    assert card(h, "chloe") == {OPEN: ("2 open", "attention", "In 2 documents, for Ethan Bouchard (2).")}
    assert len(documents(h, "chloe")) == 2                                                           # nor how many have nothing open
    assert card(h, "ethan")[OPEN][0] == "4 open"                                                     # whoever may open them sees them


def test_a_document_is_read_as_its_reader_is_shown_it(drafting, monkeypatch):
    """Undo: a list that read the file as it is kept, not as its reader is shown the record, would not differ for the two."""
    h = drafting
    real, at = h.face_of, h.docs["Certifications"].split("/")[1]
    monkeypatch.setattr(h, "face_of", lambda member, rec: {k: v for k, v in real(member, rec).items() if k != "file"} if member["id"] == "chloe" and rec["id"] == at else real(member, rec))
    assert documents(h, "ethan")[named(h, "Certifications")][0] == "2 open"
    assert documents(h, "chloe")[named(h, "Certifications")][0] == "Could not be read"


def test_the_view_lists_every_submission_under_way_the_nearest_closing_date_first(drafting):
    h = drafting
    keys = [h.key_of(h.ref)]
    for n, close in enumerate(("2027-01-10", "2027-03-01"), 2):
        rec = h.records.create("SbirPackage", {**{k: v for k, v in read(h, h.ref).items() if k not in ("id", "meta", "resourceType")}, "close_date": close, "title": f"DEMO-C01-0{n} Another"})
        put_in = f"SbirPackage/{rec['id']}"
        keys.append(h.key_of(put_in))
    got = listed(h, FACTS, "ethan", "")
    assert [r["cells"][0]["text"].split(" ", 1)[0] for r in got["rows"]] == [keys[0]] * 2   # the ones with no document have nothing to say
    got = listed(h, DOCUMENTS, "ethan", "")["rows"]
    assert got and all(r["cells"][0] for r in got)


def test_a_document_controller_who_is_nothing_else_opens_the_view(drafting, web):  # noqa: F811
    h = drafting
    h._create_member(h.member("priya"), {"id": "dana", "kind": "person", "name": "Dana Roy", "roles": ["document-controller"]})
    status, html = call(web, "GET", f"/views/{VIEW}", token(h, "dana"))
    assert status == 200 and "Submissions under way" in html
    assert not h.search_records(h.member("dana"), "SbirPackage")   # this firm's submissions are not theirs to read:
    assert not listed(h, FACTS, "dana", "")["rows"] and not listed(h, DOCUMENTS, "dana", "")["rows"]   # so they are told of none
    assert h.key_of(h.ref) not in html


def test_the_record_page_links_the_view_and_the_old_address_leads_to_it(drafting, web):  # noqa: F811
    h = drafting
    status, html = call(web, "GET", f"/records/{h.ref}", token(h, "ethan"))
    assert status == 200 and "<h2>Ready in time?</h2>" in html
    status, rows_ = call(web, "GET", f"/listed/screen/sbir-package-beside/sbir.still-open?of={h.ref}&part=all", token(h, "ethan"))
    assert status == 200 and "4 open" in rows_ and "98,000 of 150,000" in rows_ and f'href="/views/{VIEW}"' in rows_
    status, html = call(web, "GET", f"/views/{VIEW}", token(h, "ethan"))
    assert status == 200 and "Submissions under way" in html
    for address in ("/pages/sbir/still-open", "/pages/sbir/still-open?of=SBIR-999"):
        with pytest.raises(urllib.error.HTTPError) as moved:
            urllib.request.build_opener(Stay).open(urllib.request.Request(web + address, headers={"Authorization": f"Bearer {token(h, 'ethan')}"}))
        assert (moved.value.code, moved.value.headers["Location"]) == (303, f"/views/{VIEW}")
    assert f'href="/views/{VIEW}"' in call(web, "GET", "/views/sbir-submissions", token(h, "ethan"))[1]


def test_a_submission_the_agency_has_or_that_was_withdrawn_shows_no_card(drafting):
    h = drafting
    fill_by_hand(h, h.ref, PERSONS)
    release(h, approve(h, to_review(h, h.ref)))
    assert card(h)
    submitted(h, h.ref)
    assert card(h) is None and not listed(h, DOCUMENTS)["rows"] and not listed(h, FACTS, "ethan", "")["rows"]
