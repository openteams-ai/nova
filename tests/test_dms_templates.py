"""Document templates in document control (dms 12): a released Word document with fill-in fields (content controls) is
filled through Collabora and filed as a new draft document. A fake Collabora answers extract and transform on 127.0.0.1,
so the walk runs everywhere; one test asks a real Collabora (NOVA_TEST_COLLABORA_URL) and is skipped without one.
The Word files here are made in the tests, from nothing."""
from builders import dms as dms_data
import email.parser
import html
import http.server
import io
import json
import os
import re
import threading
import zipfile

from pathlib import Path

import pytest

from conftest import M, item_for, dms_org, tree_org, make_doc
from dmslib import collabora as cool, docfill
from nova import filetext
from nova import pack as packmod
from nova.hub import Denied, Invalid
from test_module_workflows import install, open_run, runs

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
     'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"')
PLACEHOLDER = '<w:rPr><w:rStyle w:val="ContentControlPlaceholder"/></w:rPr>'
STATS = ('<?xml version="1.0" encoding="UTF-8"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
         'extended-properties"><Pages>1</Pages><Words>3</Words><Characters>12</Characters><CharactersWithSpaces>15'
         '</CharactersWithSpaces><Paragraphs>1</Paragraphs></Properties>')


def sdt(i: int, tag: str, alias: str, kind: str = "text", shown: str = "Click to enter") -> str:
    """A content control in a Word file as Word writes an empty one: its placeholder text in the placeholder style and
    ``showingPlcHdr`` set."""
    inner = {"text": "<w:text/>", "rich": "", "picture": "<w:picture/>", "check": "<w14:checkbox/>",
             "date": '<w:date><w:dateFormat w:val="yyyy-MM-dd"/></w:date>'}[kind]
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{alias}"/><w:tag w:val="{tag}"/><w:id w:val="{i}"/><w:showingPlcHdr/>'
            f'{inner}</w:sdtPr><w:sdtContent><w:r>{PLACEHOLDER}<w:t>{shown}</w:t></w:r></w:sdtContent></w:sdt>')


def para(*parts: str) -> str:
    return "<w:p>" + "".join(p if p.startswith("<") else f"<w:r><w:t>{p}</w:t></w:r>" for p in parts) + "</w:p>"


WORD_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
WORD_TEMPLATE = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"


