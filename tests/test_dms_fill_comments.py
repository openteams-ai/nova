"""Comments a fill leaves in a file (dms 74, core 1.80): new comments at a Word file's fields and notes on a workbook's cells,
by a member, written by Nova into the closed file (``modules/dms/lib/filecomments.py``, ``package_fields.fill_document`` with ``notes``).
Also that writing a field keeps the comments at it, and that the fill-in form says how long a field's words are against its
limit. The files are built here from nothing, with invented words; one test asks a real Collabora
(``NOVA_TEST_COLLABORA_URL``) and is skipped without one."""
import datetime
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from conftest import M
from dmslib import collabora as cool, filecomments, docfill
from dmstree import read
from nova import clock, filetext
from nova.integrations import convert
from test_dms_fields_from_file import brief, open_fill
from test_dms_required_fields import BID_DEFINITIONS, XLSX_TYPE, dlib, dms, docs_of, file_of, form_of, made, sources  # noqa: F401 - dms is a fixture
from test_dms_templates import document_xml, docx, fake, para, sdt, sdt_block  # noqa: F401 - fake is a fixture
from test_dms_xlsx_fill import S1, S2, blank, book, part, s
from test_office_comments import FIXTURES

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
WHO = "Analyst agent"
WHEN = "2026-01-02T03:04:05"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEADER = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr xmlns:w="http://schemas.openxmlformats.org/'
          'wordprocessingml/2006/main">{}</w:hdr>')


def with_header(*body: str, header: str) -> bytes:
    """A Word file with a header, the fields of which are read as the body's are."""
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            f'relationships"><Relationship Id="rId7" Type="{R}/header" Target="header1.xml"/></Relationships>')
    return docx(*body, extra={"word/header1.xml": HEADER.format(header), "word/_rels/document.xml.rels": rels})


def cover() -> bytes:
    """A field in a sentence, one alone in its paragraph, a rich-text field on a line of its own, and one in the header."""
    return with_header(para("Client: ", sdt(1, "client", "Client"), " of the bid"), para(sdt(2, "theme", "Theme")),
                       sdt_block(3, "approach", "Approach"), para("The end."),
                       header=para("Ref: ", sdt(4, "reference", "Reference")))


