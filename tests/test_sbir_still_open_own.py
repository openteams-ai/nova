"""The card of what is still open in a submission as an organization's own action gives it (#770, modules/sbir/own/still-open.py): the same rows
as the module's card (``lib/screen.py``), for the invented submissions of the card's own tests."""
import pytest

from builders.sbir_own import own_action
from nova import list_actions
from test_dms_templates import docx, para, sdt
from test_own_actions import approved
from test_sbir import firm, web  # noqa: F401
from test_sbir_submission import fill_by_hand, pf
from test_sbir_submission_screen import (  # noqa: F401  (the fixtures)
    PERSONS, card, counts, drafting, filling, kept_from, named, page, patch, put, read, scored, workbook,
)


@pytest.fixture
def mine(monkeypatch):
    def install(h, monkeypatch=monkeypatch):
        approved(h, own_action("still-open"), author="ethan", approver="sophie")
        # the office editor's count, as the test stands in for it for the module's card
        monkeypatch.setattr("nova.hooks.pages_of", lambda hub, data, name: pf(hub).pdf_pages(data, "docx"))
        return h
    return install


def own(h, who="ethan"):
    """``{fact: (tag, tone, detail)}`` as the own action gives it to ``who``; None with no row, as there is no card."""
    got = list_actions.worked_out(h, h.member(who), "own.still-open", h.ref)
    return {r["cells"][0]: (r["cells"][1], r["tone"], r["cells"][2] or "") for r in got["rows"]} or None


def same(h, who="ethan"):
    want = card(h, who)
    assert own(h, who) == want
    return want


def test_it_gives_the_rows_of_the_card_as_the_fields_and_the_files_change(drafting, mine):
    h = mine(drafting)
    assert same(h)
    patch(h, every_field_required=False)
    same(h)
    patch(h, h.docs["Certifications"], left_blank=True, blank_because="Not asked for in this phase.")
    same(h)
    fill_by_hand(h, h.ref, PERSONS)
    same(h)
    put(h, "Cover sheet", b"PK\x03\x04 not a Word document")
    assert "could not be read" in same(h)["Fields still to fill"][2]
    put(h, "Cost workbook", h.db.get_file(read(h, h.docs["Budget note"])["file"]["blob"])[0], "Cost.docx")
    same(h)
    patch(h, submitted_on="2027-01-20")
    assert same(h) is None


@pytest.mark.parametrize("total, cap, names", [
    ('<c r="B12"><f>B3*2</f><v>150000.5</v></c>', '<c r="B13"><v>150000</v></c>', None),
    ('<c r="B12"><f>B3*2</f></c>', '<c r="B13"><v>150000</v></c>', None),
    ('<c r="B12" t="e"><f>B3*2</f><v>#VALUE!</v></c>', '<c r="B13"><v>150000</v></c>', None),
    ('<c r="B12" t="inlineStr"><is><t>{REQUIRES INPUT}</t></is></c>', '<c r="B13"><v>150000</v></c>', None),
    ('<c r="B12" t="inlineStr"><is><t>$ 98,000.50</t></is></c>', '<c r="B13"><v>1.5E5</v></c>', None),
    ('<c r="B12"><v>98000</v></c>', None, None),
    ('<c r="B12"><v>98000</v></c>', None, (("total_price", "Inputs!$B$12:$B$13"),)),
    ('<c r="B12"><v>98000</v></c>', None, (("total_price", "Nowhere!$B$12"),)),
])
def test_it_reads_the_price_and_the_cap_as_the_card_does(drafting, mine, total, cap, names):
    h = mine(drafting)
    put(h, "Cost workbook", workbook(total, cap, **({"names": names} if names else {})))
    assert "Price against the cap" in same(h)


def test_it_says_the_pages_over_as_the_card_does(drafting, mine, monkeypatch):
    h = mine(drafting)
    patch(h, limits={"pages": {"Cover Sheet": 2, "Budget note": 5}})
    counts(h, monkeypatch, Cover_sheet=2, Budget_note=6)
    page(h, of=h.key_of(h.ref))   # the module's card counts none itself: its page does
    assert same(h)["Pages against the limit"][0] == "1 document over"


def test_whoever_may_not_open_a_document_learns_neither_its_name_nor_its_figures(drafting, mine, monkeypatch):
    h = mine(drafting)
    patch(h, limits={"pages": {"Certifications": 2, "Cost workbook": 3}})
    counts(h, monkeypatch, Certifications=9)
    page(h, "chloe", of=h.key_of(h.ref))
    assert "98,000" in str(same(h, "chloe"))
    kept_from(monkeypatch, "chloe", h.docs["Certifications"], h.docs["Cost workbook"])
    got = same(h, "chloe")
    assert got == {"Fields still to fill": ("2 open", "attention", "In 2 documents, for Ethan Bouchard (2).")}
    assert "Certifications" not in str(got) and "98,000" not in str(got) and named(h, "Cost workbook") not in str(got)
    assert same(h, "ethan")["Fields still to fill"][0] == "4 open"
    kept_from(monkeypatch, "chloe", *h.docs.values())
    assert same(h, "chloe") is None


# ------------------------------------------------------------------------------------------------ the page's list of documents
def documents(h, who="ethan"):
    """The second list of the module's page, and the line said above it, each row as the own action would give it."""
    S = h.screen
    ref, rec = S._one(h, h.member(who), h.ref)
    got = S.look(h, h.member(who), ref, rec, [S.COUNTED])
    rows = [(r["ref"], r["text"], "; ".join(t["text"] for t in r["tags"]), "attention" if any(t.get("tone") == "attention" for t in r["tags"]) else "",
             "; ".join(r["lines"])) for r in S._document_rows(got)]
    said = next((s["lines"][0] for s in S._sections(h, h.member(who), ref, rec, [S.COUNTED]) if "lines" in s), "")
    return rows + ([(None, None, None, None, said)] if said else [])


def own_documents(h, who="ethan"):
    got = list_actions.worked_out(h, h.member(who), "own.open-documents", h.ref)
    return [(None, None, None, None, r["cells"][2]) if r["cells"][0] is None
            else (r["cells"][0]["ref"], r["cells"][0]["text"], r["cells"][1], r["tone"], r["cells"][2] or "") for r in got["rows"]]


def test_it_gives_the_pages_list_of_documents_row_by_row(drafting, mine, monkeypatch):
    h = mine(drafting)
    approved(h, own_action("open-documents"), author="ethan", approver="sophie")
    patch(h, limits={"pages": {"Certifications": 2, "Cost workbook": 3}})
    counts(h, monkeypatch, Certifications=9)
    scored(h, ("Certifications", True, "open"), ("Budget note", False, "open"))

    def same_documents(who="ethan"):
        want = documents(h, who)
        assert own_documents(h, who) == want
        return want

    assert len(same_documents()) > 2 and "9 pages, limit 2" in str(same_documents())
    patch(h, h.docs["Certifications"], left_blank=True, blank_because="Not asked for in this phase.")
    same_documents()
    kept_from(monkeypatch, "chloe", h.docs["Cover sheet"], h.docs["Cost workbook"])
    got = str(same_documents("chloe"))
    assert named(h, "Cover sheet") not in got and named(h, "Cost workbook") not in got
    fill_by_hand(h, h.ref, PERSONS)
    same_documents()
    put(h, "Cover sheet", b"PK\x03\x04 not a Word document")
    assert "Could not be read" in str(same_documents())
    patch(h, submitted_on="2027-01-20")
    assert own_documents(h) == []