def docx(*paragraphs: str, stats: bool = True, main: str = WORD_DOC, extra: dict | None = None, root: str = W) -> bytes:
    """A Word file: the paragraphs are the body's XML. ``stats``: with the page and word counts in its properties, as Word
    writes them (Collabora fills no field of a file without them until it has converted it once)."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        types = ('<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                 'wordprocessingml.document.main+xml"/>').replace(WORD_DOC, main)
        rels = ('<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'officeDocument" Target="word/document.xml"/>')
        if stats:
            types += ('<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                      'extended-properties+xml"/>')
            rels += ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                     'extended-properties" Target="docProps/app.xml"/>')
            z.writestr("docProps/app.xml", STATS)
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   f'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{types}</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   f'package/2006/relationships">{rels}</Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {root}><w:body>'
                   + "".join(paragraphs) + "</w:body></w:document>")
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return b.getvalue()


def dotx(*paragraphs: str, **kw) -> bytes:
    """A Word template: a document whose main part has the template content type."""
    return docx(*paragraphs, main=WORD_TEMPLATE, **kw)


def sdt_block(i: int, tag: str, alias: str, shown: str = "Describe it, one paragraph for each point") -> str:
    """A rich-text field on a line of its own (block level): it holds a paragraph, in a style, as Word writes one empty."""
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{alias}"/><w:tag w:val="{tag}"/><w:id w:val="{i}"/><w:showingPlcHdr/></w:sdtPr>'
            f'<w:sdtContent><w:p><w:pPr><w:pStyle w:val="BodyText"/></w:pPr><w:r>{PLACEHOLDER}<w:t>{shown}</w:t></w:r></w:p>'
            '</w:sdtContent></w:sdt>')


def worksheet(**kw) -> bytes:
    """A template: a heading, a row of a table that says what a field is for, the same tag twice (a worksheet and a layout
    page repeat it), a picture field and a field of a kind that is not filled."""
    return docx(
        para("Project brief"),
        para("Theme: ", sdt(1, "theme", "Theme")),
        para("Owner: ", sdt(2, "owner", "Owner", shown="Name the owner")),
        para(sdt(3, "logo", "Logo", "picture")),
        para("Layout page, theme again: ", sdt(4, "theme", "Theme")),
        para("Reviewed: ", sdt(5, "reviewed", "Reviewed", "check", shown="x")),
        para("Due: ", sdt(6, "due", "Due", "date", shown="Pick a date")),
        **kw)


def text_of(data: bytes) -> str:
    return filetext.text_of(data, "x.docx") or ""


def document_xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


# ------------------------------------------------------------------------------------------------ a fake Collabora
SDT = re.compile(r"<w:sdt>.*?</w:sdt>", re.S)
KIND = {"<w:picture/>": "picture", "<w14:checkbox/>": "checkbox", "<w:date>": "date", "<w:text/>": "plain-text"}


def controls(xml: str) -> list[dict]:
    out = []
    for i, m in enumerate(SDT.findall(xml)):
        kind = next((v for k, v in KIND.items() if k in m), "rich-text")
        out.append({"id": i + 1, "tag": re.search(r'<w:tag w:val="([^"]*)"', m).group(1),
                    "alias": re.search(r'<w:alias w:val="([^"]*)"', m).group(1), "content": "", "type": kind})
    return out


class FakeCollabora:
    """Collabora's three calls the module makes, as the real one answers them (against collabora/code 26.04): extract
    lists the controls by index; transform writes a control's words and leaves its placeholder look as it was (that is
    Nova's to take off); convert-to hands back the file as Collabora writes it, with its page and word counts.
    ``needs_stats``: a file without them is read but nothing is written into it until it has been converted once.
    ``writes``: transform writes nothing at all. ``busy``: so many requests are refused first, before their file is read, as
    Collabora refuses one more conversion than it does at one time."""

    def __init__(self, needs_stats: bool = True, writes: bool = True, status: int = 200, busy: float = 0):
        self.needs_stats, self.writes, self.status, self.calls = needs_stats, writes, status, []
        self.busy, self.refused = busy, 0
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                if outer.refused < outer.busy:
                    outer.refused += 1
                    self.send_response(503)
                    self.send_header("Retry-After", "5")
                    self.end_headers()
                    return self.wfile.write(b"too many conversions are running")
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                msg = email.parser.BytesParser().parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode()
                                                            + b"\r\n\r\n" + raw)
                parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                         for p in msg.get_payload()}
                outer.calls.append({"path": self.path, "data": parts["data"],
                                    "fields": {k: v.decode() for k, v in parts.items() if k != "data"}})
                body, code = outer.answer(self.path, parts)
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path: str, parts: dict) -> tuple[bytes, int]:
        if self.status != 200:
            return b"no", self.status
        data = parts["data"]
        xml = document_xml(data)
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        if path.endswith("/extract-document-structure"):
            assert parts["filter"] == b"contentcontrol"
            have = {f"ContentControls.ByIndex.{i}": dict(c, content=self._content(m))
                    for i, (c, m) in enumerate(zip(controls(xml), SDT.findall(xml)))}
            return json.dumps({"DocStructure": have}).encode(), 200
        if path.endswith("/transform-document-structure"):
            assert parts["format"] == b"docx"
            if not self.writes or (self.needs_stats and "docProps/app.xml" not in names):
                return data, 200
            changes = json.loads(parts["transform"])["Transforms"]
            it = iter(range(10**6))

            def put(m):
                i = next(it)
                new = changes.get(f"ContentControls.ByIndex.{i}", {}).get("content")
                if new is None or "<w:picture/>" in m.group(0):
                    return m.group(0)
                words = "</w:t><w:br/><w:t>".join(html.escape(line) for line in new.split("\n"))  # a new line is a line break
                return re.sub(r"<w:t(?: [^>]*)?>.*?</w:t>", lambda _: f"<w:t>{words}</w:t>", m.group(0), count=1)
            return self._with(data, SDT.sub(put, xml)), 200
        if path.endswith("/convert-to/txt"):
            return ("﻿" + "\n".join(re.sub(r"<[^>]+>", "", p) for p in xml.split("</w:p>"))).encode(), 200
        if path.endswith("/convert-to/docx"):
            return self._with(data, xml, stats=True), 200
        return b"", 404

    def _content(self, sdt_xml: str) -> str:
        if "<w:showingPlcHdr/>" in sdt_xml and "ContentControlPlaceholder" in sdt_xml and "FILLED" not in sdt_xml:
            pass
        return "".join(re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", sdt_xml, re.S)) if self._filled(sdt_xml) else ""

    def _filled(self, sdt_xml: str) -> bool:  # the fake knows a control was written when its words are not the placeholder's
        return not re.search(r"<w:t>(Click to enter|Name the owner|Pick a date|x)</w:t>", sdt_xml)

    def _with(self, data: bytes, xml: str, stats: bool = False) -> bytes:
        out = io.BytesIO()
        src = zipfile.ZipFile(io.BytesIO(data))
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for n in src.namelist():
                z.writestr(n, xml if n == "word/document.xml" else src.read(n))
            if stats and "docProps/app.xml" not in src.namelist():
                z.writestr("docProps/app.xml", STATS)
        return out.getvalue()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake(monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    cool.reset_conversion()
    made = []

    def make(**kw):
        f = FakeCollabora(**kw)
        made.append(f)
        monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", f.url)
        return f

    yield make
    for f in made:
        f.close()
    cool.reset_conversion()


# ------------------------------------------------------------------------------------------- Collabora, in nova/integrations
def test_the_structure_lists_every_control_by_index_and_the_fill_writes_each_tags_words_every_time(fake):
    f = fake()
    got = docfill.structure(worksheet(), "docx")
    assert [(c["index"], c["tag"], c["type"]) for c in got] == [
        (0, "theme", "plain-text"), (1, "owner", "plain-text"), (2, "logo", "picture"), (3, "theme", "plain-text"),
        (4, "reviewed", "checkbox"), (5, "due", "date")]
    assert got[0]["alias"] == "Theme" and got[0]["content"] == ""
    filled = docfill.fill(worksheet(), "docx", {0: "Hand hygiene", 1: "Rana", 3: "Hand hygiene", 5: "2026-12-09"})
    xml = document_xml(filled)
    assert xml.count("Hand hygiene") == 2 and "Rana" in xml and "2026-12-09" in xml  # the repeated tag, both places
    assert "Click to enter" in xml  # the picture is not filled
    assert xml.count("ContentControlPlaceholder") == 2 and xml.count("showingPlcHdr") == 2  # the picture and the check box only
    (extract, transform) = [c for c in f.calls if "document-structure" in c["path"]][:2]
    assert json.loads(transform["fields"]["transform"]) == {"Transforms": {
        "ContentControls.ByIndex.0": {"content": "Hand hygiene"}, "ContentControls.ByIndex.1": {"content": "Rana"},
        "ContentControls.ByIndex.3": {"content": "Hand hygiene"}, "ContentControls.ByIndex.5": {"content": "2026-12-09"}}}


def test_a_filled_field_loses_its_placeholder_look_and_an_empty_one_keeps_it():
    empty = sdt(3, "c", "C", shown="").replace("<w:t></w:t>", "")  # a control with no words at all
    cleaned = docfill._clear_part("<w:p>" + sdt(1, "a", "A", shown="Real words") + empty + "</w:p>")
    filled, blank = cleaned.split("</w:sdt>")[0], cleaned.split("</w:sdt>")[1]
    assert "Real words" in filled and "showingPlcHdr" not in filled and "ContentControlPlaceholder" not in filled
    assert "<w:rPr></w:rPr>" not in filled  # no empty run properties left behind
    assert blank + "</w:sdt>" == empty  # untouched, byte for byte


def test_a_control_inside_a_control_is_judged_on_its_own():
    inner = sdt(2, "inner", "Inner", shown="").replace("<w:t></w:t>", "")
    outer = ('<w:sdt><w:sdtPr><w:tag w:val="outer"/><w:showingPlcHdr/></w:sdtPr><w:sdtContent><w:r>' + PLACEHOLDER
             + '<w:t>Outer words</w:t></w:r>' + inner + '</w:sdtContent></w:sdt>')
    cleaned = docfill._clear_part(outer)
    before, after = cleaned.split('<w:tag w:val="inner"/>')
    assert "showingPlcHdr" not in before and "ContentControlPlaceholder" not in before  # the outer one is filled
    assert "showingPlcHdr" in after  # the inner one has no words, and keeps its look


def test_only_the_controls_that_were_written_are_cleared_and_only_where_the_tag_is_the_one_expected():
    xml = "<w:p>" + sdt(1, "a", "A", shown="Words") + sdt(2, "logo", "Logo", "picture") + sdt(3, "b", "B", shown="More") + "</w:p>"
    cleaned = docfill._clear_part(xml, {0: "a", 2: "b"})
    assert cleaned.count("showingPlcHdr") == 1 and "<w:picture/>" in cleaned  # the picture keeps its look
    assert docfill._clear_part(xml, {0: "other"}) == xml  # a tag that is not the one at that place: left alone
    assert docfill._clear_part(xml, {7: "a"}) == xml


def test_a_part_that_declares_a_dtd_or_an_entity_is_left_as_it_is():
    evil = ('<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "b">]><w:document ' + W + '><w:body>'
            + sdt(1, "a", "A", shown="Words") + "</w:body></w:document>")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", evil)
    assert zipfile.ZipFile(io.BytesIO(docfill.clear_placeholders(b.getvalue()))).read("word/document.xml").decode() == evil
    assert docfill.clear_placeholders(b"not a zip") == b"not a zip"


def test_a_file_without_page_counts_is_converted_once_so_collabora_will_fill_it(fake):
    f = fake()
    bare = docx(para("Theme: ", sdt(1, "theme", "Theme")), stats=False)
    out = docfill.fill(bare, "docx", {0: "Written"})
    assert "Written" in text_of(out)
    paths = [c["path"].rsplit("/", 1)[-1] for c in f.calls]
    assert paths == ["transform-document-structure", "extract-document-structure", "docx",
                     "transform-document-structure", "extract-document-structure"]


def test_collabora_says_in_words_what_went_wrong(fake, monkeypatch):
    with pytest.raises(docfill.CollaboraError, match="not set up here"):  # nothing configured
        docfill.structure(worksheet(), "docx")
    f = fake(writes=False)
    with pytest.raises(docfill.CollaboraError, match="did not write the fields"):
        docfill.fill(worksheet(), "docx", {0: "x"})
    with pytest.raises(docfill.CollaboraError, match="nothing to put"):
        docfill.fill(worksheet(), "docx", {0: "  "})
    f.status = 500
    with pytest.raises(docfill.CollaboraError, match=r"refused the file \(HTTP 500\)"):
        docfill.structure(worksheet(), "docx")
    f.status = 404
    with pytest.raises(docfill.CollaboraError, match="does not read a template's fields"):
        docfill.structure(worksheet(), "docx")
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")
    with pytest.raises(docfill.CollaboraError, match="could not be reached"):
        docfill.structure(worksheet(), "docx")
    with pytest.raises(docfill.CollaboraError, match="a moment ago"):
        docfill.structure(worksheet(), "docx")


def test_the_fields_of_a_template_are_read_with_the_templates_own_words_by_each():
    got = filetext.docx_controls(docx(
        '<w:tbl><w:tr><w:tc>' + para("Theme") + '</w:tc><w:tc>' + para(sdt(1, "theme", "Theme")) + '</w:tc></w:tr></w:tbl>',
        para("Owner: ", sdt(2, "owner", "Owner", shown="Name the owner"))))
    assert [(c["tag"], c["alias"], c["placeholder"], c["around"]) for c in got] == [
        ("theme", "Theme", "Click to enter", "Theme | [theme]"), ("owner", "Owner", "Name the owner", "Owner: [owner]")]
    assert filetext.docx_controls(b"nope") == []


# ------------------------------------------------------------------------------------------ Word templates (.dotx)
@pytest.fixture(scope="module")
def lib():
    """The dms module's lib/ code, loaded as the hub loads it."""
    return packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib


def main_type(data: bytes) -> str:
    return re.search(r'PartName="/word/document.xml" ContentType="([^"]+)"',
                     zipfile.ZipFile(io.BytesIO(data)).read("[Content_Types].xml").decode()).group(1)


def brief(**kw) -> bytes:
    """A good Word template: a field of each kind that is filled, a block-level rich-text field, a picture and a check box."""
    return dotx(para("Project brief"), para("Theme: ", sdt(1, "theme", "Theme")),
                para("Owner: ", sdt(2, "owner", "Owner", shown="Name the owner")),
                sdt_block(3, "scope", "Scope"), para(sdt(4, "logo", "Logo", "picture")),
                para("Reviewed: ", sdt(5, "reviewed", "Reviewed", "check", shown="x")), **kw)


def test_a_template_becomes_the_document_it_makes_and_nothing_else_in_the_file_changes(lib):
    src = brief()
    out, ext = lib.office_flip.template_to_document(src, "dotx")
    assert ext == "docx" and main_type(src) == WORD_TEMPLATE and main_type(out) == WORD_DOC
    a, b = zipfile.ZipFile(io.BytesIO(src)), zipfile.ZipFile(io.BytesIO(out))
    assert a.namelist() == b.namelist()
    assert all(a.read(n) == b.read(n) for n in a.namelist() if n != "[Content_Types].xml")  # the other parts, byte for byte
    assert lib.office_flip.template_to_document(out, "dotx")[0] == out  # already a document: left as it is
    assert lib.office_flip.template_to_document(src, "docx") == (src, "docx")  # no flip for any other extension
    assert lib.office_flip.template_to_document(src, "pdf") == (src, "pdf")
    assert lib.office_flip.template_to_document(b"not a zip", "dotx") == (b"not a zip", "docx")
    assert lib.office_flip.is_template_type(src) and not lib.office_flip.is_template_type(out)


