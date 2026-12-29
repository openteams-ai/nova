"""The dms module's Word writer (lib/word_write.py): markdown into a .docx in the house style, read back by
nova/filetext.py; the note at its start rewritten alone; a section written right after the note. One test asks a real
Collabora (NOVA_TEST_COLLABORA_URL) and is skipped without one."""

import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from nova import filetext
from nova import pack as packmod

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def ww():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib.word_write


def part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode("utf-8")


MD = """# Review of the month

Intro with **bold**, *italic*, `co\\*de`, a [site](https://example.com/a?b=1&c=2), [[DOC-12]] and [[JOB-3|the proposal]].
A second line joins the first.

## Topics

| Topic | Fit | Reason |
|---|---|---|
| N26-1 | strong | We did **this** before, see [[DOC-1]] |
| N26-2 | weak | a \\| pipe |

- one
- two
  - two a
- three

1. first
2. second

#### Level four

[bad](javascript:void) stays words.
"""


def link(key):
    return f"https://nova.test/records/Document/{key.lower()}" if key.startswith("DOC") else None


def test_markdown_becomes_a_word_file_that_reads_back(ww):
    data = ww.document(MD, title="Review", note=["Drafted by the analyst agent.", "No person has checked it."], link=link)
    assert data == ww.document(MD, title="Review", note=["Drafted by the analyst agent.", "No person has checked it."],
                               link=link)  # the same markdown, the same bytes
    marks = []
    text = filetext.text_of(data, "review.docx")
    filetext._docx_text(filetext.ET.fromstring(part(data, "word/document.xml")), marks)
    assert text.startswith("Drafted by the analyst agent.\nNo person has checked it.\nReview of the month\n")
    assert "Intro with bold, italic, co\\*de, a site, DOC-12 and the proposal. A second line joins the first." in text
    for cell in ("Topic", "N26-1", "We did this before, see DOC-1", "a | pipe", "two a", "first", "bad stays words."):
        assert cell in text.split("\n"), cell
    levels = {t: lv for lv, t in marks if lv}
    assert levels == {"Review of the month": 1, "Topics": 2, "Level four": 4}
    doc = part(data, "word/document.xml")
    rels = part(data, "word/_rels/document.xml.rels")
    # links: the site and the two DOC keys are hyperlinks; JOB-3 (no address) and javascript: are words only
    targets = re.findall(r'Target="([^"]*)" TargetMode="External"', rels)
    assert targets == ["https://example.com/a?b=1&amp;c=2", "https://nova.test/records/Document/doc-12",
                       "https://nova.test/records/Document/doc-1"]
    assert doc.count("<w:hyperlink ") == 3 and "javascript" not in doc + rels
    # the note is a block control tagged nova_note, first in the body
    assert re.search(r'<w:body><w:sdt><w:sdtPr><w:alias w:val="Nova note"/><w:tag w:val="nova_note"/>', doc)
    assert ww.note_text(data) == "Drafted by the analyst agent.\nNo person has checked it."
    # lists: bullets share one numbering, each numbered list its own, nested items one level in
    assert doc.count('<w:ilvl w:val="1"/>') == 1
    numbering = part(data, "word/numbering.xml")
    assert numbering.count("<w:abstractNum ") == 2 and numbering.count("<w:num ") == 2
    assert "<w:tblHeader/>" in doc and 'w:fill="DCE3EC"' in doc
    assert "<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument." \
           "wordprocessingml.document.main+xml\"/>" in part(data, "[Content_Types].xml")


def test_the_note_is_rewritten_alone(ww):
    data = ww.document(MD, note=["Drafted by the analyst agent."], link=link)
    kept = ww.put_note(data, ["Kept by Priya Shah on 2026-12-10.", "Second line."])
    assert ww.note_text(kept) == "Kept by Priya Shah on 2026-12-10.\nSecond line."
    before, after = part(data, "word/document.xml"), part(kept, "word/document.xml")
    cut = before.index("</w:sdtContent>")
    assert after[after.index("</w:sdtContent>"):] == before[cut:]  # everything after the note, byte for byte
    for name in ("word/styles.xml", "word/numbering.xml", "word/_rels/document.xml.rels"):
        assert part(kept, name) == part(data, name)
    # a file with no note gets one first
    bare = ww.document("Just words.")
    noted = ww.put_note(bare, ["A note."])
    assert filetext.text_of(noted, "x.docx") == "A note.\nJust words."


