"""A rich-text field that stands alone in its paragraph (the shape a Word file has once the editor has saved it) takes one
paragraph for each line of a several-line answer, as a block field does."""
import io
import re
import zipfile
from pathlib import Path

import pytest

from dmslib import docfill, filecomments
from nova import pack as packmod
from test_dms_fill_comments import WHEN, WHO, comments, with_header
from test_dms_templates import FakeCollabora, docx, document_xml, fake, para, sdt, sdt_block  # noqa: F401 - fake is a fixture

BULLET = '<w:pPr><w:pStyle w:val="ListBullet"/></w:pPr>'


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib


def alone(i: int, tag: str, kind: str = "rich") -> str:
    return f"<w:p>{BULLET}{sdt(i, tag, tag, kind)}</w:p>"


def block(i: int, tag: str) -> str:
    return sdt_block(i, tag, tag).replace("BodyText", "ListBullet")


def cell(part: str) -> str:
    return f"<w:tbl><w:tr><w:tc>{part}</w:tc></w:tr></w:tbl>"


def bullets(xml: str) -> list[str]:
    """The words of each bullet paragraph, a line break as ``/``."""
    got = re.findall(r'<w:p><w:pPr><w:pStyle w:val="ListBullet"/>.*?</w:p>', xml, re.S)
    return ["".join(a or "/" for a in re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>|<w:br/>", p)) for p in got]


def with_comment(lib, data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        changed, ids = filecomments.docx_comments(zf, WHO, "AA", WHEN, ["Say how."])
    xml = document_xml(data)
    changed["word/document.xml"] = lib.word_controls.add_comment(xml, lib.word_controls.scan(xml)[0], ids[0]).encode()
    return filecomments.rewrite(data, changed)


@pytest.mark.parametrize("shape", [block, alone], ids=["block", "inline"])
@pytest.mark.parametrize("path", ["plain", "bold", "comment"])
def test_each_line_is_a_bullet_and_filling_twice_gives_the_same(lib, fake, shape, path):
    fake()
    data = docx(shape(1, "scope"), cell(shape(2, "scope")))
    if path == "comment":
        data = with_comment(lib, data)
    text = "**First** point\nSecond point" if path == "bold" else "First point\nSecond point"

    def fill(was):
        return lib.templates._fill_controls(was, docfill.structure(was, "docx"), {"scope": text}, path == "bold")
    out = fill(data)
    xml = document_xml(out)
    assert bullets(xml) == ["First point", "Second point"] * 2 and "**" not in xml
    assert xml.count("<w:b/>") == (2 if path == "bold" else 0)
    assert [(c["text"], c["passage"].split()) for c in comments(out)] == (
        [("Say how.", ["First", "point", "Second", "point"])] if path == "comment" else [])
    assert document_xml(fill(out)) == xml


@pytest.mark.parametrize("bold", [False, True], ids=["plain", "bold"])
def test_a_plain_text_field_and_a_field_beside_other_words_keep_line_breaks(lib, fake, bold):
    fake()
    data = docx(para(sdt(1, "owner", "owner")), f"<w:p>{BULLET}<w:r><w:t>Lead: </w:t></w:r>{sdt(2, 'lead', 'lead', 'rich')}</w:p>")
    out = lib.templates.fill_template(data, "docx", {"owner": "**A**\nB", "lead": "C\nD"}, bold=bold)
    assert bullets(document_xml(out)) == ["Lead: C/D"]
    assert document_xml(out).count("<w:br/>") == 2 and ("**" in document_xml(out)) == (not bold)


def test_one_line_leaves_an_inline_field_inline(lib, fake):
    fake()
    out = lib.templates.fill_template(docx(alone(1, "scope")), "docx", {"scope": "Only this"})
    c = lib.word_controls.scan(document_xml(out))[0]
    assert not c.block and bullets(document_xml(out)) == ["Only this"]


def test_an_inline_field_in_a_header_gets_bullets_where_nova_writes_the_fields(lib, fake):
    fake()
    data = with_header(alone(1, "scope"), header=alone(2, "scope"))
    out = lib.templates._fill_controls(data, docfill.structure(data, "docx"), {"scope": "**One**\nTwo"}, True)
    assert bullets(zipfile.ZipFile(io.BytesIO(out)).read("word/header1.xml").decode()) == ["One", "Two"]


def test_fields_written_into_a_document_give_an_inline_field_bullets_too(lib):
    out = lib.package_fields.fill_file(docx(alone(1, "scope")), "docx", {"scope": "One\nTwo"})[0]
    assert bullets(document_xml(out)) == ["One", "Two"]


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STYLES = (f'<w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:styleId="Normal" w:default="1"/>'
          '<w:style w:type="paragraph" w:styleId="ListBullet"><w:pPr><w:numPr><w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Late"><w:basedOn w:val="ListBullet"/></w:style></w:styles>')
DIRECT = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr>'
SECT = '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'


@pytest.mark.parametrize("ppr, listed", [
    (BULLET, True), (DIRECT, True), ('<w:pPr><w:pStyle w:val="Late"/></w:pPr>', True),
    ('<w:pPr><w:pStyle w:val="Normal"/></w:pPr>', False), ("", False),
    ('<w:pPr><w:pStyle w:val="ListBullet"/><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>', False),
], ids=["by its style", "by its own numbering", "by a style it is based on", "no list", "no style", "numbering taken off"])
@pytest.mark.parametrize("path", ["plain", "bold", "written"])
def test_a_plain_text_field_alone_in_a_list_paragraph_takes_a_paragraph_for_each_line(lib, fake, ppr, listed, path):
    fake()
    data = docx(f"<w:p>{ppr}{sdt(1, 'scope', 'scope')}</w:p>", extra={"word/styles.xml": STYLES})
    values = {"scope": "**One**\nTwo" if path != "plain" else "One\nTwo"}
    out = (lib.package_fields.fill_file(data, "docx", values, bold=True)[0] if path == "written"
           else lib.templates.fill_template(data, "docx", values, bold=path == "bold"))
    xml = document_xml(out)
    body = xml[xml.index("<w:body>"):]
    assert (len(re.findall(r"<w:p[ >]", body)), body.count("<w:br/>")) == ((2, 0) if listed else (1, 1))
    assert xml.count("<w:b/>") == (1 if listed and path != "plain" else 0) and "**" not in xml


def empty(ppr: str = "") -> str:
    """A paragraph with nothing in it, as Collabora writes one."""
    return f"<w:p>{ppr}<w:r><w:rPr></w:rPr></w:r></w:p>"


@pytest.mark.parametrize("kept", [False, True], ids=["none before", "one at each end before"])
@pytest.mark.parametrize("bold", [False, True], ids=["plain", "bold"])
def test_the_paragraphs_collaboras_fill_adds_at_the_ends_of_the_body_are_taken_off(lib, fake, monkeypatch, bold, kept):
    """The shape of a saved report: fields in a table's cells, and a list's only line last in the body."""
    real = FakeCollabora.answer

    def adds(self, path, parts):
        body, code = real(self, path, parts)
        if not path.endswith("/transform-document-structure"):
            return body, code
        xml = document_xml(body)
        xml = xml.replace("<w:body>", "<w:body>" + empty('<w:pPr><w:pStyle w:val="Normal"/><w:rPr></w:rPr></w:pPr>'))
        return self._with(body, xml.replace(SECT, empty(BULLET) + SECT)), code
    monkeypatch.setattr(FakeCollabora, "answer", adds)
    fake()
    own = [empty()] if kept else []
    data = docx(*own, para("Report"), cell(para(sdt(1, "won", "won"))), alone(2, "scope"), *own, SECT)
    out = lib.templates.fill_template(data, "docx", {"won": "$5", "scope": "**One**\nTwo" if bold else "One\nTwo"}, bold=bold)
    xml = document_xml(out)
    assert bullets(xml) == ["One", "Two"]
    assert len(re.findall(r"<w:p[ >]", xml)) == 4 + 2 * len(own)
    if kept:
        assert xml.split("<w:body>")[1].startswith(empty()) and xml.split(SECT)[0].endswith(empty())