def test_a_dotx_is_read_and_filled_as_a_document_collabora_never_sees_the_template_type(lib, fake):
    f = fake()
    got = lib.templates.read_fields(brief(), "dotx")
    assert [(x["tag"], x["guidance"]) for x in got["fields"]] == [
        ("theme", "Click to enter"), ("owner", "Name the owner"), ("scope", "Describe it, one paragraph for each point")]
    kinds = {x["tag"]: x["kind"] for x in got["fields"]}
    assert kinds["scope"] == "text (a new line starts a new paragraph)" and kinds["theme"].endswith("a new line is a line break")
    assert any("Logo is a picture" in w for w in got["skipped"]) and any("Reviewed is a check box" in w for w in got["skipped"])
    filled = lib.templates.fill_template(brief(), "dotx", {"theme": "Moving the workshop", "owner": "Rana"})
    assert main_type(filled) == WORD_DOC and "Moving the workshop" in document_xml(filled) and "Rana" in document_xml(filled)
    assert f.calls and all(main_type(c["data"]) == WORD_DOC for c in f.calls)  # every call carried the document's type


def test_the_fill_form_says_a_marked_field_needs_input_and_not_that_the_template_shows_it(lib, fake):
    """A field a draft marked {REQUIRES INPUT} reads as needing the person's words; only a field still holding the template's own
    guidance is said to show the template's words (walk 4)."""
    fake()
    got = lib.templates.read_fields(dotx(para("Owner: ", sdt(1, "owner", "Owner", shown="Name the owner")),
                                         para("Agency: ", sdt(2, "agency", "Agency", shown="{REQUIRES INPUT}"))), "dotx")
    helps = {f["name"]: f["help"] for f in got["form"]}
    assert helps["owner"].startswith("The template shows: Name the owner.")
    assert helps["agency"].startswith("Marked {REQUIRES INPUT}: it needs your input.")
    assert "The template shows" not in helps["agency"]


def test_a_new_line_in_a_block_level_field_starts_a_paragraph_in_its_style_and_collabora_writes_the_rest(lib, fake):
    f = fake()
    values = {"theme": "Moving", "scope": "First point.\nSecond & <third>.\n\n\tFourth point."}
    out = lib.templates.fill_template(brief(), "dotx", values)
    xml = document_xml(out)
    field = re.search(r'<w:sdt><w:sdtPr><w:alias w:val="Scope"/>.*?</w:sdt>', xml, re.S).group(0)
    assert field.count("<w:p>") == 3 and field.count("<w:pStyle w:val=\"BodyText\"/>") == 3  # one paragraph for each line, in the style it had
    assert "Second &amp; &lt;third&gt;." in field and "<w:tab/>" in field and "<w:br/>" not in field
    assert "showingPlcHdr" not in field and "ContentControlPlaceholder" not in field and "Describe it" not in field
    assert "Moving" in xml and xml.count("showingPlcHdr") == 3  # the owner was given nothing, and the picture and the box are not filled: they keep their look
    assert any(c["path"].endswith("transform-document-structure") for c in f.calls)
    only = lib.templates.fill_template(brief(), "dotx", {"scope": "Just one.\nAnd two."})  # alone, a block-level field is paragraphs too
    assert "Just one." in document_xml(only) and document_xml(only).count("<w:pStyle w:val=\"BodyText\"/>") == 2
    plain = lib.templates.fill_template(worksheet(), "docx", {"owner": "Rana"})  # a .docx is filled the same way
    assert "Rana" in document_xml(plain) and main_type(plain) == WORD_DOC


def test_filling_refuses_a_tag_the_template_does_not_have_and_every_value_blank(lib, fake):
    fake()
    with pytest.raises(ValueError, match=r"not fields of the template: colour \(its fields are owner, scope, theme\)"):
        lib.templates.fill_template(brief(), "dotx", {"colour": "red"})
    with pytest.raises(lib.docfill.CollaboraError, match="nothing to put"):
        lib.templates.fill_template(brief(), "dotx", {"theme": " "})


def test_a_part_with_a_dtd_or_too_large_is_never_filled(lib, fake):
    fake()
    evil = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(brief())) as src, zipfile.ZipFile(evil, "w") as dst:
        for i in src.infolist():
            raw = src.read(i)
            if i.filename == "word/document.xml":
                raw = raw.replace(b"<w:document", b'<!DOCTYPE d [<!ENTITY e "f">]><w:document', 1)
            dst.writestr(i, raw)
    with pytest.raises(lib.office_flip.OfficeError, match="word/document.xml declares a DTD or an entity"):
        lib.templates.fill_template(evil.getvalue(), "dotx", {"scope": "x"})


# ------------------------------------------------------------------------------------------ the upload check, Word
def word_problems(lib, data: bytes, ext: str = "dotx") -> list[str]:
    return lib.template_check.file_problems(data, ext)


def test_a_good_dotx_has_no_problems_and_a_picture_and_a_check_box_are_notes_not_refusals(lib):
    assert word_problems(lib, brief()) == []
    assert lib.template_check.notes(brief(), "dotx") == [
        "Logo is a picture field: it is not filled, and stays as the template has it.",
        "Reviewed is a check box: it is not filled, and stays as the template has it."]
    assert word_problems(lib, brief(), "docx") == []  # only a template's file is checked


def test_a_field_with_no_tag_is_refused_and_named_with_its_part(lib):
    bare = sdt(9, "x", "Notes").replace('<w:tag w:val="x"/>', "")
    got = word_problems(lib, dotx(para(sdt(1, "a", "A")), para(bare)))
    assert got == ['The field "Notes" has no tag (word/document.xml): give it one in Word (Properties), so it can be filled.']
    nameless = sdt(9, "x", "x").replace('<w:tag w:val="x"/>', "").replace('<w:alias w:val="x"/>', "")
    assert word_problems(lib, dotx(para(sdt(1, "a", "A")), para(nameless))) == [
        'The plain-text field showing "Click to enter" has no tag (word/document.xml): give it one in Word (Properties), so it can be filled.']


def test_a_tag_used_twice_is_refused_for_now(lib):
    got = word_problems(lib, dotx(para(sdt(1, "theme", "Theme")), para(sdt(2, "theme", "Layout theme"))))
    assert got == ['The tag "theme" is used by 2 fields (Theme, Layout theme): give each field its own tag (word/document.xml).']
    assert word_problems(lib, docx(para(sdt(1, "theme", "Theme")), para(sdt(2, "theme", "Theme"))), "docx") == []  # a .docx is not a template upload


def test_a_field_inside_a_fill_in_field_is_refused(lib):
    outer = ('<w:sdt><w:sdtPr><w:alias w:val="Scope"/><w:tag w:val="scope"/></w:sdtPr><w:sdtContent>'
             + para("Scope: ", sdt(2, "inner", "Inner")) + '</w:sdtContent></w:sdt>')
    got = word_problems(lib, dotx(outer))
    assert got == ['The field "Scope" holds another field inside it ("Inner"): fields cannot be nested (word/document.xml).']
    group = outer.replace("</w:sdtPr>", "<w:group/></w:sdtPr>")  # a group is not a fill-in field: fields may sit in it
    assert word_problems(lib, dotx(group)) == []


def test_macros_encryption_strict_and_a_template_with_no_fields_are_refused_in_words(lib):
    got = word_problems(lib, brief(extra={"word/vbaProject.bin": "x"}))
    assert got == ["word/vbaProject.bin holds macros: a template cannot carry macros: save it as .dotx without them."]
    typed = word_problems(lib, docx(para(sdt(1, "a", "A")), main="application/vnd.ms-word.template.macroEnabledTemplate.main+xml"))
    assert "[Content_Types].xml holds macros" in typed[0]
    assert "macro-enabled template (.dotm)" in word_problems(lib, brief(), "dotm")[0]
    assert "password-protected" in word_problems(lib, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64)[0]
    strict = dotx(para(sdt(1, "a", "A")), root=W.replace("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
                                                          "http://purl.oclc.org/ooxml/wordprocessingml/main"))
    assert "word/document.xml is in Strict Open XML" in word_problems(lib, strict)[0]
    assert word_problems(lib, dotx(para("Plain words, no fields."))) == [
        "The template has no fill-in fields (text, rich text, date, drop-down or combo-box fields in word/document.xml): "
        "upload it as a plain .docx."]
    assert "no fill-in fields" in word_problems(lib, dotx(para(sdt(1, "logo", "Logo", "picture"))))[0]


def test_every_problem_is_said_at_once_and_a_table_of_contents_is_not_a_field(lib):
    toc = ('<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/></w:docPartObj></w:sdtPr>'
           "<w:sdtContent>" + para("Contents") + "</w:sdtContent></w:sdt>")
    two = [sdt(1, "a", "A"), sdt(2, "a", "Again"), sdt(3, "z", "Z").replace('<w:tag w:val="z"/>', "")]
    got = word_problems(lib, dotx(toc, para(*two)))
    assert len(got) == 2 and 'The tag "a" is used by 2 fields' in got[1] and 'has no tag' in got[0]