def test_a_section_goes_right_after_the_note_and_the_rest_stays(ww):
    data = ww.document(MD, note=["Kept by Priya."], link=link)
    out = ww.insert_after_note(data, "# Monthly summary\n\nThree topics, see [[DOC-12]].\n\n1. a\n2. b\n\n- c",
                               link=link)
    text = filetext.text_of(out, "x.docx")
    assert text.startswith("Kept by Priya.\nMonthly summary\nThree topics, see DOC-12.\na\nb\nc\nReview of the month\n")
    assert text.endswith(filetext.text_of(data, "x.docx").split("Kept by Priya.\n", 1)[1])
    numbering = part(out, "word/numbering.xml")
    ids = re.findall(r'<w:num w:numId="(\d+)"', numbering)
    assert len(ids) == len(set(ids)) == 4
    abstracts = re.findall(r'<w:abstractNum w:abstractNumId="(\d+)"', numbering)
    assert abstracts == ["0", "1", "2", "3"]
    assert numbering.index("<w:abstractNum w:abstractNumId=\"3\"") < numbering.index("<w:num ")  # abstracts first
    rel_ids = re.findall(r'Id="([^"]*)"', part(out, "word/_rels/document.xml.rels"))
    assert len(rel_ids) == len(set(rel_ids))
    # into a file with no numbering, no styles of ours and no note: the parts are added, the section goes first
    bare = ww.document("Words.")
    z = zipfile.ZipFile(io.BytesIO(bare))
    stripped = io.BytesIO()
    with zipfile.ZipFile(stripped, "w") as dst:
        for info in z.infolist():
            if info.filename == "word/numbering.xml":
                continue
            raw = z.read(info)
            if info.filename == "word/styles.xml":
                raw = re.sub(rb'<w:style w:type="paragraph" w:customStyle="1" w:styleId="NovaNote">.*?</w:style>', b"", raw)
            if info.filename == "word/_rels/document.xml.rels":
                raw = re.sub(rb'<Relationship Id="rIdNumbering"[^>]*/>', b"", raw)
            if info.filename == "[Content_Types].xml":
                raw = re.sub(rb'<Override PartName="/word/numbering.xml"[^>]*/>', b"", raw)
            dst.writestr(info, raw)
    out = ww.insert_after_note(stripped.getvalue(), "- x\n- y")
    assert filetext.text_of(out, "x.docx") == "x\ny\nWords."
    assert "<w:num " in part(out, "word/numbering.xml")
    assert 'Target="numbering.xml"' in part(out, "word/_rels/document.xml.rels")
    assert 'PartName="/word/numbering.xml"' in part(out, "[Content_Types].xml")


def test_the_note_is_found_as_collabora_writes_it(ww):
    """Collabora keeps the tag on a control inside the note's first paragraph and writes the other paragraphs after
    it, in the Nova Note style. A paragraph a person typed above the note is left where it is."""
    data = ww.document("Body words.", note=["First line.", "Second line."])
    doc = part(data, "word/document.xml")
    sdt = re.search(r"<w:sdt>.*?</w:sdt>", doc).group(0)
    shaped = ('<w:p><w:pPr><w:pStyle w:val="NovaNote"/></w:pPr><w:sdt><w:sdtPr><w:alias w:val="Nova note"/>'
              '<w:tag w:val="nova_note"/><w:id w:val="1"/><w:text/></w:sdtPr><w:sdtContent><w:r><w:t>First line.</w:t>'
              '</w:r></w:sdtContent></w:sdt></w:p><w:p><w:pPr><w:pStyle w:val="NovaNote"/></w:pPr><w:r>'
              '<w:t>Second line.</w:t></w:r></w:p>')
    typed = "<w:p><w:r><w:t>Typed above.</w:t></w:r></w:p>"
    z = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in z.infolist():
            raw = z.read(info)
            if info.filename == "word/document.xml":
                raw = doc.replace(sdt, typed + shaped).encode()
            dst.writestr(info, raw)
    edited = out.getvalue()
    assert ww.note_text(edited) == "First line.\nSecond line."
    kept = ww.put_note(edited, ["Kept."])
    assert filetext.text_of(kept, "x.docx") == "Typed above.\nKept.\nBody words."
    summed = ww.insert_after_note(kept, "# Summary")
    assert filetext.text_of(summed, "x.docx") == "Typed above.\nKept.\nSummary\nBody words."


