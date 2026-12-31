"""A document in review is opened with editing by whoever its approval was given to, so that they can comment in the Word
file (this Collabora has no comment-only mode): ``comment_by`` on a lifecycle (core 1.43), used by dms Document. A save is
kept only when the document's words are as they were, it makes its saver no author of the revision (they still approve it),
and one that changes the words is refused in words. Everything is invented and built in code."""
import io
import zipfile

import pytest

from conftest import M
from dmslib import COMMENTS_ONLY, SCRIPT, opened
from dmstree import decide, doc, read, ref, space, status
from nova import filetext, schema
from nova.hub import Denied
from nova.web.server import App
from nova.workflows import DefinitionError

from test_dms_control import approval, dms  # noqa: F401 - the document control tree and the approval of a document
from test_office import _page, mock_cool  # noqa: F401 - a stand-in Collabora's discovery, and a request to the page

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BODY = ["Visitors sign in at the desk.", "Badges are returned on leaving."]


def docx(paras=BODY, *, comments=(), header="", footnote="", table=()) -> bytes:
    """A Word file: its paragraphs, a table's cells, a header, a footnote; each comment ``(words)`` anchored on the first
    paragraph and written in ``word/comments.xml``, where Collabora puts it."""
    def para(text, around=""):
        return f"<w:p>{around}<w:r><w:t>{text}</w:t></w:r></w:p>"
    anchor = "".join(f'<w:commentRangeStart w:id="{n}"/>' for n, _ in enumerate(comments))
    ends = "".join(f'<w:commentRangeEnd w:id="{n}"/><w:r><w:commentReference w:id="{n}"/></w:r>'
                   for n, _ in enumerate(comments))
    body = "".join(para(t, anchor) if i == 0 else para(t) for i, t in enumerate(paras))
    if comments:
        body = body.replace("</w:p>", ends + "</w:p>", 1)
    cells = "".join(f"<w:tr>{''.join(f'<w:tc>{para(c)}</w:tc>' for c in row)}</w:tr>" for row in table)
    parts = {
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                               'wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                       'officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{body}'
                             f'{f"<w:tbl>{cells}</w:tbl>" if cells else ""}</w:body></w:document>',
    }
    if comments:
        parts["word/comments.xml"] = (f'<?xml version="1.0"?><w:comments xmlns:w="{W}">' + "".join(
            f'<w:comment w:id="{n}" w:author="Reviewer"><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:comment>'
            for n, c in enumerate(comments)) + "</w:comments>")
    if header:
        parts["word/header1.xml"] = f'<?xml version="1.0"?><w:hdr xmlns:w="{W}">{para(header)}</w:hdr>'
    if footnote:
        parts["word/footnotes.xml"] = f'<?xml version="1.0"?><w:footnotes xmlns:w="{W}"><w:footnote>{para(footnote)}</w:footnote></w:footnotes>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def xlsx(*cells: str) -> bytes:
    """A workbook of one sheet: each cell text in its own row of column A (inline strings)."""
    S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rows = "".join(f'<row r="{n}"><c r="A{n}" t="inlineStr"><is><t>{t}</t></is></c></row>' for n, t in enumerate(cells, 1))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.'
                   'sheet.main+xml"/></Types>')
        z.writestr("xl/workbook.xml", f'<?xml version="1.0"?><workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
                   f'<sheet name="Log" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                   '2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><worksheet xmlns="{S}"><sheetData>{rows}</sheetData></worksheet>')
    return buf.getvalue()


class Review:
    """A Word document sam wrote, in review, its approval claimed by liam (a controller who wrote none of it)."""

    def __init__(self, h, name="Sign-in.docx", raw=None, who="liam"):
        self.h = h
        self.w = opened(h, None)
        self.d = ref(doc(h, "sam", "Sign-in", space(h, "Policies"), (name, raw if raw is not None else docx()), keeper="sam"))
        h.update_record(M(h, "sam"), self.d, {"status": "review"})
        h.engine.claim(M(h, who), approval(h, self.d)["id"])
        self.blob = read(h, self.d)["file"]["blob"]

    def session(self, who: str, write: bool = True):
        m = M(self.h, who)
        sess = self.w.open(m, self.d, "file", read(self.h, self.d)["file"]["blob"])
        token, _ = self.w.issue(m, sess["_id"], write=write, origin="")
        return m, self.w.verify(token, sess["_id"]), self.w.db.get(sess["_id"])

    def info(self, who: str) -> dict:
        m, claims, sess = self.session(who)
        return self.w.check_file_info(m, claims, sess)

    def save(self, who: str, raw: bytes, **headers):
        """An explicit save by ``who`` of ``raw`` (what Collabora sends when the person saves)."""
        m, claims, sess = self.session(who)
        return self.w.put_file(m, claims, sess, {"x-cool-wopi-timestamp": sess["modified"], **headers}, raw)

    def file(self) -> dict:
        return read(self.h, self.d)["file"]


@pytest.fixture
def review(dms):  # noqa: F811
    return Review(dms)


def test_the_reviewer_gets_write_in_review_and_the_page_says_they_comment(review):
    assert review.info("liam")["UserCanWrite"] is True and review.info("liam")["ReadOnly"] is False


def test_a_reader_without_the_review_task_stays_read_only(review):
    """Rana is a controller too, but the approval is liam's (claimed): hers to take, not hers now. Noor reads, holds nothing."""
    h = review.h
    assert review.info("rana")["UserCanWrite"] is False and review.info("noor")["UserCanWrite"] is False
    h.engine.release(M(h, "liam"), approval(h, review.d)["id"])   # given up: nobody holds it, so nobody comments
    assert review.info("liam")["UserCanWrite"] is False


def test_the_author_cannot_edit_in_review_and_a_save_of_theirs_is_refused(review):
    h = review.h
    assert review.info("sam")["UserCanWrite"] is False   # the keeper, who wrote it
    with pytest.raises(Denied, match="you may read this document but not change it"):
        review.save("sam", docx(["Sam's new words."]))
    assert review.file()["blob"] == review.blob and status(h, review.d) == "review"


def test_a_comments_only_save_is_kept_its_saver_is_no_author_and_may_still_approve(review):
    h = review.h
    assert h.revision_authors(review.d) == {"sam"}
    code, _, _ = review.save("liam", docx(comments=["Say who may sign people in."]))
    assert code == 200
    kept = review.file()
    assert kept["blob"] != review.blob   # the record's file is the new one: the comment stays
    with zipfile.ZipFile(io.BytesIO(h.db.get_file(kept["blob"])[0])) as z:
        assert b"Say who may sign people in." in z.read("word/comments.xml")
    assert status(h, review.d) == "review"
    last = h.db.record_versions.find_one({"type": "Document", "id": review.d.split("/")[1]}, sort=[("version", -1)])
    assert last["actor"] == "liam" and last.get("commented") is True and not last.get("authors")
    assert h.revision_authors(review.d) == {"sam"}   # liam wrote no part of it
    assert "liam" not in (review.w.db.find_one({"ref": review.d}).get("joined") or [])
    ev = h.db.events.find_one({"action": "file.commented", "subject": review.d})
    assert ev["data"] == {"field": "file", "blob": kept["blob"], "was": review.blob} and ev["actor"] == "liam"
    assert h.engine.eligibility(M(h, "liam"), approval(h, review.d))[0]   # the approve move itself, whole:
    decide(h, review.d, "approve", "liam", workflow="dms-document")
    assert status(h, review.d) == "released" and read(h, review.d)["file"]["blob"] == kept["blob"]
    signed = next(s for s in h._signatures_of(review.d, read(h, review.d)) if s["meaning"].lower().startswith("i approve"))
    assert signed["valid"] and signed["current"]   # the signature covers the file with the comment in it


def test_a_reviewer_who_holds_the_approval_but_has_no_write_grant_still_comments(review, monkeypatch):
    """Commenting is not writing the record: the approval's holder need not be a writer of its type."""
    h = review.h
    real = h.require_writer

    def no_writes(member, rt, what, **kw):
        if member["id"] == "liam":
            raise Denied(f"{member['name']} may not {what}")
        return real(member, rt, what, **kw)
    monkeypatch.setattr(h, "require_writer", no_writes)
    code, _, _ = review.save("liam", docx(comments=["A note from a reader with no write grant"]))
    assert code == 200 and review.file()["blob"] != review.blob and h.revision_authors(review.d) == {"sam"}


def test_comments_an_autosave_holds_become_a_version_before_the_move_that_follows(review):
    h = review.h
    m, claims, sess = review.session("liam")
    code, _, _ = review.w.put_file(m, claims, sess, {"x-cool-wopi-isautosave": "true", "x-cool-wopi-timestamp": sess["modified"]},
                                   docx(comments=["Autosaved note"]))
    assert code == 200 and review.file()["blob"] == review.blob   # a working copy, no version yet
    review.w.commit_pending(M(h, "rana"), review.d)               # what a move asks first (the viewer's ``commit``), made a version as liam
    assert review.file()["blob"] != review.blob and h.revision_authors(review.d) == {"sam"}
    last = h.db.record_versions.find_one({"type": "Document", "id": review.d.split("/")[1]}, sort=[("version", -1)])
    assert last["actor"] == "liam" and last["commented"] is True
    decide(h, review.d, "approve", "liam", workflow="dms-document")
    assert status(h, review.d) == "released"


def test_a_save_that_changes_the_words_is_refused_in_words_and_the_file_is_unchanged(review):
    for changed in (docx(["Visitors sign in at the front desk.", BODY[1]]),   # a word in the body
                    docx(header="A new header"),                                  # a header
                    docx(footnote="A new footnote"),                              # a footnote
                    docx(table=[["a", "b"]])):                                    # a table
        with pytest.raises(Denied) as why:
            review.save("liam", changed)
        assert str(why.value) == COMMENTS_ONLY == (
            "In review, only comments are kept. Undo the change to the text, or return the document to its author to change it.")
        assert review.file()["blob"] == review.blob
    # the page asks how the last save went: said in words, then clear once a save is kept
    saves = review.w.saves(review.d, "file", review.blob)
    assert saves["ok"] is False and saves["why"] == COMMENTS_ONLY
    review.save("liam", docx(comments=["Fine now"]))
    assert review.w.saves(review.d, "file", review.blob)["ok"] is True


def test_a_refusal_is_not_said_again_when_the_document_is_opened_afresh(review, mock_cool, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    with pytest.raises(Denied):
        review.save("liam", docx(["Other words."]))
    assert review.w.saves(review.d, "file", review.blob)["ok"] is False
    _page(App(review.h, dev=True), f"/records/{review.d}/office/file/{review.blob}", "liam")   # opened again, no lock held
    assert review.w.saves(review.d, "file", review.blob) == {"saves": 1, "ok": True, "why": ""}


def test_an_autosave_that_changes_the_words_is_refused_and_said_too(review):
    m, claims, sess = review.session("liam")
    with pytest.raises(Denied):
        review.w.put_file(m, claims, sess, {"x-cool-wopi-isautosave": "true", "x-cool-wopi-timestamp": sess["modified"]},
                          docx(["Other words."]))
    assert review.w.saves(review.d, "file", review.blob)["why"] == COMMENTS_ONLY
    assert review.w.db.get(sess["_id"]).get("working") is None and review.file()["blob"] == review.blob
    code, _, _ = review.w.put_file(m, claims, review.w.db.get(sess["_id"]),   # a kept autosave: the words said are gone
                                   {"x-cool-wopi-isautosave": "true", "x-cool-wopi-timestamp": sess["modified"]}, docx(comments=["ok"]))
    assert code == 200 and review.w.saves(review.d, "file", review.blob) == {"saves": 0, "ok": True, "why": ""}


def test_a_reviewer_who_gave_the_task_up_and_a_controller_who_never_held_it_cannot_save(review):
    """The token was issued while the task was liam's; it is checked on every call, as the hub's own checks are."""
    h = review.h
    m, claims, sess = review.session("liam")
    with pytest.raises(Denied):
        review.save("rana", docx(["Rana rewrote it."]))   # a controller who does not hold the approval
    h.engine.release(m, approval(h, review.d)["id"])
    with pytest.raises(Denied, match="you may read this document but not change it"):
        review.w.put_file(m, claims, sess, {"x-cool-wopi-timestamp": sess["modified"]}, docx(comments=["Too late"]))
    assert review.file()["blob"] == review.blob


def test_the_words_a_save_is_compared_by_leave_out_comments_and_whitespace_but_not_headers_or_notes():
    words = lambda raw: filetext.document_words(raw, "a.docx", DOCX)   # noqa: E731
    plain = words(docx())
    assert words(docx(comments=["one", "two"])) == plain   # a comment and its anchors are not the words
    assert words(docx(["Visitors  sign in at the desk.", " Badges are returned on leaving. ", ""])) == plain   # spacing, an empty paragraph
    assert words(docx(header="Head")) != plain and words(docx(footnote="Note")) != plain and words(docx(table=[["x"]])) != plain
    assert words(docx(header="Head")) == words(docx(header="Head", comments=["c"]))
    assert words(b"not a zip") is None and filetext.document_words(b"x", "a.pdf", "application/pdf") is None


def test_a_workbook_follows_the_same_rule_and_a_file_of_another_kind_stays_read_only(dms):
    h = dms
    assert filetext.words_comparable("a.xlsx") and filetext.words_comparable("a.pptx") and filetext.words_comparable("a.odt")
    assert not filetext.words_comparable("a.pdf") and not filetext.words_comparable("a.doc") and not filetext.words_comparable("a.txt")
    book = Review(h, "Log.xlsx", xlsx("Entry one", "Entry two"))
    assert book.info("liam")["UserCanWrite"] is True
    with pytest.raises(Denied, match="only comments are kept"):
        book.save("liam", xlsx("Entry one", "Entry changed"))
    assert book.file()["blob"] == book.blob
    code, _, _ = book.save("liam", xlsx("Entry one", "Entry two") + b"")   # the same words
    assert code == 200
    pdf = Review(h, "Form.pdf", b"%PDF-1.4\n1 0 obj<</Title(Form)>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")
    assert pdf.info("liam")["UserCanWrite"] is False   # no words to compare: read only in review


def test_a_returned_document_is_a_draft_again_edited_as_before_and_its_words_are_not_held(review):
    h = review.h
    review.save("liam", docx(comments=["Return this one"]))
    h.engine.decide(M(h, "liam"), approval(h, review.d)["id"], "return", "Please say who signs people in.",
                    assign={"dms-document/revise": "sam"})
    assert status(h, review.d) == "draft" and not review.w.comment_state(read(h, review.d))
    assert review.info("sam")["UserCanWrite"] is True
    code, _, _ = review.save("sam", docx(["Visitors sign in at the front desk.", BODY[1]], comments=["Return this one"]))
    assert code == 200 and h.revision_authors(review.d) == {"sam"}   # liam commented, sam wrote the words


# ------------------------------------------------------------------------------------------ the key
def test_the_comment_by_key_is_checked_like_edit_by():
    head = ('id = "Memo"\nscheme = "workshop-service"\n[[field]]\nname = "status"\ntype = "choice"\n'
            'choices = ["draft", "review", "done"]\n[lifecycle]\nterminal = ["done"]\nfield = "status"\ninitial = "draft"\nlocked = ["review"]\n'
            '[[lifecycle.transition]]\nfrom = ["draft"]\nto = "review"\n[[lifecycle.transition]]\nfrom = ["review"]\nto = "done"\n')

    def problems(extra: str) -> list[str]:
        with pytest.raises(DefinitionError) as e:
            schema.parse(head + extra)
        return e.value.problems
    ok = schema.parse(head + '[lifecycle.comment_by]\nstates = ["review"]\nwork = ["approve"]\n')
    assert ok.lifecycle["comment_by"] == {"review": [{"fields": [], "roles": [], "authors": False, "work": ["approve"]}]}
    assert schema.parse(head).lifecycle["comment_by"] is None
    for bad, want in (('states = ["shut"]\nwork = ["approve"]\n', "'shut' is not one of its states"),
                      ('states = ["review"]\nwork = [1]\n', "an object of who comments"),
                      ('states = ["review"]\n', "an object of who comments"),
                      ('states = "review"\nwork = ["approve"]\n', "an object of who comments"),
                      ('states = ["review"]\nwork = ["approve"]\nroles = ["x"]\n', "an object of who comments")):
        assert any(want in p for p in problems("[lifecycle.comment_by]\n" + bad)), (bad, problems("[lifecycle.comment_by]\n" + bad))
    both = '[lifecycle.edit_by]\nstates = ["review"]\nroles = ["editor"]\n[lifecycle.comment_by]\nstates = ["review"]\nwork = ["approve"]\n'
    assert any("is a state its edit_by names" in p for p in problems(both))


def test_document_in_dms_names_its_reviewer_and_the_contract_says_so(dms):
    from nova import contract
    assert dms.record_type("Document").lifecycle["comment_by"] == {"review": [{"fields": [], "roles": [], "authors": False, "work": ["approve"]}]}
    assert tuple(map(int, contract.CORE_CONTRACT.split("."))) >= (1, 43)


# ------------------------------------------------------------------------------------------ the page
def test_the_editor_page_says_the_reviewer_comments_and_a_reader_is_pointed_to_the_comments(review, mock_cool, monkeypatch):  # noqa: F811
    h = review.h
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(h, dev=True)
    path = f"/records/{review.d}/office/file/{review.blob}"
    hint = "In review: your comments are kept; changes to the text are not."
    reviewer = _page(app, path, "liam")[2].decode()
    assert hint in reviewer and 'data-comments="1"' in reviewer and "Commenting" in reviewer
    assert 'id="office-refused"' in reviewer and "To comment, use the comments on this record." not in reviewer
    embedded = _page(app, path + "?embed=1", "liam")[2].decode()
    assert hint in embedded and 'data-comments="1"' in embedded   # the frame on the record's page carries the line too
    for who in ("rana", "noor", "sam"):   # a reader with no review task: read only, with the existing hint
        page = _page(app, path, who)[2].decode()
        assert hint not in page and "data-comments" not in page and "To comment, use the comments on this record." in page
        assert hint not in _page(app, path + "?embed=1", who)[2].decode()
    js = _page(app, SCRIPT)[2].decode()
    assert "/saves" in js and "office-refused" in js and "s.why" in js   # the page asks how the last save went and says it
    record = _page(app, f"/records/{review.d}", "liam")[2].decode()
    assert "?embed=1" in record and "view=1&amp;embed=1" not in record   # the frame on the record's page is the editable one
