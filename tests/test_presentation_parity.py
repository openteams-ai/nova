"""A PowerPoint file is a document's file as a Word file is (issue #120, phase 4): it downloads as it was kept, is the
document's own file in the export menu, is named OBSOLETE when its document is out of use, has its slide and notes text found through
the sources index, and fills a text field of its record (``from_file``). The search box finds a record's own fields only,
for any kind of file: file text is not in it. Everything is invented and built in code."""
import pytest

from conftest import M, make_doc, tree_org
from dmstree import decide, doc, read, ref, space
from nova import export, filetext
from nova.web.server import App
from test_filetext_office import PPTX_TYPE, deck, slide
from test_hosted_files import step
from test_step_sources import desk  # noqa: F401 - the fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    h = hub
    h.set_roles(M(h, "rana"), "liam", [*M(h, "liam")["roles"], "document-author", "document-controller"])
    return h


NAME = "Quarterly review.pptx"


def _deck() -> bytes:
    return deck(["s1.xml", "s2.xml"],
                {"s1.xml": slide("Harbour dredging", ["Phase one starts in May"]),
                 "s2.xml": slide("Budget", ["Contingency is ten percent"])},
                notes={"s2.xml": "Mention the kelpie surcharge"})


DECK = _deck()   # built once: a zip carries its time, so two builds are not the same bytes


def small_deck() -> bytes:
    return DECK


def pptx_doc(h, title="Quarterly review"):
    return ref(doc(h, "sam", title, space(h, "Policies"), (NAME, small_deck()), keeper="sam"))


def test_a_presentation_downloads_as_it_was_kept_with_the_powerpoint_type(dms):
    h = dms
    raw = small_deck()
    d = pptx_doc(h)
    att = read(h, d)["file"]
    assert att["contentType"] == PPTX_TYPE
    headers, data = App(h, dev=False).get_file({"me": M(h, "sam")}, *d.split("/", 1), att["blob"])
    assert data == raw
    assert headers["Content-Type"] == PPTX_TYPE and NAME in headers["Content-Disposition"]


def test_the_export_menu_offers_a_presentation_as_the_documents_own_file(dms):
    h = dms
    raw = small_deck()
    d = pptx_doc(h)
    assert export.offered(h, "Document", "record", read(h, d))[0] == "file"
    x = export.record(h, M(h, "sam"), d, "file")
    assert x.body == raw and x.filename == NAME and x.content_type == PPTX_TYPE


def test_a_presentation_of_a_document_out_of_use_is_named_obsolete(dms):
    h = dms
    d = pptx_doc(h)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    app = App(h, dev=False)
    att = read(h, d)["file"]
    headers, _ = app.get_file({"me": M(h, "rana")}, *d.split("/", 1), att["blob"])
    assert "OBSOLETE" not in headers["Content-Disposition"]   # in use: as it was
    h.move_record(M(h, "amara"), d, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, d, "supersede", "rana", workflow="dms-document", step="retire")
    headers, data = app.get_file({"me": M(h, "rana")}, *d.split("/", 1), att["blob"])
    assert f"OBSOLETE - {NAME}" in headers["Content-Disposition"] and data == small_deck()
    data, meta = h.mark_obsolete(d, small_deck(), {"name": NAME, "contentType": PPTX_TYPE})
    assert meta["name"] == f"OBSOLETE - {NAME}" and data == small_deck()


def test_slide_text_and_notes_text_are_found_through_the_sources_index(desk):
    from station import release
    h = desk
    lena = h.member("lena")
    att = h.add_file(lena, "Document", small_deck(), NAME, PPTX_TYPE)
    rec = make_doc(h, lena, {"title": "Quarterly review", "file": att})
    d = f"Document/{rec['id']}"
    release(h, d, "lena", "omar")
    bot = h.member("bot")
    item = step(h, bot)
    for query, word in (("harbour dredging phase one", "Phase one starts in May"), ("kelpie surcharge", "kelpie surcharge")):
        got = h.engine.sources(bot, item, "sources_search", {"query": query})
        assert not got["error"] and word in got["body"] and h.key_of(d) in got["body"], query
    # the search box finds a record's own fields only, for any kind of file: not the words inside the file
    assert [r["id"] for r in h.search_records(lena, "Document", text="Quarterly")] == [rec["id"]]
    assert h.search_records(lena, "Document", text="kelpie") == []


def test_a_text_field_from_a_file_reads_a_presentation(hub):
    from test_rules import _filed_letters
    _filed_letters(hub)
    jo = M(hub, "jo")
    att = hub.add_file(jo, "Letter", small_deck(), NAME, PPTX_TYPE)
    r = hub.create_record(jo, "Letter", {"subject": "Deck", "file": att})
    words = hub.records.read("Letter", r["id"])["words"]
    assert words == filetext.text_of(small_deck(), NAME)[:40] and words.startswith("Slide 1: Harbour dredging")


def test_the_export_page_names_powerpoint_among_the_files_a_document_holds(dms):
    h = dms
    d = pptx_doc(h)
    code, _, page = App(h, dev=True).handle("GET", f"/records/{d}/export", {"cookie": "nova_as=sam", "host": "127.0.0.1:8204"}, b"")
    assert code == 200 and "Word, Excel, PowerPoint or a PDF" in page.decode()