def test_a_template_with_a_mistake_is_saved_and_not_sent_for_review_and_a_kept_file_is_left_alone(dms, fake):
    hub = dms
    rana = M(hub, "rana")
    bad = hub.add_file(rana, "Document", dotx(para(sdt(1, "t", "T"), sdt(2, "t", "T"))), "Brief.dotx", cool.mime_of("dotx"))
    broken = make_doc(hub, rana, {"title": "Bad brief", "keeper": "rana", "file": bad})   # a draft with a mistake is saved
    with pytest.raises(Invalid, match='The tag "t" is used by 2 fields'):
        hub.update_record(rana, f"Document/{broken['id']}", {"status": "review"})
    good = hub.add_file(rana, "Document", brief(), "Brief.dotx", cool.mime_of("dotx"))
    d = make_doc(hub, rana, {"title": "Good brief", "keeper": "rana", "file": good})
    assert hub.records.read("Document", d["id"])["file"]["blob"] == good["blob"]
    plain = hub.add_file(rana, "Document", worksheet(), "Plain.docx", cool.mime_of("docx"))  # a .docx may repeat a tag
    make_doc(hub, rana, {"title": "Plain brief", "keeper": "rana", "file": plain})
    again = hub.records.read("Document", d["id"])
    hub.update_record(rana, f"Document/{d['id']}", {**again, "title": "Good brief, retitled"})  # the file did not change: not read again


def test_a_released_dotx_template_is_filled_into_a_new_docx_draft(dms, fake):
    hub = dms
    fake()
    rana = M(hub, "rana")
    ref = release(hub, "Project brief", brief(), name="Brief.dotx")
    before = ids(hub)
    run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": "Brief for the move"})
    fields = hub.engine.run(run["id"])["ctx"]["fields"]
    assert [(x["tag"], x["guidance"]) for x in fields["fields"]][:2] == [("theme", "Click to enter"), ("owner", "Name the owner")]
    i = item_for(hub, run, "supply")
    hub.engine.claim(rana, i)
    hub.engine.complete(rana, i, {"theme": "Moving", "owner": "Rana", "scope": "One.\nTwo."})
    (made,) = new_documents(hub, before)
    assert made["file"]["name"] == "Brief for the move.docx"
    data, _ = hub.read_file(rana, f"Document/{made['id']}", made["file"]["blob"])
    assert main_type(data) == WORD_DOC and document_xml(data).count("<w:p>") >= 5 and "Two." in document_xml(data)


