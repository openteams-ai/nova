"""Files in document control (UI plan phase 8, U3): a file field takes only the kinds of file it lists; a document is not sent
for review without its file; a document exports as its own file; a new document and an export are Word and Excel unless the
organization chose OpenDocument; a printed controlled record says it is an uncontrolled copy. Everything is invented and
built in code (tests/dmstree.py)."""
import io
import json
import re
import zipfile

import pytest

from conftest import M, snapshot_onto
from dmstree import build_dms, doc, office, read, ref, space
from nova import export, schema
from nova.hub import Invalid
from nova.web.server import App

BODY = json.dumps({"id": "Thing", "scheme": "x", "field": [
    {"name": "scan", "type": "attachment", "accept": ["pdf", ".PNG", "pdf"]}, {"name": "note"}]})


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def _page(app, path, who="rana", method="GET", body=b""):
    return app.handle(method, path, {"cookie": f"nova_as={who}", "host": "127.0.0.1:8204", "origin": "http://127.0.0.1:8204",
                                     "content-type": "application/x-www-form-urlencoded"}, body)


# ------------------------------------------------------------------------------------------------ the kinds of file
def test_a_file_field_names_the_kinds_of_file_it_takes_by_their_extensions():
    f = schema.parse(BODY).field("scan")
    assert f["accept"] == ["pdf", "png"]
    assert schema.parse(BODY).field("note")["accept"] == []
    for bad, why in [({"name": "a", "accept": ["pdf"]}, "accept is for an attachment field"),
                     ({"name": "a", "type": "attachment", "accept": "pdf"}, "accept is a list of file extensions"),
                     ({"name": "a", "type": "attachment", "accept": []}, "accept is a list of file extensions"),
                     ({"name": "a", "type": "attachment", "accept": ["p df"]}, "accept is a list of file extensions")]:
        with pytest.raises(Exception) as exc:
            schema.parse(json.dumps({"id": "Thing", "scheme": "x", "field": [bad]}))
        assert why in " ".join(getattr(exc.value, "problems", [])) or why in str(exc.value), bad


def _said(exc) -> str:
    """What a refusal says: its words and each problem it lists."""
    return " ".join([str(exc), *getattr(exc, "problems", [])])


def test_a_document_refuses_a_new_file_of_a_kind_its_field_does_not_take_and_keeps_one_it_already_has(dms):
    h = dms
    sam = M(h, "sam")
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), ("Wash.docx", office("docx", "wash")), keeper="sam"))
    prog = h.add_file(sam, "Document", b"MZ\x90\x00", "setup.exe", "application/octet-stream")
    with pytest.raises(Invalid) as exc:
        h.update_record(sam, d, {"file": prog})
    assert "setup.exe is not a kind of file it takes" in _said(exc.value)
    assert read(h, d)["file"]["name"] == "Wash.docx"
    pic = h.add_file(sam, "Document", b"\x89PNG\r\n\x1a\n", "plan.PNG", "image/png")
    h.update_record(sam, d, {"file": pic})   # a picture is a kind it takes, whatever the case of its extension
    assert read(h, d)["file"]["name"] == "plan.PNG"


def test_a_file_kept_from_before_a_field_took_fewer_kinds_still_saves(dms, monkeypatch):
    h = dms
    sam = M(h, "sam")
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), ("Wash.docx", office("docx", "wash")), keeper="sam"))
    monkeypatch.setitem(h.record_type("Document").field("file"), "accept", ["pdf"])   # the field now takes PDFs only
    h.update_record(sam, d, {"title": "Hand washing"})   # the Word file is kept, not named as a new one
    assert read(h, d)["file"]["name"] == "Wash.docx" and read(h, d)["title"] == "Hand washing"
    other = h.add_file(sam, "Document", office("docx", "other"), "Other.docx", "application/octet-stream")
    with pytest.raises(Invalid) as exc:
        h.update_record(sam, d, {"file": other})
    assert "not a kind of file it takes" in _said(exc.value)


# ------------------------------------------------------------------------------------------------ review needs the file
def test_a_document_cannot_be_sent_for_review_without_its_file(dms):
    h = dms
    sam = M(h, "sam")
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), keeper="sam"))
    with pytest.raises(Invalid, match="it has no file yet. Write or attach the document's file"):
        h.update_record(sam, d, {"status": "review"})
    assert read(h, d)["status"] == "draft"
    why = [o["why"] for o in h.move_options(sam, h.record_type("Document"), d, read(h, d)) if o["t"]["to"] == "review"]
    assert why and "no file yet" in why[0]   # the page lists the move with the reason, instead of offering it
    h.update_record(sam, d, {"file": h.add_file(sam, "Document", office("docx", "wash"), "Wash.docx",
                                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    h.update_record(sam, d, {"status": "review"})
    assert read(h, d)["status"] == "review"


# ------------------------------------------------------------------------------------------------ export
def test_a_document_exports_as_its_own_file_as_it_is_kept(dms):
    h = dms
    raw = office("docx", "the policy")
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), ("Hand wash.docx", raw), keeper="sam"))
    bare = ref(doc(h, "sam", "Notes", space(h, "Policies"), keeper="sam"))
    sam = M(h, "sam")
    assert export.offered(h, "Document", "record", read(h, d))[0] == "file"
    assert "file" not in export.offered(h, "Document", "record", read(h, bare)) \
        and "file" not in export.offered(h, "Document", "record")
    x = export.record(h, sam, d, "file")
    assert x.body == raw and x.filename == "Hand wash.docx" and x.content_type.endswith("wordprocessingml.document")
    assert 'filename="Hand wash.docx"' in x.headers()["Content-Disposition"]
    with pytest.raises(Invalid, match="holds no file to export"):
        export.record(h, sam, bare, "file")
    assert h.db.events.find_one({"action": "record.viewed", "subject": d, "data.how": "export"})   # a read on the track
    page = _page(App(h, dev=True), f"/records/{d}/export", "sam")[2].decode()
    assert "The document&#x27;s own file" in page or "The document's own file" in page


