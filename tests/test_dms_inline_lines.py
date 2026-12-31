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
from test_dms_templates import docx, document_xml, fake, para, sdt, sdt_block  # noqa: F401 - fake is a fixture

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
    data = docx(alone(1, "owner", "text"), f"<w:p>{BULLET}<w:r><w:t>Lead: </w:t></w:r>{sdt(2, 'lead', 'lead', 'rich')}</w:p>")
    out = lib.templates.fill_template(data, "docx", {"owner": "**A**\nB", "lead": "C\nD"}, bold=bold)
    assert bullets(document_xml(out)) == ["A/B" if bold else "**A**/B", "Lead: C/D"]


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