# ----------------------------------------------------------------------------------------------------- the workflow
@pytest.fixture
def dms(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    dms_org(hub)
    return hub


def release(hub, title: str, data: bytes, template: bool = True, name: str = "Brief.docx", approve: bool = True) -> str:
    """A document in force (a template unless said): made as a draft by rana, reviewed and approved by amara."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    att = hub.add_file(rana, "Document", data, name, cool.mime_of(name.rsplit(".", 1)[-1]))
    d = make_doc(hub, rana, {"title": title, "keeper": "rana", "file": att, "template": template})
    ref = f"Document/{d['id']}"
    if approve:
        run = open_run(hub, "dms-document", ref)
        hub.update_record(rana, ref, {"change_summary": "First issue.", "status": "review"})
        i = item_for(hub, run, "approve")
        hub.engine.claim(amara, i)
        hub.engine.decide(amara, i, "approve")
        assert hub.records.read("Document", d["id"])["status"] == "released"
    return ref


def new_documents(hub, before: set) -> list[dict]:
    return [d for d in hub.records.search("Document", limit=None) if d["id"] not in before]


def ids(hub) -> set:
    return {d["id"] for d in hub.records.search("Document", limit=None)}


def test_a_filled_document_names_the_exact_version_and_revision_of_the_template_it_was_filled_from(dms, fake):
    """Owner decision: each fill keeps made_from (the template), made_from_version (its record version) and made_from_revision
    (its revision), as the template stood then: a later revision of the template does not change an earlier fill's."""
    hub = dms
    fake()
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref = release(hub, "Project brief", worksheet())

    def fill(title):
        before = ids(hub)
        run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": title})
        i = item_for(hub, run, "supply")
        hub.engine.claim(rana, i)
        hub.engine.complete(rana, i, {"theme": "T", "owner": "Rana", "due": "2026-12-31"})
        (made,) = new_documents(hub, before)
        return hub.records.read("Document", made["id"])
    first = fill("First fill")
    v1, r1 = hub.record_version(ref), hub.records.read(*ref.split("/", 1))["revision"]
    assert first["made_from"] == {"reference": ref} and first["made_from_version"] == v1 and first["made_from_revision"] == r1
    hub.move_record(rana, ref, "draft", {"revision_reason": "A new heading"})
    hub.move_record(rana, ref, "review", {"change_summary": "A new heading"})
    i = item_for(hub, open_run(hub, "dms-document", ref), "approve")
    hub.engine.claim(amara, i)
    hub.engine.decide(amara, i, "approve")
    assert hub.records.read(*ref.split("/", 1))["status"] == "released"
    second = fill("Second fill")
    r2 = hub.records.read(*ref.split("/", 1))["revision"]
    assert r2 == r1 + 1 and second["made_from_revision"] == r2 and second["made_from_version"] == hub.record_version(ref) > v1
    assert second["made_from"] == {"reference": ref}
    again = hub.records.read("Document", first["id"])
    assert again["made_from_revision"] == r1 and again["made_from_version"] == v1   # the first still names its own


def test_a_released_template_is_filled_by_the_values_given_and_filed_as_a_new_draft(dms, fake):
    hub = dms
    f = fake()
    rana, amara = M(hub, "rana"), M(hub, "amara")
    ref = release(hub, "Project brief", worksheet())
    other = make_doc(hub, rana, {"title": "Hand hygiene", "keeper": "rana"})
    before = ids(hub)
    run = hub.engine.start(rana, "dms-template-fill", record=ref,
                           inputs={"title": "Brief for the workshop move", "for": f"Document/{other['id']}"})
    assert hub.engine.run(run["id"])["status"] == "running"
    fields = hub.engine.run(run["id"])["ctx"]["fields"]  # the doer is given the fields and the template's words
    assert [(x["tag"], x["times"]) for x in fields["fields"]] == [("theme", 2), ("owner", 1), ("due", 1)]
    assert fields["fields"][1]["around"] == ["Owner: [owner]"]
    assert any("Logo is a picture" in s for s in fields["skipped"]) and any("Reviewed is a check box" in s for s in fields["skipped"])
    assert "Project brief" in fields["text"] and fields["summary"]
    i = item_for(hub, run, "supply")
    hub.engine.claim(rana, i)
    hub.engine.complete(rana, i, {"theme": "Moving the workshop", "owner": "Rana", "due": "2026-12-31"})  # each field on its own
    assert hub.engine.run(run["id"])["status"] == "completed"
    (made,) = new_documents(hub, before)
    mref = f"Document/{made['id']}"
    assert made["status"] == "draft" and made["title"] == "Brief for the workshop move" and made["keeper"] == "rana"
    assert hub.key_of(mref).startswith("DOC-") and not made.get("template")  # keyed as any document is
    assert "body" not in made and not made.get("change_summary")   # no note of where it came from: the template's own text carries versioning
    assert made["made_from"] == {"reference": ref}
    assert {"rel": "made_from", "ref": mref, "hand": False} in hub.linked(rana, ref)  # the template's page shows the draft made from it
    # what it is for is not recorded (owner decision): the new document holds no link to it
    assert not [x for x in hub.linked(rana, f"Document/{other['id']}") if x["ref"] == mref]
    data, _ = hub.read_file(rana, mref, made["file"]["blob"])
    xml = document_xml(data)
    assert xml.count("Moving the workshop") == 2 and "Rana" in xml and "2026-12-31" in xml  # the same tag, both places
    assert xml.count("showingPlcHdr") == 2 and xml.count("ContentControlPlaceholder") == 2  # only the picture and the check box
    assert "Moving the workshop" in text_of(data)
    walked = open_run(hub, "dms-document", mref)  # the draft follows document control like any other
    assert item_for(hub, walked, "revise")
    assert hub.records.read("Document", ref.split("/")[1])["status"] == "released"  # the template is not changed
    assert [c["path"].rsplit("/", 1)[-1] for c in f.calls].count("transform-document-structure") == 1


def test_the_values_are_held_to_the_templates_fields_and_a_wrong_answer_is_named_back(dms, fake):
    hub = dms
    fake()
    rana = M(hub, "rana")
    ref = release(hub, "Project brief", worksheet())
    run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": "Brief"})
    i = item_for(hub, run, "supply")
    hub.engine.claim(rana, i)
    before = ids(hub)

    def refused(answer: dict) -> str:
        with pytest.raises(Invalid) as e:
            hub.engine.complete(rana, i, answer)
        return " ".join([str(e.value), *map(str, getattr(e.value, "problems", None) or [])])

    assert "Every value is empty" in refused({"theme": " ", "owner": "", "due": ""})
    assert "Every value is empty" in refused({"colour": "red", "logo": "x"})  # what is not one of its fields is not asked
    assert "Every value is empty" in refused({"values": json.dumps({"theme": "T"})})  # nor is one JSON object of them
    assert "longer than 500" in refused({"theme": "T", "due": "D" * 501})  # a date is a line
    assert hub.engine.run(run["id"])["status"] == "running" and new_documents(hub, before) == []  # nothing was filed
    long = "Words. " * 5000  # a long value is allowed, and a blank one leaves its field as it was
    hub.engine.complete(rana, i, {"theme": long, "owner": "", "due": "D"})
    (made,) = new_documents(hub, before)
    data, _ = hub.read_file(rana, f"Document/{made['id']}", made["file"]["blob"])
    xml = document_xml(data)
    assert xml.count("Words.") == 2 * 5000 and "Name the owner" in xml  # the owner stayed as the template had it


def test_the_skills_own_answer_is_still_one_json_object_held_to_the_templates_tags(dms, fake):
    """A workflow that asks the skill's own answer (no fields_from) is held to the tags as before: every tag, no other."""
    hub = dms
    fake()
    lib = next(m for m in hub.pack.modules if m.id == "dms").module.lib
    fields = {"context": {"fields": {"fields": [{"tag": "theme"}, {"tag": "owner"}, {"tag": "due"}]}}}

    def said(values) -> str:
        return " ".join(lib.templates.guard_values({"values": values if isinstance(values, str) else json.dumps(values)}, fields))

    got = said({"theme": "T", "owner": "O", "due": "D", "colour": "red", "logo": "x"})
    assert "not fields of the template: colour, logo" in got and "its fields are theme, owner, due" in got
    assert "No value for: owner, due" in said({"theme": "T"}) and '""' in said({"theme": "T"})
    assert "not text" in said({"theme": ["a"], "owner": "O", "due": "D"})
    assert "JSON object" in said("theme is Moving") and "JSON object keyed" in said("[1, 2]")
    assert "Every value is empty" in said({"theme": " ", "owner": "", "due": ""})
    assert said("```json\n" + json.dumps({"theme": "T", "owner": "", "due": "D"}) + "\n```") == ""
    assert lib.templates.guard_values({"theme": "T", "owner": None, "due": "", "by": "rana"}, fields) == []  # field by field


def test_each_tag_is_asked_under_a_name_of_its_own_that_finds_its_tag_again(lib):
    names = lib.templates.form_names(["Project title", "project-title", "2nd", "", "values", "outcome", "theme", "Ünïcode"])
    assert names == ["project_title", "project_title_2", "field_2nd", "field", "field_values", "field_outcome", "theme",
                     "n_code"]
    got, problems = lib.templates.answer_values({"project_title": "A", "project_title_2": None, "theme": "T", "by": "x"},
                                                ["Project title", "project-title", "theme"])
    assert problems == [] and got == {"Project title": "A", "project-title": "", "theme": "T"}


def test_a_start_is_refused_in_words_unless_it_is_a_released_docx_template_and_collabora_is_there(dms, fake, monkeypatch):
    hub = dms
    rana, sam = M(hub, "rana"), M(hub, "sam")
    released = release(hub, "Project brief", worksheet())
    plain = release(hub, "Hand hygiene", worksheet(), template=False)
    draft = release(hub, "Draft brief", worksheet(), approve=False)
    pdf = release(hub, "Scanned brief", b"%PDF-1.4 x", name="Brief.pdf")
    bare = make_doc(hub, rana, {"title": "No file", "keeper": "rana", "template": True})
    hub.records.update("Document", bare["id"], {**bare, "status": "released"})  # in force without a file: as no review would leave it

    def start(ref, who=rana, **inputs):
        return hub.engine.start(who, "dms-template-fill", record=ref, inputs={"title": "Copy", **inputs})

    with pytest.raises(Invalid, match="not set up here"):  # no Collabora
        start(released)
    f = fake()
    with pytest.raises(Invalid, match="Hand hygiene is not a template"):
        start(plain)
    with pytest.raises(Invalid, match="Draft brief is a template that is not in force"):
        start(draft)
    with pytest.raises(Invalid, match="Scanned brief's file is not a Word document"):
        start(pdf)
    with pytest.raises(Invalid, match="No file has no file"):
        start(f"Document/{bare['id']}")
    with pytest.raises(Invalid) as e:
        hub.engine.start(rana, "dms-template-fill", record=released, inputs={"title": " "})
    assert e.value.problems == ["Title of the new document is required"]   # the start form asks for it before the guard is read
    with pytest.raises(Denied):  # only a document author starts it
        start(released, who=sam)
    assert runs(hub, "dms-template-fill", released) == [] and f.calls == []  # no run, and Collabora was not asked
    with pytest.raises(Invalid) as e:  # what it is for must be a record
        start(released, **{"for": "Document/nothing"})
    assert "there is no Document/nothing" in " ".join(e.value.problems)
    run = start(released)
    assert hub.engine.run(run["id"])["status"] == "running"
    assert len(runs(hub, "dms-template-fill", released)) == 1
    start(released)  # one template is filled for many documents: a second run is no refusal
    assert len(runs(hub, "dms-template-fill", released)) == 2


def test_a_template_whose_collabora_has_gone_when_it_is_filled_holds_the_run_with_the_reason(dms, fake):
    hub = dms
    f = fake()
    rana = M(hub, "rana")
    ref = release(hub, "Project brief", worksheet())
    run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": "Brief"})
    i = item_for(hub, run, "supply")
    hub.engine.claim(rana, i)
    f.status = 500
    before = ids(hub)
    hub.engine.complete(rana, i, {"theme": "T", "owner": "O", "due": "D"})
    assert hub.engine.run(run["id"])["status"] != "completed" and new_documents(hub, before) == []
    failed = hub.engine.run(run["id"])["steps"]["file"]
    assert failed["state"] == "failed" and "refused the file (HTTP 500)" in json.dumps(failed)



def test_an_agent_in_the_group_supplies_the_values_and_its_answer_is_held_to_the_fields_too(dms, fake):
    from nova.agents.runner import run_all_local
    hub = dms
    fake()
    rana = M(hub, "rana")
    hub._create_member(rana, {"id": "template-agent", "kind": "agent", "name": "Template agent", "sponsor": "rana",
                              "roles": ["document-author"],
                              "profile": {"model": "standin", "max_risk": "low", "skills": ["dms-template-values"]}})
    ref = release(hub, "Project brief", worksheet())
    before = ids(hub)
    run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": "Brief by agent"})
    run_all_local(hub, log=lambda *a, **k: None)
    assert hub.engine.run(run["id"])["status"] == "completed"
    assert hub.engine.run(run["id"])["steps"]["supply"]["by"] == "template-agent"
    (made,) = new_documents(hub, before)
    data, _ = hub.read_file(rana, f"Document/{made['id']}", made["file"]["blob"])
    assert text_of(data).count("Theme (to be written)") == 2 and "Owner (to be written)" in text_of(data)
    assert made["status"] == "draft" and made["keeper"] == "rana"  # kept by whoever started it, not by the agent


# --------------------------------------------------------------------------------------------------- a real Collabora
REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
@pytest.mark.parametrize("stats", [True, False], ids=["a Word file", "a file without page counts"])
def test_a_real_collabora_fills_the_template_and_the_words_read_back(monkeypatch, stats):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    template = worksheet(stats=stats)
    found = docfill.structure(template, "docx")
    assert [(c["tag"], c["type"]) for c in found] == [
        ("theme", "plain-text"), ("owner", "plain-text"), ("logo", "picture"), ("theme", "plain-text"),
        ("reviewed", "checkbox"), ("due", "date")]
    values = {c["index"]: {"theme": "Hand hygiene audit", "owner": "Rana Haddad", "due": "2026-12-31"}[c["tag"]]
              for c in found if c["type"] in docfill.FILLABLE}
    filled = docfill.fill(template, "docx", values)
    text = text_of(filled)
    assert text.count("Hand hygiene audit") == 2 and "Rana Haddad" in text and "2026-12-31" in text
    assert "Name the owner" not in text and "Pick a date" not in text
    again = {c["index"]: c["content"] for c in docfill.structure(filled, "docx")}
    assert again[0] == again[3] == "Hand hygiene audit" and again[1] == "Rana Haddad"
    assert document_xml(filled).count("showingPlcHdr") == 2  # the picture and the check box are left as they were


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
@pytest.mark.parametrize("stats", [True, False], ids=["a Word file", "a file without page counts"])
def test_a_real_collabora_fills_a_dotx_with_a_line_break_and_several_paragraphs(lib, monkeypatch, stats):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    template = brief(stats=stats)
    assert lib.template_check.file_problems(template, "dotx") == []
    got = lib.templates.read_fields(template, "dotx")
    assert [x["tag"] for x in got["fields"]] == ["theme", "owner", "scope"] and got["fields"][1]["guidance"] == "Name the owner"
    out = lib.templates.fill_template(template, "dotx", {"theme": "Line one\nLine two", "owner": "Rana Haddad",
                                                         "scope": "First point.\nSecond point.\nThird point."})
    xml = document_xml(out)
    assert main_type(out) == WORD_DOC
    assert "Line one" in xml and "<w:br/>" in xml.split("Line one", 1)[1].split("Line two", 1)[0]  # Collabora's line break
    field = re.search(r'<w:tag w:val="scope"/>.*?</w:sdt>', xml, re.S).group(0)
    assert field.count("<w:p>") + field.count("<w:p ") == 3  # one paragraph for each line, kept through Collabora's write
    assert "Rana Haddad" in text_of(out) and "Third point." in text_of(out) and "Name the owner" not in text_of(out)
    only = lib.templates.fill_template(template, "dotx", {"scope": "Alone.\nTwo."})
    assert "Alone." in text_of(only) and document_xml(only).count("<w:p>") >= 3


def test_a_rich_text_field_that_collabora_handed_back_as_plain_text_alone_in_its_paragraph_is_made_a_field_of_paragraphs_again(lib):
    """The shape a real Collabora writes (dumped from CODE 26.04): the field is inside a paragraph of its own."""
    handed = ('<w:p><w:pPr><w:pStyle w:val="BodyText"/><w:bidi w:val="0"/><w:jc w:val="start"/><w:rPr></w:rPr></w:pPr>'
              '<w:sdt><w:sdtPr><w:alias w:val="Scope"/><w:tag w:val="scope"/><w:id w:val="3"/><w:text/></w:sdtPr><w:sdtContent>'
              '<w:r><w:rPr></w:rPr></w:r><w:r><w:rPr></w:rPr><w:t>A</w:t><w:br/><w:t>B</w:t></w:r></w:sdtContent></w:sdt></w:p>')
    xml = '<w:document ' + W + '><w:body>' + para("Before ", sdt(1, "x", "X")) + handed + "</w:body></w:document>"
    wc = lib.word_controls
    one = [c for c in wc.scan(xml) if c.tag == "scope"][0]
    out = wc.fill_one(xml, one, "A\nB\n\nC <&>")
    field = re.search(r"<w:sdt><w:sdtPr><w:alias w:val=\"Scope\"/>.*?</w:sdt>", out, re.S).group(0)
    assert "<w:text/>" not in field and field.count("<w:p>") == 3 and "<w:br/>" not in field
    assert field.count('<w:pStyle w:val="BodyText"/>') == 3 and "C &lt;&amp;&gt;" in field
    assert wc.scan(out)[1].block and out.startswith(xml[:xml.index(handed)])  # a block-level field now; nothing before it changed
    shared = xml.replace('<w:sdtContent><w:r><w:rPr></w:rPr></w:r>', '<w:sdtContent><w:r><w:rPr></w:rPr></w:r>').replace(
        "<w:p><w:pPr><w:pStyle", "<w:p><w:r><w:t>Scope: </w:t></w:r><w:pPr><w:pStyle")
    assert wc.fill_one(shared, [c for c in wc.scan(shared) if c.tag == "scope"][0], "A\nB") is None  # words beside it: line breaks stay


# ------------------------------------------------------------------------------ a draft made from a template fills its own fields
@pytest.fixture
def tree(hub):
    """The document tree helpers' hub (dmstree): sam writes, rana and amara control."""
    tree_org(hub)
    return hub


def made_from_template(hub, fake_collabora=True):
    """A released template "Project brief" (a .dotx) used by sam to make a package: the package's copy of the brief, a draft marked to be
    filled, as its record."""
    from dmstree import doc, release as release_template, space, template, use
    where = space(hub, "Work")
    t = template(hub, "sam", "Brief pack", space(hub, "Templates"))
    doc(hub, "sam", "Project brief", t, ("Brief.dotx", brief()))
    tref = f"Template/{t['id']}"
    release_template(hub, tref)
    _, got = use(hub, tref, "Move the workshop", where=where, keeper="sam", who="sam")
    (ref,) = [r for r in got["to_fill"]]
    return ref


def field_words(hub, ref: str, lib) -> dict:
    """What each fill-in field of the document's file shows now: {tag: words} (what is still the template's guidance is shown too)."""
    rec = hub.records.read(*ref.split("/", 1))
    data, _ = hub.read_file(M(hub, "sam"), ref, rec["file"]["blob"])
    xml = document_xml(data)
    return {c.tag: c.shown for c in lib.word_controls.scan(xml)}


def dms_lib(hub):
    return next(m for m in hub.pack.modules if m.id == "dms").module.lib


def test_a_package_copy_marked_to_fill_has_its_own_fields_filled_in_place_by_its_keeper_and_the_mark_clears(tree, fake):
    hub = tree
    f = fake()
    sam = M(hub, "sam")
    ref = made_from_template(hub)
    lib = dms_lib(hub)
    before = hub.records.read(*ref.split("/", 1))
    assert "to_fill" not in before and before["status"] == "draft" and before["file"]["name"] == "Brief.docx"
    assert lib.package_fields.has_unfilled(hub, before)
    assert field_words(hub, ref, lib)["theme"] == "Click to enter"
    run = hub.engine.start(sam, "dms-document-fill", record=ref)
    i = item_for(hub, run, "supply")
    hub.engine.claim(sam, i)
    shown = hub.engine.context(sam, i)["context"]["provider:dms-document-fields"]
    assert [x["tag"] for x in shown["fields"]] == ["theme", "owner", "scope"]   # its own fields, read from its own file
    hub.engine.complete(sam, i, {"theme": "Moving the workshop", "owner": "Rana", "scope": "One.\nTwo."})  # each field on its own
    assert hub.engine.run(run["id"])["status"] == "completed"
    after = hub.records.read(*ref.split("/", 1))
    assert after["id"] == before["id"] and after["status"] == "draft"   # the same draft, not a copy
    assert "to_fill" not in after and not lib.package_fields.has_unfilled(hub, after)
    assert after["file"]["blob"] != before["file"]["blob"] and after["file"]["name"] == "Brief.docx"
    words = field_words(hub, ref, lib)
    assert words["theme"] == "Moving the workshop" and words["owner"] == "Rana" and words["scope"] == "One.Two."   # a paragraph for each line
    data, _ = hub.read_file(sam, ref, after["file"]["blob"])
    assert document_xml(data).count("showingPlcHdr") == 2   # only the picture and the check box, which are not filled, keep their look
    assert any(c["path"].endswith("transform-document-structure") for c in f.calls)


def test_a_field_left_blank_keeps_the_mark_until_it_is_filled_and_a_filled_draft_is_no_longer_offered_it(tree, fake):
    hub = tree
    fake()
    sam = M(hub, "sam")
    ref = made_from_template(hub)

    def fill(values: dict):
        run = hub.engine.start(sam, "dms-document-fill", record=ref)
        i = item_for(hub, run, "supply")
        hub.engine.claim(sam, i)
        hub.engine.complete(sam, i, values)

    fill({"theme": "Moving", "owner": "", "scope": ""})
    got = hub.records.read(*ref.split("/", 1))
    assert dms_lib(hub).package_fields.has_unfilled(hub, got)                           # two fields are still showing their guidance
    fill({"theme": "Moving", "owner": "Rana", "scope": "Points."})
    got = hub.records.read(*ref.split("/", 1))
    assert not dms_lib(hub).package_fields.has_unfilled(hub, got)
    with pytest.raises(Invalid, match="Project brief has no fields still to fill"):
        hub.engine.start(sam, "dms-document-fill", record=ref)


def test_the_fill_in_is_refused_in_words_on_a_released_document_a_template_and_a_file_that_is_not_word(tree, fake):
    from dmstree import doc, space
    hub = tree
    fake()
    sam, rana = M(hub, "sam"), M(hub, "rana")
    lib = dms_lib(hub)
    where = space(hub, "Held")
    made = doc(hub, "sam", "In force", where, ("Plain.docx", worksheet()))
    ref = f"Document/{made['id']}"
    run = open_run(hub, "dms-document", ref)
    hub.update_record(sam, ref, {"change_summary": "First issue.", "status": "review"})
    i = item_for(hub, run, "approve")
    hub.engine.claim(M(hub, "amara"), i)
    hub.engine.decide(M(hub, "amara"), i, "approve")
    assert hub.records.read("Document", made["id"])["status"] == "released"
    with pytest.raises(ValueError, match=r"In force is released, not a draft: only a draft's own file is filled in"):
        lib.templates.act_fill_document(hub.engine, {"id": "r", "record": ref}, None, {"values": {"theme": "x"}},
                                        hub.engine.automation_actor({"workflow_id": "w", "version": 1, "title": "t"}))
    with pytest.raises(Invalid, match="In force is released, not a draft"):   # and a start is refused in the same words
        hub.engine.start(sam, "dms-document-fill", record=ref)
    tpl = doc(hub, "sam", "A template", where, ("T.docx", worksheet()), template=True)
    problems = lib.templates.document_problems(hub, hub.records.read("Document", tpl["id"]))
    assert problems == ["A template is a template: it is filled into a new document (Fill a document template), and keeps its fields."]
    pdf = doc(hub, "sam", "Scan", where, ("Scan.pdf", b"%PDF-1.4 x"))
    assert "not a Word document (.docx)" in lib.templates.document_problems(hub, hub.records.read("Document", pdf["id"]))[0]
    bare = doc(hub, "sam", "Nothing attached", where)
    assert "has no file" in lib.templates.document_problems(hub, hub.records.read("Document", bare["id"]))[0]
    assert lib.templates.document_problems(hub, None) == ["There is no such document."]


def test_a_document_is_filled_once_a_busy_collabora_has_a_place_and_one_that_stays_busy_is_said_to_be(tree, fake, monkeypatch):
    """Collabora does so many conversions at one time and refuses one more (HTTP 503): that is not the file's fault, and it is not
    down. Undo: raise at the first 503."""
    from dmstree import doc, space
    from nova.integrations import convert
    monkeypatch.setattr(convert, "BUSY_PAUSE", (0.01, 0.02))
    hub, f = tree, fake(busy=2)
    ref = f"Document/{doc(hub, 'sam', 'Plan (invented)', space(hub, 'Work'), ('Plan.docx', worksheet()))['id']}"
    run = {"id": "r", "record": ref, "workflow_id": "w", "version": 1, "title": "t"}
    fill = lambda **values: dms_lib(hub).templates.act_fill_document(   # noqa: E731
        hub.engine, run, None, {"values": values}, hub.engine.automation_actor(run))
    words = lambda: document_xml(hub.db.get_file(hub.records.read(*ref.split("/", 1))["file"]["blob"])[0])   # noqa: E731
    fill(theme="Moving day")
    assert f.refused == 2 and "Moving day" in words()
    monkeypatch.setattr(convert, "BUSY_FOR", 0.2)
    f.busy = float("inf")
    with pytest.raises(ValueError, match="^Collabora is busy: .* Try again in a minute"):
        fill(theme="Another day")
    assert f.refused > 3 and not convert.is_down() and "Another day" not in words()
    f.busy = 0
    fill(theme="Another day")   # asked again at once: nothing was held against it
    assert "Another day" in words()


def test_the_fill_in_asks_each_field_by_its_title_with_its_tag_below_and_no_json(tree, fake):
    from nova.web.server import App
    from test_web import token
    hub = tree
    fake()
    sam = M(hub, "sam")
    ref = made_from_template(hub)
    run = hub.engine.start(sam, "dms-document-fill", record=ref)
    i = item_for(hub, run, "supply")
    hub.engine.claim(sam, i)
    form = [f for f in hub.engine.context(sam, i)["fields"] if not f.get("hidden")]
    assert [(f["name"], f["label"], f["type"]) for f in form] == [("theme", "Theme", "text"), ("owner", "Owner", "text"),
                                                                  ("scope", "Scope", "text")]
    page = App(hub, dev=False).handle("GET", f"/items/{i}/answer", {"authorization": f"Bearer {token(hub, 'sam')}"},
                                      b"")[2].decode()
    form_html = page.split("<form", 1)[1]
    for name, label in (("theme", "Theme"), ("owner", "Owner"), ("scope", "Scope")):
        assert f'name="{name}"' in form_html and f">{label}" in form_html  # one box for each, by its title
    assert "Tag owner" not in form_html and "It says now" not in form_html                # no tag, no code words
    assert "The template shows: Name the owner" in form_html                              # its guidance below it, in words
    # the guidance is a sentence of its own: closed with a full stop before what the field takes (walk 4)
    assert "The template shows: Name the owner. It takes " in form_html, form_html
    assert 'name="values"' not in form_html and "JSON" not in form_html and "month" not in page.lower()
    step = hub.workflow("dms-document-fill")[0].step("supply")
    assert [f["name"] for f in hub.engine.fields_for(step, hub.engine.run(run["id"])) if not f.get("hidden")] == ["theme", "owner", "scope"]


def test_a_draft_with_no_fill_in_fields_is_refused_in_words_before_it_starts(tree, fake):
    from dmstree import doc, space
    hub = tree
    fake()
    sam = M(hub, "sam")
    made = doc(hub, "sam", "Plain letter", space(hub, "Letters"), ("Letter.docx", docx(para("Dear reader,"), para("Words."))))
    with pytest.raises(Invalid, match="Plain letter has no fields still to fill"):
        hub.engine.start(sam, "dms-document-fill", record=f"Document/{made['id']}")
    assert runs(hub, "dms-document-fill", f"Document/{made['id']}") == []


def test_the_owner_of_a_draft_with_a_fill_in_started_sees_the_moves_of_both_of_their_steps(tree, fake):
    """W4 BLOCKER: a person may hold two open steps on one record (the draft's own control step, and the fill-in's step to supply
    the values). The page kept one of them, the last read, so the draft's step hid the fill-in's button and the strip said it
    waited for them with nothing to do. Both steps' moves are in the strip now, each in its own group named for its step. Undo:
    in ``record_work_parts`` set ``act = {...}`` where it appends to ``acts`` (the last step read hides the other)."""
    from dmstree import doc, space
    from nova.web.server import App
    from test_web import token
    hub = tree
    fake()
    sam = M(hub, "sam")
    ref = f"Document/{doc(hub, 'sam', 'Brief', space(hub, 'Work'), ('Brief.docx', docx(para('Client: ', sdt(1, 'client', 'Client')))))['id']}"
    write = item_for(hub, open_run(hub, "dms-document", ref), "revise")
    assert hub.db.items.get(write)["assignee"] == "sam"   # the owner holds the draft's own step
    run = hub.engine.start(sam, "dms-document-fill", record=ref)
    supply = item_for(hub, run, "supply")
    hub.engine.claim(sam, supply)   # both are theirs now
    page = App(hub, dev=False).handle("GET", f"/records/{ref}", {"authorization": f"Bearer {token(hub, 'sam')}"}, b"")[2].decode()
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert f"/items/{supply}/answer" in strip and "Fill in its fields…" in strip   # the fill-in's own move
    assert "/move?to=review" in strip and "Send for review…" in strip               # beside the draft's own
    assert 'role="group" aria-label="Supply the values for the document&#x27;s fields"' in strip   # named for its step
    assert strip.count('class="wfs-about') == 2   # the words of both steps, neither hides the other
    work = App(hub, dev=False).handle("GET", f"/records/{ref}?tab=work", {"authorization": f"Bearer {token(hub, 'sam')}"}, b"")[2].decode()
    assert work.count("Do it: it is at the top of this page") == 2 and 'id="work"' in work   # a pointer for each, and where it points is there


def _two_steps_page(hub, fake, *, fill: bool):
    """sam's page for his own draft, with or without the fill-in run started (so with one open step or two)."""
    from dmstree import doc, space
    from nova.web.server import App
    from test_web import token
    fake()
    sam = M(hub, "sam")
    ref = f"Document/{doc(hub, 'sam', 'Brief', space(hub, 'Work'), ('Brief.docx', docx(para('Client: ', sdt(1, 'client', 'Client')))))['id']}"
    open_run(hub, "dms-document", ref)
    if fill:
        hub.engine.claim(sam, item_for(hub, hub.engine.start(sam, "dms-document-fill", record=ref), "supply"))
    page = App(hub, dev=False).handle("GET", f"/records/{ref}", {"authorization": f"Bearer {token(hub, 'sam')}"}, b"")[2].decode()
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def test_with_two_open_steps_each_steps_moves_sit_under_a_line_that_names_it(tree, fake):
    """W5 ui5 item 1: the strip said which step a group of moves was for only to a screen reader. With two open steps each group of
    moves has its step's title in sight; Discard draft is no step's, but in the page's menu (#610). Undo: in ``workflow_strip``
    make ``multi`` always False."""
    strip = _two_steps_page(tree, fake, fill=True)
    revise, supply = "Write the revision and send it for review", "Supply the values for the document&#x27;s fields"
    groups = re.findall(r'<div class="wfs-act wfs-step" role="group" aria-label="([^"]*)"><span class="wfs-k">([^<]*)</span>(.*?)</div>',
                        strip, re.S)
    assert sorted((a, k) for a, k, _ in groups) == sorted([(revise, revise), (supply, supply)])   # the title is text, not only a label
    by = {a: body for a, _, body in groups}
    assert "Send for review…" in by[revise] and "Send for review" not in by[supply]
    assert "Fill in its fields…" in by[supply] and "Fill in" not in by[revise]
    assert "Discard draft" not in strip
    assert "Other moves" not in strip


def test_with_one_open_step_the_strip_is_as_before(tree, fake):
    """W5 ui5 item 1: one step only, no heading per step. Undo: in ``workflow_strip`` make ``multi`` always True."""
    strip = _two_steps_page(tree, fake, fill=False)
    assert "wfs-step" not in strip and "Send for review…" in strip and "Discard draft" not in strip
    assert 'class="wfs-k">Other moves' not in strip


def test_the_fill_in_waits_for_the_person_who_started_it_by_name(tree, fake):
    """W5 docs5 finding 5: the fill-in's step waited for the group Document author, not for whoever started it. It is theirs by
    name (the group only limits who may be picked). Undo: take assign_to off the supply step in dms-document-fill.json."""
    hub = tree
    fake()
    run = hub.engine.start(M(hub, "sam"), "dms-document-fill", record=made_from_template(hub))
    item = hub.db.items.get(item_for(hub, run, "supply"))
    assert item["assignee"] == "sam" and item["role"] == "document-author"


# ------------------------------------------------------------------------------------------- a PowerPoint template (dms 70)
def slides_template() -> bytes:
    """A good PowerPoint template (``.potx``): six ``fill_`` shapes' worth of the presentation tests' deck, invented words."""
    from test_dms_pptx_fill import good
    return good(template=True)


def slide_words(hub, ref: str) -> dict:
    """What each ``fill_`` shape of the document's file holds now, by key (only a shape with words of its own)."""
    rec = hub.records.read(*ref.split("/", 1))
    data, _ = hub.read_file(M(hub, "sam"), ref, rec["file"]["blob"])
    return dms_lib(hub).pptx_fill.field_words(data)


def pptx_made_from_template(hub) -> str:
    """A released template "Deck pack" holding a .potx, used by sam: the package's copy of the deck (a .pptx draft marked to fill)."""
    from dmstree import doc, release as release_template, space, template, use
    t = template(hub, "sam", "Deck pack", space(hub, "Templates"))
    doc(hub, "sam", "Project deck", t, ("Deck.potx", slides_template()))
    tref = f"Template/{t['id']}"
    release_template(hub, tref)
    _, got = use(hub, tref, "Move the workshop", where=space(hub, "Work"), keeper="sam", who="sam")
    (ref,) = [r for r in got["to_fill"]]
    return ref


def test_a_released_potx_used_in_a_folder_becomes_a_pptx_draft_marked_to_fill(tree):
    hub = tree
    ref = pptx_made_from_template(hub)
    rec = hub.records.read(*ref.split("/", 1))
    assert "to_fill" not in rec and rec["status"] == "draft" and rec["file"]["name"] == "Deck.pptx"
    assert rec["file"]["contentType"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    data, _ = hub.read_file(M(hub, "sam"), ref, rec["file"]["blob"])
    types = zipfile.ZipFile(io.BytesIO(data)).read("[Content_Types].xml").decode()
    assert "presentationml.presentation.main+xml" in types and "presentationml.template.main+xml" not in types   # no longer a template
    assert [f["key"] for f in dms_lib(hub).pptx_fill.fields(data)] == ["title", "owner", "summary", "Budget"]   # its fields are there to fill
    assert dms_lib(hub).package_fields.has_unfilled(hub, rec)


def test_the_fill_workflow_fills_a_pptx_draft_in_place_and_clears_the_mark_once_every_shape_has_words(tree):
    hub = tree
    sam = M(hub, "sam")
    ref = pptx_made_from_template(hub)
    before = hub.records.read(*ref.split("/", 1))
    run = hub.engine.start(sam, "dms-document-fill", record=ref)
    i = item_for(hub, run, "supply")
    hub.engine.claim(sam, i)
    shown = hub.engine.context(sam, i)["context"]["provider:dms-document-fields"]
    assert [x["tag"] for x in shown["fields"]] == ["title", "owner", "summary", "Budget"] and shown["fields"][0]["slide"] == 1
    assert [f["label"] for f in shown["form"]][:2] == ["Title", "Owner"]
    assert "The name of the project" in shown["form"][0]["help"] and "slide 1" in shown["form"][0]["help"]
    hub.engine.complete(sam, i, {"title": "Moving the workshop", "owner": "Rana", "summary": "", "budget": "Forty (invented)"})
    assert hub.engine.run(run["id"])["status"] == "completed"
    mid = hub.records.read(*ref.split("/", 1))
    assert mid["id"] == before["id"] and mid["file"]["name"] == "Deck.pptx"   # "Already written" is words of its own
    assert slide_words(hub, ref) == {"title": "Moving the workshop", "owner": "Rana", "summary": "Already written", "Budget": "Forty (invented)"}
    assert not dms_lib(hub).package_fields.has_unfilled(hub, mid)


def test_a_field_left_blank_in_a_presentation_stays_to_fill_and_the_start_is_refused_when_it_has_no_fill_shape(tree):
    from dmstree import doc, package, ref as refof, space
    from test_dms_pptx_fill import deck, para, shape
    hub = tree
    sam = M(hub, "sam")
    ref = pptx_made_from_template(hub)
    run = hub.engine.start(sam, "dms-document-fill", record=ref)
    i = item_for(hub, run, "supply")
    hub.engine.claim(sam, i)
    hub.engine.complete(sam, i, {"title": "Only the title", "owner": "", "budget": ""})
    left = hub.records.read(*ref.split("/", 1))
    assert dms_lib(hub).package_fields.has_unfilled(hub, left) and slide_words(hub, ref)["title"] == "Only the title"
    plain = doc(hub, "sam", "Plain deck", package(hub, "Plain pack", space(hub, "Work")), ("Plain.pptx", deck([shape("Footer", para("x"))])))
    problems = dms_lib(hub).templates.fill_start_guard({}, {"run": {"record": refof(plain)}, "by": {"id": "sam"}}, hub)
    assert problems and "no fields still to fill" in problems[0]


def test_a_released_potx_is_filled_by_the_values_given_into_a_new_pptx_draft(dms):
    hub = dms
    rana = M(hub, "rana")
    ref = release(hub, "Project deck", slides_template(), name="Deck.potx")
    before = ids(hub)
    run = hub.engine.start(rana, "dms-template-fill", record=ref, inputs={"title": "Deck for the move"})
    assert hub.engine.run(run["id"])["status"] == "running"
    fields = hub.engine.run(run["id"])["ctx"]["fields"]
    assert [(x["tag"], x["takes"]) for x in fields["fields"]] == [("title", "text"), ("owner", "text"), ("summary", "text"), ("Budget", "text")]
    assert "Already written" in fields["text"] and fields["summary"]
    i = item_for(hub, run, "supply")
    hub.engine.claim(rana, i)
    hub.engine.complete(rana, i, {"title": "Moving the workshop", "owner": "Rana", "summary": "", "budget": "Forty (invented)"})
    assert hub.engine.run(run["id"])["status"] == "completed"
    (made,) = new_documents(hub, before)
    assert made["file"]["name"] == "Deck for the move.pptx" and made["status"] == "draft" and made["made_from"] == {"reference": ref}
    assert made["file"]["contentType"].endswith("presentationml.presentation")
    mref = f"Document/{made['id']}"
    assert slide_words(hub, mref) == {"title": "Moving the workshop", "owner": "Rana", "summary": "Already written", "Budget": "Forty (invented)"}
    assert hub.records.read("Document", ref.split("/")[1])["status"] == "released"   # the template is not changed


def test_a_potx_start_is_refused_in_words_only_when_it_is_not_a_template_a_released_one_or_a_word_or_powerpoint_file(dms):
    hub = dms
    rana = M(hub, "rana")
    lib = dms_lib(hub)
    ref = release(hub, "Plain deck", slides_template(), template=False, name="Deck.potx")
    got = lib.templates.start_guard({"title": "x"}, {"run": {"record": ref}}, hub)
    assert got and "not a template" in got[0]
    sheet = release(hub, "Costs sheet", worksheet(), name="Costs.xlsx")
    got = lib.templates.start_guard({"title": "x"}, {"run": {"record": sheet}}, hub)
    assert got and "Word document (.docx or .dotx) or a PowerPoint presentation (.pptx or .potx)" in got[0] and "Word, Excel or PowerPoint template" in got[0]
    ok = release(hub, "Deck", slides_template(), name="Deck.potx")
    assert lib.templates.start_guard({"title": "x"}, {"run": {"record": ok}}, hub) == []   # Collabora is not asked for a presentation


def test_the_agents_package_fill_fills_a_presentation_a_chunk_at_a_time_and_marks_the_shapes_it_cannot_fill(tree):
    hub = tree
    sam = M(hub, "sam")
    ref = pptx_made_from_template(hub)
    pf = dms_lib(hub).package_fields
    pkg = hub.records.read(*ref.split("/", 1))["owned_by"]["reference"] if isinstance(hub.records.read(*ref.split("/", 1)).get("owned_by"), dict) else None
    assert pkg and pkg.startswith("DocumentPackage/")
    run = {"id": "run-chunk", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}
    actor = hub.engine.automation_actor(run)
    first = pf.next_to_fill(hub, pkg, limit=2)
    assert first["document"] == ref and [f["key"] for f in first["fields"]] == ["title", "owner"] and first["left"] == 3
    assert first["fields"][0]["context"] == "Slide 1" and first["fields"][0]["guidance"] == "The name of the project"
    assert first["fields"][1]["state"] == "guidance" and first["fields"][1]["guidance"] == "Owner"
    chunks = 0
    while (chunk := pf.next_to_fill(hub, pkg, limit=2)) is not None:   # the stand-in model writes a line for each field, but cannot answer Budget
        chunks += 1
        assert chunks < 5
        values = {f["key"]: f"{f['title']} (to be written)" for f in chunk["fields"] if f["key"] != "Budget"}
        cant = {f["key"] for f in chunk["fields"] if f["key"] == "Budget"}
        got = pf.fill_package(hub, actor, pkg, values, mark=cant, run_id=run["id"], said="Filled by a model")
        assert got
    assert chunks == 2
    words = slide_words(hub, ref)
    assert words["title"] == "title (to be written)" and words["owner"] == "owner (to be written)" and "Budget" not in words
    data, _ = hub.read_file(sam, ref, hub.records.read(*ref.split("/", 1))["file"]["blob"])
    assert {f["key"]: f["state"] for f in dms_lib(hub).pptx_fill.fields(data)} == {
        "title": "filled", "owner": "filled", "summary": "filled", "Budget": "marked"}
    shape = re.search(r'<p:sp>(?:(?!</p:sp>).)*name="FILL_Budget".*?</p:sp>', zipfile.ZipFile(io.BytesIO(data)).read("ppt/slides/slide2.xml").decode(), re.S).group(0)
    assert "{REQUIRES INPUT}" in shape and 'val="FF0000"' in shape   # red, for a person to write
    left = hub.records.read(*ref.split("/", 1))
    assert pf.has_unfilled(hub, left)   # a marked shape is still to fill
    assert pf.next_to_fill(hub, pkg) is None   # and the agent is not offered it again