def test_a_file_that_is_not_a_word_document_is_refused_in_words(ww):
    error = ww._flip().OfficeError
    with pytest.raises(error, match="not an Office file"):
        ww.put_note(b"plain words", ["x"])
    sheet = io.BytesIO()
    with zipfile.ZipFile(sheet, "w") as z:
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships"><Relationship Id="r" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", "<workbook/>")
    with pytest.raises(error, match="not a Word document"):
        ww.insert_after_note(sheet.getvalue(), "x")


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_the_note_survives_a_round_trip_through_collabora(ww):
    from dmslib import collabora
    data = ww.document(MD, note=["Drafted by the analyst agent.", "No person has checked it."], link=link)
    back = collabora.convert(data, "docx", "docx", url=REAL, timeout=120)
    assert back, "Collabora did not convert the file"
    assert ww.note_text(back) == "Drafted by the analyst agent.\nNo person has checked it."
    kept = ww.put_note(back, ["Kept by Priya."])
    summed = ww.insert_after_note(kept, "# Monthly summary\n\nWords.")
    again = collabora.convert(summed, "docx", "docx", url=REAL, timeout=120)
    assert again and ww.note_text(again) == "Kept by Priya."
    text = filetext.text_of(again, "x.docx")
    assert text.startswith("Kept by Priya.\nMonthly summary\nWords.\nReview of the month\n")


def test_a_body_is_written_into_a_place_of_a_template_and_the_rest_of_the_file_stays(ww):
    """fill_place: headings, a list and a table in a field on a line of its own; its guidance goes, the field stays, a file with no such place is refused."""
    from test_dms_templates import docx, para, sdt, sdt_block
    data = docx(para("Brief"), para("Name: ", sdt(1, "name", "Name")), sdt_block(2, "body", "Body", "Write the body here"), para("Signed"))
    made = ww.fill_place(data, "body", "Intro.\n\n## Why\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |", link=link)
    xml = part(made, "word/document.xml")
    assert "Write the body here" not in xml and "<w:showingPlcHdr" not in xml.split('w:val="body"')[1].split("</w:sdtPr>")[0]
    assert '<w:tag w:val="body"/>' in xml and "<w:tbl>" in xml and 'w:val="Heading2"' in xml and "Signed" in xml
    assert "Name: " in xml and 'w:val="name"' in xml                                        # the other field is as it was
    text = filetext.text_of(made, "x.docx", ww.DOCX)
    assert "Intro." in text and "Why" in text and "one" in text and "Signed" in text
    assert "Heading2" in part(made, "word/styles.xml")                                      # a style the file lacked is added
    with pytest.raises(Exception, match="no place named"):
        ww.fill_place(data, "missing", "x")
    with pytest.raises(Exception, match="cannot hold"):
        ww.fill_place(data, "name", "x\n\n| A |\n|---|\n| 1 |")                              # an inline field shares its line


def test_each_requires_input_in_a_body_is_a_red_run_of_its_own_in_the_word_file(ww):
    """A body (the application text the analyst agent wrote, in a place of the template or alone) that says {REQUIRES INPUT} for
    what nobody could establish has it in a red run of its own, in a paragraph, a list item, a table cell and a bold word; the
    words round it stay uncoloured, and no other run is red."""
    from test_dms_templates import docx, para, sdt_block
    md = ("The award number is {REQUIRES INPUT} and the start {REQUIRES INPUT}.\n\n- staff: {REQUIRES INPUT}\n\n"
          "| Item | Cost |\n|---|---|\n| Travel | {REQUIRES INPUT} |\n\n**Lead: {REQUIRES INPUT}**")
    red = '<w:color w:val="FF0000"/>'

    def reds(xml):
        return re.findall(r"<w:r>(<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)?<w:t[^>]*>([^<]*)</w:t></w:r>", xml)

    for xml in (part(ww.document(md, title="T"), "word/document.xml"),
                part(ww.fill_place(docx(para("Brief"), sdt_block(2, "body", "Body", "Write here")), "body", md), "word/document.xml")):
        marked = [(rpr, text) for rpr, text in reds(xml) if "{REQUIRES INPUT}" in text]
        assert len(marked) == 5 and all(text == "{REQUIRES INPUT}" and red in rpr for rpr, text in marked), marked
        assert [t for rpr, t in reds(xml) if red in rpr] == ["{REQUIRES INPUT}"] * 5     # nothing else is red
        assert any(t == "The award number is " and red not in rpr for rpr, t in reds(xml))
        assert "<w:b/><w:bCs/>" in next(rpr for rpr, t in marked[4:])                      # the bold one stays bold
    assert "[to be confirmed]" not in md and ww.MARK == "{REQUIRES INPUT}"