def parts_parse(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert len(zf.namelist()) == len(set(zf.namelist()))
        for name in zf.namelist():
            if name.endswith((".xml", ".rels", ".vml")):
                ET.fromstring(zf.read(name))


def comments(data: bytes, ext: str = "docx") -> list[dict]:
    return filecomments.comments_in(data, ext)


def attach(h, ref_: str, data: bytes, name: str, ctype: str = DOCX_TYPE) -> None:
    sam = M(h, "sam")
    h.update_record(sam, ref_, {"file": h.add_file(sam, "Document", data, name, ctype)})


def cover_doc(h, data: bytes | None = None, definitions=None) -> str:
    """The package's cover letter holding ``data`` (:func:`cover`): its ref."""
    pkg = made(h, definitions=definitions)
    ref_ = docs_of(h, pkg)["Cover letter"][0]
    if data is not None or definitions is None:
        attach(h, ref_, data or cover(), "Cover.docx")
    return ref_


def filled(h, ref_: str, values=None, notes=None, mark=False, by: str = WHO):
    return dlib(h).package_fields.fill_document(h, M(h, "sam"), ref_, read(h, ref_), values or {}, mark=mark, by=by, notes=notes)


def version(h, ref_: str) -> int:
    return int(read(h, ref_)["meta"]["versionId"])


def history(h, ref_: str) -> str:
    return str(h.db.record_versions.find_one({"id": ref_.split("/", 1)[1]}, sort=[("version", -1)]))


# ------------------------------------------------------------------------------------------ a Word file
def test_a_note_is_a_comment_at_its_field_by_the_member_and_no_word_of_the_file_changes(dms):
    """A Word file with no comments part gets one (with its type and relationship): each note a comment by the member at its
    field (in a sentence, alone in its paragraph, on a line of its own), a note about two fields one comment that names the
    other, a note at a header's field or at no field of the file unplaced; the file's words are as they were and it is one
    new version. Undo: leave ``_declare`` out of ``_docx_add``, place a note anywhere but its own field, or leave the Also
    line out of ``_comment_text``, and this fails."""
    h = dms
    ref_ = cover_doc(h)
    before, v = file_of(h, ref_), version(h, ref_)
    assert "word/comments.xml" not in zipfile.ZipFile(io.BytesIO(before)).namelist()
    notes = [{"keys": ["client"], "text": "Which of the two <clients> & why?"},
             {"keys": ["nothing", "THEME", "client"], "text": "Say what the theme is.\nOne line."},
             {"keys": ["approach"], "text": "Who leads it?"},
             {"keys": ["reference"], "text": "A header takes no comment."},
             {"keys": ["nothing"], "text": "No such field."}]
    got = filled(h, ref_, notes=notes)
    assert got["noted"] == 3 and got["unplaced"] == [notes[3], notes[4]] and got["filled"] == got["marked"] == []
    after = file_of(h, ref_)
    parts_parse(after)
    mine = comments(after)
    assert [c["text"] for c in mine] == ["Which of the two <clients> & why?", "Say what the theme is.\nOne line.\nAlso: Client",
                                         "Who leads it?"]
    assert {c["author"] for c in mine} == {WHO} and all(c["date"].endswith("Z") and not c["resolved"] for c in mine)
    assert [c["passage"] for c in mine] == ["Click to enter", "Click to enter", "Describe it, one paragraph for each point"]
    assert filetext.document_words(after, "x.docx", "") == filetext.document_words(before, "x.docx", "")
    names = zipfile.ZipFile(io.BytesIO(after))
    assert 'PartName="/word/comments.xml"' in names.read("[Content_Types].xml").decode()
    rels = names.read("word/_rels/document.xml.rels").decode()
    assert 'Target="comments.xml"' in rels and 'Target="commentsExtended.xml"' in rels and 'Target="header1.xml"' in rels
    assert names.read("word/header1.xml") == zipfile.ZipFile(io.BytesIO(before)).read("word/header1.xml")
    assert version(h, ref_) == v + 1 and "Added 3 comments in the file." in history(h, ref_)


def test_a_file_that_has_comments_keeps_them_and_gets_the_new_one(dms):
    """A file Collabora wrote with threads of its own: the new comment is added beside them and none of theirs changes. Undo:
    write a new comments part over the old one in ``_docx_add``, or start the ids at 0, and this fails."""
    h = dms
    src = (FIXTURES / "code-threads.docx").read_bytes()
    xml = document_xml(src)
    field = f"<w:p><w:r><w:t>Client: </w:t></w:r>{sdt(1, 'client', 'Client')}</w:p>"
    cut = xml.rindex("<w:sectPr") if "<w:sectPr" in xml else xml.index("</w:body>")
    data = filecomments.rewrite(src, {"word/document.xml": (xml[:cut] + field + xml[cut:]).encode()})
    had = comments(data)
    ref_ = cover_doc(h, data)
    assert filled(h, ref_, notes=[{"keys": ["client"], "text": "And the client?"}])["noted"] == 1
    after = file_of(h, ref_)
    parts_parse(after)
    now = comments(after)
    assert [c["key"] for c in now][:-1] == [c["key"] for c in had] and now[-1]["text"] == "And the client?"
    assert [c["text"] for c in now][:-1] == [c["text"] for c in had] and now[-1]["parent"] == ""
    ids = re.findall(r'<w:comment w:id="(\d+)"', zipfile.ZipFile(io.BytesIO(after)).read("word/comments.xml").decode())
    assert len(ids) == len(set(ids)) == len(had) + 1


def test_a_reply_answers_a_comment_nova_made_and_the_two_are_one_thread():
    """A comment Nova makes can be answered as any can (it has its paragraph's id and its entry in commentsExtended):
    ``add_reply`` puts the answer under it and ``comments_in`` gives one thread of two. Undo: leave ``w14:paraId`` off the
    paragraphs, or the reference out of the document, and this fails."""
    data = docx(para("Client: ", sdt(1, "client", "Client")))
    lib = _lib()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        changed, ids = filecomments.docx_comments(zf, WHO, "AA", WHEN, ["Which client?"])
    xml = document_xml(data)
    changed["word/document.xml"] = lib.word_controls.add_comment(xml, lib.word_controls.scan(xml)[0], ids[0]).encode()
    noted = filecomments.rewrite(data, changed)
    [first] = comments(noted)
    answered, key = filecomments.add_reply(noted, "docx", first["key"], "Sam Tremblay", "ST", WHEN, "The depot's.")
    parts_parse(answered)
    rows = comments(answered)
    [thread] = filecomments.threads(rows)
    assert [c["text"] for c in thread["comments"]] == ["Which client?", "The depot's."]
    assert rows[1]["key"] == key and rows[1]["parent"] == first["key"]
    paras = re.findall(r'w15:paraId="(\w+)"(?: w15:paraIdParent="(\w+)")?',
                       zipfile.ZipFile(io.BytesIO(answered)).read("word/commentsExtended.xml").decode())
    assert len(paras) == 2 and paras[0][1] == "" and paras[1][1] == paras[0][0]


def test_comments_made_in_one_second_have_keys_of_their_own_and_a_reply_lands_under_its_own(dms, monkeypatch):
    """A comment's key is its author, its date to the second and its parent, so each one Nova makes gets a second of its own,
    past those the author already has in the file: several notes of one fill, and of a later fill in the same second, have
    distinct keys, which the fill answers as ``note_keys``; a reply to the second lands under it and no other. Undo: give
    every comment of ``docx_comments`` the ``date`` it was called with (or look only at the call's own comments for used
    seconds), and this fails."""
    h = dms
    monkeypatch.setattr(clock, "real", lambda: datetime.datetime(2026, 1, 2, 3, 4, 58, tzinfo=datetime.timezone.utc))
    ref_ = cover_doc(h)
    first = filled(h, ref_, notes=[{"keys": ["client"], "text": "About the client."},
                                   {"keys": ["no_such", "THEME", "client"], "text": "About the theme."}])
    second = filled(h, ref_, notes=[{"keys": ["approach"], "text": "About the approach."},
                                    {"keys": ["client"], "text": "About the client again."}])
    after = file_of(h, ref_)
    rows = comments(after)
    by_text = {c["text"].split("\n")[0]: c for c in rows}
    assert sorted(c["date"] for c in rows) == ["2026-01-02T03:04:58Z", "2026-01-02T03:04:59Z", "2026-01-02T03:05:00Z",
                                               "2026-01-02T03:05:01Z"]
    assert len({c["key"] for c in rows}) == 4
    assert first["note_keys"] == [{"key": by_text["About the client."]["key"], "keys": ["client"]},
                                  {"key": by_text["About the theme."]["key"], "keys": ["theme", "client"]}]
    assert [n["keys"] for n in second["note_keys"]] == [["approach"], ["client"]]
    assert [n["key"] for n in second["note_keys"]] == [by_text[t]["key"] for t in ("About the approach.", "About the client again.")]
    answered, _ = filecomments.add_reply(after, "docx", first["note_keys"][1]["key"], "Sam Tremblay", "ST", WHEN, "The depot's.")
    threads = [[c["text"].split("\n")[0] for c in t["comments"]] for t in filecomments.threads(comments(answered))]
    assert sorted(t for t in threads if len(t) > 1) == [["About the theme.", "The depot's."]] and len(threads) == 4


def _lib():
    from nova import pack as packmod
    return packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib


def test_where_a_comment_can_and_cannot_be_marked():
    """Around a field in a sentence; inside the first and last paragraph of one that holds paragraphs, after their
    properties; not in a text box, around table cells or in a field with no paragraph between paragraphs. Undo: put the
    marks of a block field outside its paragraphs, or drop the text box check in ``add_comment``, and this fails."""
    wc = _lib().word_controls
    two = ('<w:sdt><w:sdtPr><w:tag w:val="t"/></w:sdtPr><w:sdtContent><w:p><w:pPr><w:pStyle w:val="A"/></w:pPr><w:r>'
           '<w:t>one</w:t></w:r></w:p><w:p/></w:sdtContent></w:sdt>')
    got = wc.add_comment(two, wc.scan(two)[0], 3)
    assert '</w:pPr><w:commentRangeStart w:id="3"/><w:r>' in got
    assert got.endswith('<w:p><w:commentRangeEnd w:id="3"/><w:r><w:commentReference w:id="3"/></w:r></w:p></w:sdtContent></w:sdt>')
    ET.fromstring(got.replace("<w:sdt>", '<w:sdt xmlns:w="urn:w">', 1))
    boxed = f"<w:p><w:r><w:drawing><w:txbxContent>{para(sdt(1, 't', 'T'))}</w:txbxContent></w:drawing></w:r></w:p>"
    cells = '<w:tr><w:sdt><w:sdtPr><w:tag w:val="t"/></w:sdtPr><w:sdtContent><w:tc><w:p/></w:tc></w:sdtContent></w:sdt></w:tr>'
    bare = '<w:sdt><w:sdtPr><w:tag w:val="t"/></w:sdtPr><w:sdtContent/></w:sdt>'
    for xml in (boxed, cells, bare):
        assert wc.add_comment(xml, wc.scan(xml)[0], 1) is None, xml


def test_writing_a_field_keeps_the_comment_at_it(dms):
    """A field marked {REQUIRES INPUT} with a comment, then written: the comment is still there, attached to the new words,
    on a line of its own and in a sentence. Undo: leave ``_without_marks`` / ``_with_marks`` out of ``set_text`` and this
    fails (the block field's comment is gone)."""
    h = dms
    ref_ = cover_doc(h)
    keys = ["client", "theme", "approach"]
    assert filled(h, ref_, notes=[{"keys": [k], "text": f"About {k}."} for k in keys], mark=True)["noted"] == 3
    assert filled(h, ref_, {"client": "Acme (invented)", "theme": "Moving the depot", "approach": "First.\nThen."})["filled"]
    after = file_of(h, ref_)
    parts_parse(after)
    assert [(c["text"], c["passage"]) for c in comments(after)] == [
        ("About client.", "Acme (invented)"), ("About theme.", "Moving the depot"), ("About approach.", "First.\nThen.")]
    xml = document_xml(after)
    assert xml.count("<w:commentRangeStart") == xml.count("<w:commentRangeEnd") == xml.count("<w:commentReference") == 3


def test_every_other_writer_of_a_field_keeps_its_comment():
    """``fill_paragraphs``, ``fill_one``, ``put_block`` and ``choose`` put back the marks of what they replace. Undo: take
    ``_with_marks`` out of any of them and this fails."""
    wc = _lib().word_controls
    marks = ('<w:commentRangeStart w:id="0"/>',
             '<w:commentRangeEnd w:id="0"/><w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr><w:commentReference w:id="0"/></w:r>')

    def whole(xml: str) -> None:
        assert xml.count(marks[0]) == 1 and xml.count(marks[1]) == 1 and xml.index(marks[0]) < xml.index(marks[1]), xml

    block = (f'<w:sdt><w:sdtPr><w:tag w:val="t"/></w:sdtPr><w:sdtContent><w:p>{marks[0]}<w:r><w:t>old</w:t></w:r>{marks[1]}'
             '</w:p></w:sdtContent></w:sdt>')
    c = wc.scan(block)[0]
    for got in (wc.fill_paragraphs(block, {0: "new"}), wc.fill_one(block, c, "new"),
                wc.put_block(block, c, "<w:p><w:r><w:t>new</w:t></w:r></w:p>")):
        whole(got)
        assert "new" in got and "old" not in got
    alone = (f'<w:p><w:sdt><w:sdtPr><w:tag w:val="t"/><w:text/></w:sdtPr><w:sdtContent>{marks[0]}<w:r><w:t>old</w:t></w:r>'
             f'{marks[1]}</w:sdtContent></w:sdt></w:p>')
    around = (f'<w:p>{marks[0]}<w:sdt><w:sdtPr><w:tag w:val="t"/><w:text/></w:sdtPr><w:sdtContent><w:r><w:t>old</w:t></w:r>'
              f'</w:sdtContent></w:sdt>{marks[1]}</w:p>')
    for xml in (alone, around):
        for got in (wc.fill_one(xml, wc.scan(xml)[0], "new\nlines"),
                    wc.put_block(xml, wc.scan(xml)[0], "<w:p><w:r><w:t>new</w:t></w:r></w:p>")):
            assert got is not None and got.startswith("<w:sdt>")
            whole(got)
    chosen = ('<w:p><w:sdt><w:sdtPr><w:tag w:val="t"/><w:dropDownList><w:listItem w:displayText="Yes" w:value="y"/>'
              f'</w:dropDownList></w:sdtPr><w:sdtContent>{marks[0]}<w:r><w:t>Choose</w:t></w:r>{marks[1]}</w:sdtContent></w:sdt></w:p>')
    whole(wc.choose(chosen, wc.scan(chosen)[0], "y"))


def test_the_fill_in_form_writes_a_commented_field_itself_and_leaves_the_rest_to_collabora(monkeypatch):
    """Collabora's fill drops a comment marked inside a field it writes, so such a field is not given to it: Nova writes it,
    the comment kept. Undo: give every field to ``docfill.fill`` in ``_fill_controls`` and this fails."""
    lib = _lib()
    wc = lib.word_controls
    data = docx(sdt_block(1, "approach", "Approach"), para("Client: ", sdt(2, "client", "Client")))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        changed, ids = filecomments.docx_comments(zf, WHO, "AA", WHEN, ["Say how."])
    xml = document_xml(data)
    changed["word/document.xml"] = wc.add_comment(xml, wc.scan(xml)[0], ids[0]).encode()
    data = filecomments.rewrite(data, changed)
    asked = []

    def collabora_fill(doc, ext, todo):
        asked.append(dict(todo))
        return doc
    monkeypatch.setattr(lib.docfill, "fill", collabora_fill)
    controls = [{"index": 0, "tag": "approach", "type": "plain-text"}, {"index": 1, "tag": "client", "type": "plain-text"}]
    out = lib.templates._fill_controls(data, controls, {"approach": "First.\nThen.", "client": "Acme (invented)"})
    assert asked == [{1: "Acme (invented)"}]
    assert [(c["text"], c["passage"]) for c in comments(out)] == [("Say how.", "First.\nThen.")]
    assert [wc.held_text(document_xml(out), c) for c in wc.scan(document_xml(out))][0] == "First.\nThen."
    asked.clear()
    lib.templates._fill_controls(data, controls, {"approach": "Only this."})
    assert asked == []   # nothing is left for Collabora


def paragraphs_of(data: bytes) -> list[str]:
    """The words of each paragraph of the body that has any."""
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    got = ["".join(t.text or "" for t in p.iter(w + "t")) for p in ET.fromstring(document_xml(data)).iter(w + "p")]
    return [words for words in got if words]


def test_a_commented_field_of_several_paragraphs_keeps_them_and_its_comment_through_the_form(dms, fake):
    """The fill-in form saved with another field changed leaves a commented field's paragraphs and comment as they were; with
    the commented field's own words changed, Nova writes it, a paragraph for each line, the comment kept. Collabora is not
    asked to write such a document: it would leave only the first paragraph in the field. Undo: leave ``_with_marks`` out
    of ``fill_paragraphs``, or leave the other fields of such a document to Collabora, and this fails."""
    office = fake()
    h = dms
    block = ('<w:sdt><w:sdtPr><w:alias w:val="Client"/><w:tag w:val="client"/><w:id w:val="1"/></w:sdtPr><w:sdtContent>'
             + para("First part.") + para("Second part.") + para("Third part.") + "</w:sdtContent></w:sdt>")
    d = brief(h, block, para("Theme: ", sdt(2, "theme", "Theme")), para("Start: ", sdt(3, "start", "Start")))
    assert filled(h, d, notes=[{"keys": ["client"], "text": "Is this the client?"}])["noted"] == 1
    [mine] = comments(file_of(h, d))
    words = "First part.\nSecond part.\nThird part."

    def send(**values) -> None:   # as a browser sends a textarea back
        run, item = open_fill(h, d)
        form = {f["name"]: f.get("default") for f in h.engine.context(M(h, "sam"), item)["fields"]}
        sent = {"client": form["client"] or "", "theme": "", **values, "shown_file": form["shown_file"]}
        h.engine.complete(M(h, "sam"), item, {k: v.replace("\n", "\r\n") for k, v in sent.items()})
        assert h.engine.run(run["id"])["status"] == "completed"

    def held() -> str:
        return dlib(h).package_fields.held_words(file_of(h, d), "docx")["client"]
    send(theme="Depot")
    after = file_of(h, d)
    parts_parse(after)
    assert held() == words and paragraphs_of(after)[:3] == words.split("\n") and "Depot" in paragraphs_of(after)[3]
    assert [c["key"] for c in comments(after)] == [mine["key"]] and comments(after)[0]["passage"] == mine["passage"]
    send(client=words.replace("Second", "Middle"))
    after = file_of(h, d)
    parts_parse(after)
    assert paragraphs_of(after)[:3] == ["First part.", "Middle part.", "Third part."]
    assert [c["key"] for c in comments(after)] == [mine["key"]] and comments(after)[0]["passage"] == "First part.\nMiddle part.\nThird part."
    assert not [c for c in office.calls if c["path"].endswith("/transform-document-structure")]


def test_comments_leave_where_the_words_came_from_as_it_was(dms, fake):
    """The history keeps where Nova's words came from on the file that was kept, the one with the comments, so the field is
    still said to be Nova's, after a later version that only adds comments too (which says nothing of its own). Undo: give
    ``wrote`` the blob of the file before the notes, and this fails."""
    fake()
    h = dms
    ref_ = cover_doc(h)
    got = dlib(h).package_fields.fill_document(h, M(h, "sam"), ref_, read(h, ref_), {"client": "Acme (invented)"}, by=WHO,
                                               source={"client": ["DOC-12"]}, notes=[{"keys": ["client"], "text": "Check it."}])
    assert got["noted"] == 1

    def wrote() -> list:
        return [e["data"]["wrote"] for e in h.db.events.find({"subject": ref_, "action": "record.updated"}) if e["data"].get("wrote")]
    kept = read(h, ref_)["file"]["blob"]
    assert [w["blob"] for w in wrote()] == [kept] and len(comments(file_of(h, ref_))) == 1 and set(sources(h, ref_)) == {"client"}
    assert filled(h, ref_, notes=[{"keys": ["client"], "text": "And again."}])["noted"] == 1
    assert read(h, ref_)["file"]["blob"] != kept and len(wrote()) == 1 and set(sources(h, ref_)) == {"client"}
    assert f"Filled by {WHO} from DOC-12:" in form_of(h, ref_)["Client"]["help"]


# ------------------------------------------------------------------------------------------ a workbook
NAMES = [("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3"), ("fill_start", "Inputs!$B$4"), ("fill_hours", "Labor!$B$2")]


def costs() -> bytes:
    return book(NAMES, calc_chain=False)


def shape_ids(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return [i for n in zf.namelist() if n.endswith(".vml") for i in re.findall(r'<v:shape id="(\w+)"', zf.read(n).decode())]


def notes_of(data: bytes, part_name: str) -> list[tuple[str, str]]:
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    root = ET.fromstring(part(data, part_name))
    return [(c.get("ref"), "".join(t.text for t in c.iter(ns + "t"))) for c in root.iter(ns + "comment")]


def test_notes_are_put_on_cells_of_a_workbook_with_none_then_beside_the_notes_it_has():
    """A workbook with no notes gets the notes part, the drawing Excel shows them with, the sheet's relationships, its
    ``legacyDrawing`` in the schema's place and the types; a sheet with notes has more added and keeps its own; a second
    sheet gets its own parts; a cell that has a note gets no second. No ``@`` and no control character is written. Undo:
    write the notes part or the drawing anew over a sheet's own, or put ``legacyDrawing`` at the sheet's end, and this
    fails."""
    data = costs()
    one, skipped = filecomments.add_cell_notes(data, [(S1, "B2", "Ask @Sam <why> & when.\x01\nSecond line")], WHO)
    assert skipped == []
    parts_parse(one)
    [note] = comments(one, "xlsx")
    assert (note["author"], note["text"]) == (WHO, "Ask Sam <why> & when.\nSecond line")
    sheet = part(one, S1)
    assert sheet.index("<pageMargins") < sheet.index("<legacyDrawing r:id=") and sheet.endswith("</worksheet>")
    assert 'Extension="vml"' in part(one, "[Content_Types].xml") and 'PartName="/xl/comments1.xml"' in part(one, "[Content_Types].xml")
    assert "<x:Row>1</x:Row><x:Column>1</x:Column>" in part(one, "xl/drawings/vmlDrawing1.vml")
    two, skipped = filecomments.add_cell_notes(
        one, [(S1, "b2", "A second note."), (S1, "B3", "The rate?"), (S2, "B2", "The hours?"), (S2, "B2", "Again."),
              (S1, "B4", "@"), ("xl/worksheets/sheet9.xml", "A1", "No such sheet.")], "Sam Tremblay")
    assert sorted(skipped) == sorted([(S1, "B2"), (S2, "B2"), (S1, "B4"), ("xl/worksheets/sheet9.xml", "A1")])
    parts_parse(two)
    assert notes_of(two, "xl/comments1.xml") == [("B2", "Ask Sam <why> & when.\nSecond line"), ("B3", "The rate?")]
    assert notes_of(two, "xl/comments2.xml") == [("B2", "The hours?")]
    assert [(c["author"], c["text"].split("\n")[0]) for c in comments(two, "xlsx")] == [
        (WHO, "Ask Sam <why> & when."), ("Sam Tremblay", "The rate?"), ("Sam Tremblay", "The hours?")]
    assert part(two, S1).count("<legacyDrawing") == 1 and part(two, S2).count("<legacyDrawing") == 1
    ids = shape_ids(two)
    assert len(ids) == len(set(ids)) == 3
    assert filecomments.cell_notes(two, [S1, S2]) == {
        (S1, "B2"): "Ask Sam <why> & when.\nSecond line", (S1, "B3"): "The rate?", (S2, "B2"): "The hours?"}


def test_the_legacy_drawing_goes_before_what_the_schema_puts_after_it():
    """A sheet with a table part and an extension list has ``legacyDrawing`` before them, not before an ``extLst`` deeper in.
    Undo: add it before ``</worksheet>`` and this fails."""
    main = "xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\""
    xml = (f'<worksheet {main}><sheetData/><conditionalFormatting><extLst/></conditionalFormatting><drawing/>'
           '<tableParts count="0"/><extLst/></worksheet>')
    got = filecomments._with_legacy_drawing(xml, "rId4")
    assert '<drawing/><legacyDrawing r:id="rId4"/><tableParts' in got and "xmlns:r=" in got
    ET.fromstring(got)


def test_a_fill_notes_the_cell_of_a_note_s_first_field_that_is_free(dms):
    """A note goes on the first of its fields whose cell has no note yet, two notes of one fill on one cell are one note, and a
    note whose every cell is noted is unplaced. Undo: write on the first field's cell whatever it holds, or drop the second
    note of a cell, and this fails."""
    h = dms
    ref_ = cover_doc(h)
    attach(h, ref_, costs(), "Costs.xlsx", XLSX_TYPE)
    first = [{"keys": ["client"], "text": "Which client?"}, {"keys": ["fill_Client"], "text": "And spell it out."}]
    assert filled(h, ref_, notes=first)["noted"] == 1
    later = [{"keys": ["client", "rate"], "text": "What rate?"}, {"keys": ["client"], "text": "No room."}]
    got = filled(h, ref_, notes=later)
    assert got["noted"] == 1 and got["unplaced"] == [later[1]]
    after = file_of(h, ref_)
    parts_parse(after)
    assert notes_of(after, "xl/comments1.xml") == [("B2", "Which client?\n\nAnd spell it out."), ("B3", "What rate?\nAlso: Client")]
    assert {c["author"] for c in comments(after, "xlsx")} == {WHO}
    # a value written later leaves the notes as they are
    assert filled(h, ref_, {"rate": 12})["filled"] == ["Rate"]
    assert notes_of(file_of(h, ref_), "xl/comments1.xml") == notes_of(after, "xl/comments1.xml")


# ------------------------------------------------------------------------------------------ what a fill does with notes
def test_with_no_notes_a_fill_is_as_it_was_and_with_an_empty_list_the_person_s_fields_are_said(dms):
    """``notes=None`` writes no comment and answers as before; ``[]`` gives the fields the template says a person answers one
    comment naming them; a call that changes nothing writes nothing. Undo: write the person's comment whenever a field is
    marked (or never), and this fails."""
    h = dms
    ref_ = cover_doc(h, definitions=BID_DEFINITIONS)
    got = filled(h, ref_, {"client": "Acme (invented)"}, mark=True)
    assert set(got) == {"reference", "filled", "marked", "left", "person"} and comments(file_of(h, ref_)) == []
    assert "in the file." not in history(h, ref_)
    v = version(h, ref_)
    assert filled(h, ref_, notes=[]) is None and version(h, ref_) == v


def test_the_fields_a_person_answers_get_one_comment_when_a_fill_given_notes_marks_them(dms):
    """One new version holds the values, the marks and the comments, and its history says how many. Undo: leave the person's
    note out of ``fill_document`` and this fails."""
    h = dms
    ref_ = cover_doc(h, definitions=BID_DEFINITIONS)
    v = version(h, ref_)
    got = filled(h, ref_, {"client": "Acme (invented)", "lead": "A guess"}, mark=True, notes=[])
    assert got["noted"] == 1 and got["unplaced"] == [] and got["person"] == ["Lead"] and version(h, ref_) == v + 1
    [c] = comments(file_of(h, ref_))
    assert (c["author"], c["text"], c["passage"]) == (WHO, "The template says a person answers this field.", "{REQUIRES INPUT}")
    assert "Added 1 comment in the file." in history(h, ref_)
    assert filled(h, ref_, notes=[], mark=True) is None   # marked already: not said twice


def test_two_person_fields_are_one_comment_that_names_the_other(dms):
    """Undo: give each person field a comment of its own, or leave the other's title out, and this fails."""
    h = dms
    rows = [r if r[0] != "client" else [*r[:8], "person", r[9]] for r in BID_DEFINITIONS]
    ref_ = cover_doc(h, definitions=rows)
    assert filled(h, ref_, notes=[], mark=True)["noted"] == 1
    [c] = comments(file_of(h, ref_))
    assert c["text"] == "The template says a person answers these fields.\nAlso: Lead"


def test_the_also_line_names_twelve_fields_and_counts_the_rest_and_is_never_cut():
    """Undo: list every field, or cut the whole comment at its cap, and this fails."""
    pf = _lib().package_fields
    titles = [f"Field {i}" for i in range(15)]
    got = pf._comment_text("x" * 6000, titles)
    words, also = got.split("\n")
    assert also == "Also: " + ", ".join(titles[:12]) + " and 3 more" and len(got) == filecomments.MAX_WORDS
    assert pf._comment_text("Why?", []) == "Why?"


def test_a_presentation_takes_no_comment_and_says_so(dms):
    """Every note is unplaced for a presentation, and with nothing else to change no version is written. Undo: answer None
    (the notes are lost without a word) and this fails."""
    from dmslib import pptx_blank
    h = dms
    ref_ = cover_doc(h)
    attach(h, ref_, pptx_blank.blank(), "Deck.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation")
    v = version(h, ref_)
    notes = [{"keys": ["title"], "text": "A title?"}]
    got = filled(h, ref_, notes=notes)
    assert got["unplaced"] == notes and got["noted"] == 0 and got["note_keys"] == got["filled"] == [] and version(h, ref_) == v


def test_a_package_s_notes_go_to_the_document_that_has_the_field(dms):
    """``fill_package`` passes its notes to each document; unplaced are the ones no document took. Undo: add up each
    document's unplaced and this fails."""
    h = dms
    pkg = made(h)
    notes = [{"keys": ["theme"], "text": "Which theme?"}, {"keys": ["start"], "text": "When?"}, {"keys": ["no_such"], "text": "?"}]
    run = {"id": "run-fill", "workflow_id": "an-edge", "record": pkg, "started_by": "sam"}
    got = dlib(h).package_fields.fill_package(h, M(h, "sam"), pkg, {}, run_id=run["id"], notes=notes)
    assert got["noted"] == 2 and got["unplaced"] == [notes[2]] and sorted(d["title"] for d in got["documents"]) == ["Costs", "Cover letter"]
    keys = {d["title"]: d["note_keys"] for d in got["documents"]}
    assert keys["Costs"] == [] and [n["keys"] for n in keys["Cover letter"]] == [["theme"]]
    docs = docs_of(h, pkg)
    assert [c["text"] for c in comments(file_of(h, docs["Cover letter"][0]))] == ["Which theme?"]
    assert [c["text"] for c in comments(file_of(h, docs["Costs"][0]), "xlsx")] == ["When?"]
    assert "noted" not in dlib(h).package_fields.fill_package(h, M(h, "sam"), pkg, {}, run_id=run["id"])


# ------------------------------------------------------------------------------------------ the count on the form
def test_the_form_says_how_long_a_field_s_words_are_against_its_limit(dms, fake):
    """A field with a limit in characters or words that holds words says its count, a paragraph break counted as
    ``value_problems`` counts it; an empty or marked one says none. Undo: leave the words out of ``definition_help`` in
    ``_form`` or ``read_slide_fields``, or count the words joined on one line, and this fails."""
    h = dms
    rows = [r if r[0] != "theme" else [*r[:5], "3000 characters", *r[6:]] for r in BID_DEFINITIONS]
    pkg = made(h, definitions=rows)
    fake()
    docs = docs_of(h, pkg)
    cover_ref, costs_ref = docs["Cover letter"][0], docs["Costs"][0]
    templates = dlib(h).templates

    def helps(ref_: str) -> str:
        run = {"id": "run-form", "workflow_id": "an-edge", "record": ref_, "started_by": "sam"}
        form = templates.act_document_fields(h.engine, run, None, {"document": ref_}, M(h, "sam"))["form"]
        return " | ".join(f["help"] for f in form if not f.get("hidden"))
    assert "Now " not in helps(cover_ref) + helps(costs_ref)
    filled(h, cover_ref, {"client": "Acme (invented)"})
    filled(h, costs_ref, {"client": "Acme (invented)"})
    assert "Limit: 20 characters. Now 15 of 20 characters." in helps(cover_ref)
    assert "Limit: 20 characters. Now 15 of 20 characters." in helps(costs_ref)
    from test_dms_pptx_fill import deck, para as slide_para, shape   # a presentation's form says it as well
    client = {"client": {"tag": "client", "kind": "text", "limit": {"characters": 20}}}
    slides = lambda said: templates.read_slide_fields(deck([shape("fill_client", slide_para(said))]), True, None, client)["form"][0]["help"]   # noqa: E731
    assert "Limit: 20 characters. Now 15 of 20 characters." in slides("Acme (invented)") and "Now " not in slides("{REQUIRES INPUT}")
    d = {"limit": {"characters": 3000}}
    assert templates.definition_help(d, "x" * 1680) == "Limit: 3000 characters. Now 1,680 of 3,000 characters."
    assert templates.definition_help({"limit": {"words": 8}}, "one two\nthree") == "Limit: 8 words. Now 3 of 8 words."
    assert templates.definition_help(d, "  ") == "Limit: 3000 characters."
    long = docx(sdt_block(1, "theme", "Theme"))
    wc = dlib(h).word_controls
    xml = wc.fill_paragraphs(document_xml(long), {0: "First part.\nSecond."})
    assert templates._held_words(filecomments.rewrite(long, {"word/document.xml": xml.encode()})) == {"theme": "First part.\nSecond."}
    # a browser sends a line end as two characters: the check counts it as one, as the form's count does
    check, sent = dlib(h).field_definitions.value_problems, "First part.\r\nSecond."
    limit = {"tag": "theme", "kind": "narrative", "limit": {"characters": 19}}
    assert templates.definition_help(limit, sent.replace("\r", "")).endswith("Now 19 of 19 characters.") and check(limit, sent) == []
    assert check({**limit, "limit": {"characters": 18}}, sent) == ["theme takes at most 18 characters, and this is 19."]


# ------------------------------------------------------------------------------------------ a real Collabora
REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_keeps_the_comments_through_a_load_and_save_and_through_the_form(monkeypatch):
    """Collabora opens a noted Word file and workbook and writes them again with the comments and their authors; and the
    fill-in's Word path (its fill, then Nova's own write of a commented field) keeps every comment. Undo: write a part
    Collabora cannot read, or give every field to its fill, and this fails."""
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    convert.reset_conversion()
    cool.reset_conversion()
    lib = _lib()
    wc = lib.word_controls
    data = docx(para("Client: ", sdt(1, "client", "Client"), " of the bid"), para(sdt(2, "theme", "Theme")),
                sdt_block(3, "approach", "Approach"), para("The end."))
    words = ["In a sentence.", "Alone.", "On its own lines."]
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        changed, ids = filecomments.docx_comments(zf, WHO, "AA", WHEN, words)
    xml = document_xml(data)
    for i, cid in enumerate(ids):
        xml = wc.add_comment(xml, wc.scan(xml)[i], cid)
    changed["word/document.xml"] = xml.encode()
    noted = filecomments.rewrite(data, changed)
    saved = convert.convert(noted, "docx", "docx", url=REAL, timeout=120)
    assert saved and [(c["author"], c["text"]) for c in comments(saved)] == [(WHO, w) for w in words]
    keys = [c["key"] for c in comments(noted)]
    assert len(set(keys)) == 3 and [c["key"] for c in comments(saved)] == keys
    for start in (noted, saved):
        out = lib.templates._fill_controls(start, docfill.structure(start, "docx"),
                                           {"client": "Acme (invented)", "theme": "Depots", "approach": "First.\nThen."})
        assert [(c["author"], c["text"]) for c in comments(out)] == [(WHO, w) for w in words]
        assert [c["passage"] for c in comments(out)][:2] == ["Acme (invented)", "Depots"]
    # a commented field of several paragraphs, through a fill of another field and then of its own
    lines = lib.templates._fill_controls(noted, docfill.structure(noted, "docx"), {"approach": "First.\nThen."})
    other = lib.templates._fill_controls(lines, docfill.structure(lines, "docx"), {"client": "Acme (invented)"})
    own = lib.templates._fill_controls(other, docfill.structure(other, "docx"), {"approach": "One.\nTwo.\nThree."})
    for out, held in ((other, ["First.", "Then."]), (own, ["One.", "Two.", "Three."])):
        assert lib.templates._held_words(out)["approach"] == "\n".join(held)
        assert [(c["author"], c["text"]) for c in comments(out)] == [(WHO, w) for w in words]
        assert paragraphs_of(out)[2:] == [*held, "The end."]   # none is left behind after the field
    sheets, skipped = filecomments.add_cell_notes(costs(), [(S1, "B2", "Which client?"), (S2, "B2", "How many?")], WHO)
    assert skipped == []
    again = convert.convert(sheets, "xlsx", "xlsx", url=REAL, timeout=120)
    assert again and sorted((c["author"], c["text"]) for c in comments(again, "xlsx")) == [(WHO, "How many?"), (WHO, "Which client?")]
    # notes added to the notes and drawings Collabora itself wrote (its shapes are named otherwise and it says no id blocks)
    more, skipped = filecomments.add_cell_notes(again, [(S1, "B3", "What rate?"), (S1, "B2", "No room.")], "Sam Tremblay")
    assert skipped == [(S1, "B2")]
    parts_parse(more)
    last = convert.convert(more, "xlsx", "xlsx", url=REAL, timeout=120)
    assert sorted((c["author"], c["text"]) for c in comments(last, "xlsx")) == [
        (WHO, "How many?"), (WHO, "Which client?"), ("Sam Tremblay", "What rate?")]
    cool.reset_conversion()
    convert.reset_conversion()