def test_a_document_exports_as_word_and_a_list_as_excel_unless_the_organization_chose_opendocument(dms):
    h = dms
    sam, rana = M(h, "sam"), M(h, "rana")
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), ("Wash.docx", office("docx", "wash")), keeper="sam"))
    assert h.office_format() == "word"
    assert export.offered(h, "Document", "record")[-2:] == ["docx", "print"]
    assert export.offered(h, "Document", "list") == ["csv", "xlsx", "print"]
    one = export.record(h, sam, d, "docx")
    assert one.filename.endswith(".docx") and one.content_type.endswith("wordprocessingml.document")
    z = zipfile.ZipFile(io.BytesIO(one.body))
    assert "Hand wash" in z.read("word/document.xml").decode() and "SOP" not in ""
    many = export.records_list(h, sam, "Document", "xlsx")
    sheet = zipfile.ZipFile(io.BytesIO(many.body)).read("xl/worksheets/sheet1.xml").decode()
    assert many.filename.endswith(".xlsx") and "Hand wash" in sheet and "<f>" not in sheet   # text cells, never formulas
    h.set_organization(rana, {"office_format": "opendocument"})
    assert export.offered(h, "Document", "record")[-2:] == ["odt", "print"]
    assert export.offered(h, "Document", "list") == ["csv", "ods", "print"]
    assert export.record(h, sam, d, "odt").filename.endswith(".odt")
    assert export.records_list(h, sam, "Document", "ods").filename.endswith(".ods")
    assert export.record(h, sam, d, "docx").filename.endswith(".docx")   # the other kind still works by name
    assert export.records_list(h, sam, "Document", "xlsx").filename.endswith(".xlsx")
    with pytest.raises(Invalid, match="exports to"):
        export.record(h, sam, d, "pdf")


def test_the_office_format_is_a_setting_under_settings_for_a_policy_owner(dms):
    h = dms
    app = App(h, dev=True)
    page = _page(app, "/settings/organization", "rana")[2].decode()
    assert "Office files" in page and re.search(r'<option value="word" selected>', page)
    assert 'value="opendocument">OpenDocument' in page
    code, _, body = _page(app, "/settings/organization", "rana", "POST",
                          b"name=Test&escalation_role=document-controller&timezone=America%2FHalifax&office_format=opendocument")
    assert code == 200, body.decode()[:300]
    assert h.office_format() == "opendocument"
    assert re.search(r'<option value="opendocument" selected>', _page(app, "/settings/organization", "rana")[2].decode())
    with pytest.raises(Invalid, match="office_format"):
        h.set_organization(M(h, "rana"), {"office_format": "pages"})
    ev = h.db.events.find_one({"action": "organization.changed", "data.changed.office_format": {"$exists": True}})
    assert ev["data"]["changed"]["office_format"]["to"] == "opendocument"


# ------------------------------------------------------------------------------------------------ print
def test_a_printed_controlled_document_says_it_is_an_uncontrolled_copy_and_a_plain_record_does_not(dms):
    h = dms
    d = ref(doc(h, "sam", "Hand wash", space(h, "Policies"), ("Wash.docx", office("docx", "wash")), keeper="sam"))
    printed = export.record(h, M(h, "sam"), d, "print").body.decode()
    assert 'class="uncontrolled"' in printed and "Uncontrolled copy" in printed and "revision in force" in printed
    assert 'class="uncontrolled-foot"' in printed   # repeated at the foot of every printed page
    sp = ref(space(h, "Forms"))
    assert 'class="uncontrolled' not in export.record(h, M(h, "sam"), sp, "print").body.decode()
    listed = export.records_list(h, M(h, "sam"), "Document", "print").body.decode()
    assert "Uncontrolled copy" in listed


def test_a_blank_word_document_and_a_blank_workbook_are_valid_packages():
    from nova import filetext, office_write
    for kind, part in (("docx", "word/document.xml"), ("xlsx", "xl/worksheets/sheet1.xml")):
        z = zipfile.ZipFile(io.BytesIO(office_write.blank(kind)))
        assert "[Content_Types].xml" in z.namelist() and part in z.namelist()
    words = filetext.text_of(office_write.docx("Plan", [("h1", "Plan"), ("kv", [("Owner", "Priya")])]), "plan.docx")
    assert "Plan" in words and "Priya" in words


def test_a_pdf_s_pages_are_counted_and_a_file_that_is_no_pdf_has_no_count():
    """The page count a package's page limits are checked against: a PDF's pages, None for a file that is not one."""
    from pypdf import PdfWriter
    from nova import filetext
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(100, 100)
    out = io.BytesIO()
    w.write(out)
    assert filetext.pdf_page_count(out.getvalue()) == 3
    assert filetext.pdf_page_count(b"not a pdf") is None