# ------------------------------------------------------------------------------------------------------ fields, filled
def _wc():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib.word_controls


def _sdt(props: str, inside: str) -> str:
    return f'<w:sdt><w:sdtPr><w:tag w:val="t"/>{props}<w:showingPlcHdr/></w:sdtPr><w:sdtContent>{inside}</w:sdtContent></w:sdt>'


def test_a_date_field_given_a_date_holds_the_date_itself_too():
    wc = _wc()
    run = '<w:r><w:rPr><w:rStyle w:val="PlaceholderText"/></w:rPr><w:t>Click for a date</w:t></w:r>'
    for props in ('<w:date><w:dateFormat w:val="yyyy-MM-dd"/></w:date>', '<w:date w:fullDate="2025-01-01T00:00:00Z"><w:lid w:val="en"/></w:date>'):
        xml = f"<w:p>{_sdt(props, run)}</w:p>"
        out = wc.set_text(xml, wc.scan(xml)[0], "2026-12-31")
        assert out.count('w:fullDate="2026-12-31T00:00:00Z"') == 1 and "2025" not in out
        assert ">2026-12-31</w:t>" in out and "PlaceholderText" not in out and "showingPlcHdr" not in out


def test_a_field_of_paragraphs_holds_one_for_each_line_and_a_plain_text_one_keeps_its_one():
    wc = _wc()
    held = '<w:p><w:pPr><w:jc w:val="both"/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>Words go here</w:t></w:r></w:p>'
    rich = _sdt("", held)
    out = wc.set_text(rich, wc.scan(rich)[0], "First\nSecond")
    assert out.count("<w:p>") == 2 and out.count('<w:jc w:val="both"/>') == 2 and out.count("<w:b/>") == 2
    assert "First</w:t>" in out and "Second</w:t>" in out and "Words go here" not in out
    plain = _sdt("<w:text/>", held)
    one = wc.set_text(plain, wc.scan(plain)[0], "First\nSecond")
    assert one.count("<w:p>") == 1 and "<w:br/>" in one


def test_a_plain_text_field_alone_on_its_line_takes_blocks_as_a_rich_text_field_again():
    wc = _wc()
    field = _sdt("<w:text/>", "<w:r><w:t>Words go here</w:t></w:r>")
    block = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    xml = f'<w:body><w:p><w:pPr><w:jc w:val="both"/></w:pPr>{field}</w:p></w:body>'
    out = wc.put_block(xml, wc.scan(xml)[0], block)
    assert out.startswith("<w:body><w:sdt>") and out.endswith("</w:sdt></w:body>") and block in out
    assert "<w:text/>" not in out and "showingPlcHdr" not in out and 'w:val="t"' in out
    shared = f"<w:body><w:p><w:r><w:t>Before </w:t></w:r>{field}</w:p></w:body>"
    assert wc.put_block(shared, wc.scan(shared)[0], block) is None


def test_the_note_is_found_past_another_field_and_a_field_s_words_leave_its_look_out(ww):
    """A note after a filled field of the body is still the note; and the words around a field (``filetext.docx_controls``)
    are the text alone, each field written as its tag."""
    data = ww.document("Body words.", note=["First line."])
    doc = part(data, "word/document.xml")
    other = ('<w:p><w:pPr><w:jc w:val="both"/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Theme: </w:t></w:r>'
             '<w:sdt><w:sdtPr><w:tag w:val="theme"/><w:text/></w:sdtPr><w:sdtContent><w:r><w:t>Harbour</w:t></w:r>'
             '</w:sdtContent></w:sdt></w:p>')
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            raw = src.read(info)
            dst.writestr(info, doc.replace("<w:body>", "<w:body>" + other, 1).encode() if info.filename == "word/document.xml" else raw)
    edited = out.getvalue()
    assert ww.note_text(edited) == "First line."
    field = next(f for f in filetext.docx_controls(edited) if f["tag"] == "theme")
    assert field["around"] == "Theme: [theme]"
