"""Excel and PowerPoint files read as text: built here from hand-written XML, no outside library or real document."""
import io
import zipfile

from nova import filetext, sources
from pdfs import make_pdf

S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def zipped(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


CT = "application/vnd.openxmlformats-officedocument."


def package(files: dict, main: str, parts: dict) -> bytes:
    """The files with what a real Office program needs to open them: a content-types list and the package's root
    relationship (``main``: the main part; ``parts``: folder -> content type of the parts in it)."""
    overrides = {"/" + main: CT + ("spreadsheetml.sheet.main+xml" if main.startswith("xl/") else
                                   "presentationml.presentation.main+xml")}
    for name in files:
        for folder, ctype in parts.items():
            if name.startswith(folder) and name.endswith(".xml"):
                overrides["/" + name] = CT + ctype
    ct = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          + "".join(f'<Override PartName="{k}" ContentType="{v}"/>' for k, v in overrides.items()) + "</Types>")
    root = rels({"rId1": main}, "officeDocument")
    return zipped({"[Content_Types].xml": ct, "_rels/.rels": root, **files})


def rels(items: dict, kind: str = "worksheet") -> str:
    return (f'<Relationships xmlns="{REL}">' + "".join(
        f'<Relationship Id="{i}" Type="{R}/{kind}" Target="{t}"/>' for i, t in items.items()) + "</Relationships>")


def sheet(rows: str) -> str:
    return f'<worksheet xmlns="{S}"><sheetData>{rows}</sheetData></worksheet>'


def workbook(sheets: list, sheet_rels: dict, extra: dict | None = None) -> bytes:
    names = "".join(f'<sheet name="{n}" sheetId="{i}" r:id="{r}"{st}/>' for i, (n, r, st) in enumerate(sheets, 1))
    files = {
        "xl/workbook.xml": f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>{names}</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": rels({k: v[0] for k, v in sheet_rels.items()}),
    }
    files.update({"xl/" + v[0]: v[1] for v in sheet_rels.values()})
    files.update(extra or {})
    if "xl/sharedStrings.xml" in files:  # related, as a real workbook relates it
        files["xl/_rels/workbook.xml.rels"] = files["xl/_rels/workbook.xml.rels"].replace(
            "</Relationships>", f'<Relationship Id="rIdS" Type="{R}/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
    return package(files, "xl/workbook.xml", {"xl/worksheets/": "spreadsheetml.worksheet+xml",
                                              "xl/sharedStrings": "spreadsheetml.sharedStrings+xml"})


def small_xlsx() -> bytes:
    shared = (f'<sst xmlns="{S}"><si><t>Item</t></si><si><r><t>Total </t></r><r><t>cost</t></r></si>'
              '<si><t>Paint</t><rPh><t>ignored</t></rPh></si></sst>')
    # sheets are listed in the workbook as Budget then Notes, while their files are named the other way round
    budget = sheet(
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>12.5</v></c></row>'
        '<row r="3"><c r="A3" t="inlineStr"><is><t>Brushes</t></is></c><c r="D3"><v>4</v></c></row>'
        '<row r="4"><c r="A4"/></row>'
        '<row r="5"><c r="A5" t="b"><v>1</v></c><c r="B5"><f>SUM(B2:B3)</f><v>16.5</v></c>'
        '<c r="C5" t="str"><f>"x"&amp;"y"</f><v>xy</v></c></row>')
    notes = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>Second sheet</t></is></c></row>')
    return workbook([("Budget", "rId2", ""), ("Notes", "rId1", ""), ("Old", "rId3", ' state="hidden"')],
                    {"rId1": ("worksheets/sheet1.xml", notes), "rId2": ("worksheets/sheet2.xml", budget),
                     "rId3": ("worksheets/sheet3.xml", sheet('<row><c t="inlineStr"><is><t>secret</t></is></c></row>'))},
                    {"xl/sharedStrings.xml": shared})


def test_xlsx_cells_sheets_and_cached_values():
    text = filetext.text_of(small_xlsx(), "budget.xlsx")
    assert text == "\n".join([
        "Budget", "   | A | B | C | D", "1 | Item | Total cost", "2 | Paint | 12.5", "3 | Brushes |  |  | 4",
        "5 | TRUE | 16.5 | xy", "Notes", "   | A", "1 | Second sheet"])
    assert "SUM" not in text and "ignored" not in text and "secret" not in text  # no formula, guide or hidden sheet
    assert filetext.text_of(small_xlsx(), "x.bin", XLSX_TYPE) == text  # by content type
    assert filetext.text_of(small_xlsx(), "x.xlsm") == text


def dated_xlsx(book: str = "") -> bytes:
    """One row for each style: the number of a day (or a time) in the style, and what the style is."""
    own = {164: "[$-409]mmm d, yyyy;@", 165: '"day" 0.00', 166: "[h]:mm", 167: "[Red]0.0", 168: "General", 169: "yyyy\\-mm\\-dd hh:mm"}
    styles = [0, 14, 164, 165, 166, 167, 168, 169, 22, 20]
    css = (f'<styleSheet xmlns="{S}"><numFmts>' + "".join(f'<numFmt numFmtId="{k}" formatCode="{v.replace(chr(34), "&quot;")}"/>' for k, v in own.items())
           + '</numFmts><cellXfs>' + "".join(f'<xf numFmtId="{n}"/>' for n in styles) + "</cellXfs></styleSheet>")
    rows = "".join(f'<row r="{i + 1}"><c r="A{i + 1}" s="{i}"><v>46211.75</v></c></row>' for i in range(len(styles)))
    rows += '<row r="11"><c r="A11" s="1"><v>46211</v></c><c r="B11" s="1"><v>-3</v></c><c r="C11" s="1" t="str"><v>soon</v></c></row>'
    data = workbook([("Dates", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", sheet(rows))}, {"xl/styles.xml": css})
    if not book:
        return data
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        files = {n: zf.read(n).decode() for n in zf.namelist()}
    files["xl/workbook.xml"] = files["xl/workbook.xml"].replace("<sheets>", book + "<sheets>")
    return zipped(files)


def test_xlsx_a_number_shown_as_a_date_is_read_as_that_date():
    lines = filetext.text_of(dated_xlsx(), "dates.xlsx").splitlines()[2:]
    day, number = "2026-07-08 18:00", "46211.75"
    assert [x.split(" | ")[1] for x in lines[:10]] == [number, day, day, number, number, number, number, day, day, number]
    assert lines[10] == "11 | 2026-07-08 | -3 | soon"      # a whole day has no time; what is no day stays as it is
    old = filetext.text_of(dated_xlsx('<workbookPr date1904="1"/>'), "dates.xlsx").splitlines()
    assert old[-1].startswith("11 | 2030-07-09 |")          # a workbook that counts its days from 1904


def test_xlsx_blocks_split_on_sheets():
    got = filetext.blocks_of(small_xlsx(), "budget.xlsx")
    assert [(b["level"], b["text"]) for b in got["blocks"] if b["level"]] == [(1, "Budget"), (1, "Notes")]
    assert got["cut"] is False and got["pages"] is None
    ps = sources.passages(got["blocks"])
    assert ps and "Budget" in ps[0]["text"] and ps[0]["heads"] == "Budget"


def test_xlsx_row_and_character_caps(monkeypatch):
    rows = "".join(f'<row r="{i}"><c r="A{i}"><v>{i}</v></c></row>' for i in range(1, 8))
    data = workbook([("Big", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", sheet(rows))})
    monkeypatch.setattr(filetext, "MAX_SHEET_ROWS", 3)
    text = filetext.text_of(data, "big.xlsx")
    assert text == "Big\n   | A\n1 | 1\n2 | 2\n3 | 3\n(sheet cut at 3 rows)"
    assert filetext.blocks_of(data, "big.xlsx")["cut"] is True
    monkeypatch.setattr(filetext, "MAX_SHEET_ROWS", 5000)
    monkeypatch.setattr(filetext, "MAX_OFFICE_CHARS", 30)
    text = filetext.text_of(data, "big.xlsx")
    assert text.startswith("Big\n   | A\n1 | 1\n2 | 2") and "7 | 7" not in text.split("\n(cut")[0] and "(cut at 30 characters)" in text
    monkeypatch.setattr(filetext, "MAX_SHEETS", 1)
    two = workbook([("One", "rId1", ""), ("Two", "rId2", "")],
                   {"rId1": ("worksheets/a.xml", sheet('<row><c t="inlineStr"><is><t>a</t></is></c></row>')),
                    "rId2": ("worksheets/b.xml", sheet('<row><c t="inlineStr"><is><t>b</t></is></c></row>'))})
    monkeypatch.setattr(filetext, "MAX_OFFICE_CHARS", 1_000_000)
    assert filetext.text_of(two, "t.xlsx") == "One\n   | A\n1 | a\n(workbook cut at 1 sheets)"


def test_xlsx_wide_cell_is_left_out(monkeypatch):
    data = workbook([("W", "rId1", "")], {"rId1": ("worksheets/s.xml", sheet(
        '<row><c r="A1" t="inlineStr"><is><t>a</t></is></c><c r="XFD1" t="inlineStr"><is><t>far</t></is></c></row>'))})
    assert filetext.text_of(data, "w.xlsx") == "W\n   | A\n1 | a"


def _cells(*cells: tuple[str, str]) -> str:
    return "".join(f'<c r="{r}" t="inlineStr"><is><t>{t}</t></is></c>' for r, t in cells)


def test_xlsx_rows_carry_their_own_numbers_past_skipped_rows():
    rows = (f'<row r="1">{_cells(("A1", "Rate"))}</row><row r="2"><c r="A2"/></row>'
            f'<row r="4">{_cells(("A4", "Fee"), ("B4", "9"))}</row>'
            f'<row>{_cells(("A5", "after a row with no number"))}</row>')
    data = workbook([("S", "rId1", "")], {"rId1": ("worksheets/s.xml", sheet(rows))})
    assert filetext.text_of(data, "s.xlsx") == "\n".join([
        "S", "   | A | B", "1 | Rate", "4 | Fee | 9", "5 | after a row with no number"])


def test_xlsx_columns_past_z_and_a_sparse_row_starting_in_column_c():
    rows = (f'<row r="3">{_cells(("C3", "late"))}</row>'
            f'<row r="7">{_cells(("Z7", "z"), ("AA7", "aa"), ("AB7", "ab"))}</row>')
    data = workbook([("S", "rId1", "")], {"rId1": ("worksheets/s.xml", sheet(rows))})
    lines = filetext.text_of(data, "s.xlsx").split("\n")
    assert lines[1] == "   | " + " | ".join(["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P",
                                             "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "AA", "AB"])
    assert lines[2] == "3 |  |  | late" and lines[3] == "7 | " + " | ".join([""] * 25 + ["z", "aa", "ab"])


def test_xlsx_hidden_sheet_stays_out_and_has_no_letters():
    text = filetext.text_of(small_xlsx(), "budget.xlsx")
    assert "secret" not in text and text.count("   | A") == 2  # Budget and Notes only


XFRM = '<p:spPr><a:xfrm><a:off x="500000" y="500000"/><a:ext cx="6000000" cy="1000000"/></a:xfrm></p:spPr>'


def slide(title: str | None, body: list, table: list | None = None) -> str:
    sp = ""
    if title is not None:
        sp += (f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="T"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>{XFRM}'
               f'<p:txBody><a:p><a:r><a:t>{title}</a:t></a:r></a:p></p:txBody></p:sp>')
    paras = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in body)
    sp += (f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="B"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
           f'{XFRM}<p:txBody>{paras}</p:txBody></p:sp>')
    if table:
        trs = "".join("<a:tr>" + "".join(f"<a:tc><a:txBody><a:p><a:r><a:t>{c}</a:t></a:r></a:p></a:txBody></a:tc>"
                                         for c in row) + "</a:tr>" for row in table)
        sp += (f'<p:graphicFrame><p:nvGraphicFramePr/><a:graphic><a:graphicData><a:tbl>{trs}</a:tbl>'
               f'</a:graphicData></a:graphic></p:graphicFrame>')
    return (f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>{sp}</p:spTree></p:cSld></p:sld>')


def notes_page(text: str) -> str:
    return (f'<p:notes xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="img"/><p:cNvSpPr/><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="n"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            f'<p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="4" name="num"/><p:cNvSpPr/><p:nvPr><p:ph type="sldNum"/></p:nvPr></p:nvSpPr>'
            f'<p:txBody><a:p><a:r><a:t>7</a:t></a:r></a:p></p:txBody></p:sp>'
            f'</p:spTree></p:cSld></p:notes>')


def deck(order: list, slides: dict, notes: dict | None = None) -> bytes:
    """``order``: slide file names in presentation order; ``slides``: file name to XML; ``notes``: file name to notes."""
    ids = "".join(f'<p:sldId id="{256 + i}" r:id="rId{i + 10}"/>' for i in range(len(order)))
    files = {
        "ppt/presentation.xml": f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": rels({f"rId{i + 10}": f"slides/{n}" for i, n in enumerate(order)}, "slide"),
    }
    for name, xml in slides.items():
        files["ppt/slides/" + name] = xml
    for name, text in (notes or {}).items():
        files[f"ppt/notesSlides/notes_{name}"] = notes_page(text)
        files[f"ppt/slides/_rels/{name}.rels"] = rels({"rId1": f"../notesSlides/notes_{name}"}, "notesSlide")
    return package(files, "ppt/presentation.xml", {"ppt/slides/": "presentationml.slide+xml",
                                                   "ppt/notesSlides/": "presentationml.notesSlide+xml"})


def test_pptx_in_presentation_order_with_title_table_and_notes():
    data = deck(["slide3.xml", "slide1.xml", "slide2.xml"],
                {"slide1.xml": slide("Pricing", ["Two plans", "Cheap and dear"], table=[["Plan", "Cost"], ["Basic", "5"]]),
                 "slide2.xml": slide(None, ["Closing words"]),
                 "slide3.xml": slide("Welcome", ["Hello everyone"])},
                notes={"slide1.xml": "Mention the discount"})
    text = filetext.text_of(data, "deck.pptx")
    assert text == "\n".join([
        "Slide 1: Welcome", "Hello everyone",
        "Slide 2: Pricing", "Two plans", "Cheap and dear", "Plan | Cost", "Basic | 5", "Notes", "Mention the discount",
        "Slide 3", "Closing words"])
    assert "7" not in text.split()  # the notes page's number is not its text
    assert filetext.text_of(data, "x.bin", PPTX_TYPE) == text
    assert filetext.text_of(data, "show.ppsx") == text
    got = filetext.blocks_of(data, "deck.pptx")
    assert [b["text"] for b in got["blocks"] if b["level"] == 1] == ["Slide 1: Welcome", "Slide 2: Pricing", "Slide 3"]
    assert [b["text"] for b in got["blocks"] if b["level"] == 2] == ["Notes"]
    ps = sources.passages(got["blocks"])
    assert ps and ps[0]["heads"].startswith("Slide 1")


def test_pptx_slide_cap(monkeypatch):
    monkeypatch.setattr(filetext, "MAX_SLIDES", 1)
    data = deck(["a.xml", "b.xml"], {"a.xml": slide("One", ["x"]), "b.xml": slide("Two", ["y"])})
    assert filetext.text_of(data, "d.pptx") == "Slide 1: One\nx\n(deck cut at 1 slides)"
    monkeypatch.setattr(filetext, "MAX_SLIDES", 500)
    monkeypatch.setattr(filetext, "MAX_OFFICE_CHARS", 20)
    text = filetext.text_of(data, "d.pptx")
    assert "Slide 2" not in text and "(cut at 20 characters)" in text


def test_broken_and_unreadable_files_have_no_text():
    for name in ("a.xlsx", "a.pptx"):
        assert filetext.text_of(b"PK\x03\x04 not really a zip", name) is None
        assert filetext.blocks_of(b"PK\x03\x04 not really a zip", name) is None
        assert filetext.text_of(b"\xd0\xcf\x11\xe0" + b"0" * 100, name) is None  # an encrypted file is not a zip
        assert filetext.text_of(zipped({"readme.txt": "x"}), name) is None  # a zip that is not a workbook or deck
    assert filetext.text_of(zipped({"xl/workbook.xml": "<workbook"}), "a.xlsx") is None  # broken XML
    empty = workbook([("E", "rId1", "")], {"rId1": ("worksheets/s.xml", sheet(""))})
    assert filetext.text_of(empty, "e.xlsx") is None and filetext.blocks_of(empty, "e.xlsx") is None


def test_oversized_and_doctype_parts_are_refused(monkeypatch):
    monkeypatch.setattr(filetext, "MAX_XML", 200)
    assert filetext.text_of(small_xlsx(), "budget.xlsx") is None  # the workbook's XML is over the limit
    monkeypatch.undo()
    assert filetext.text_of(zipped({"xl/workbook.xml": f'<!DOCTYPE x><workbook xmlns="{S}"/>'}), "a.xlsx") is None


def test_text_of_cuts_at_max_chars_and_by_default_as_before():
    data = ("x" * (filetext.MAX_TEXT + 10)).encode()
    note = "\n[the rest of the file is not shown]"
    assert filetext.text_of(data, "a.txt") == "x" * filetext.MAX_TEXT + note
    assert filetext.text_of(data, "a.txt", max_chars=5) == "xxxxx" + note
    assert filetext.text_of(data, "a.txt", max_chars=None) == data.decode()


def test_text_of_reads_more_pdf_pages_and_marks_them_only_when_asked():
    last = filetext.MAX_PAGES + 2
    data = make_pdf([[]] + [[f"page {n} words"] for n in range(2, last + 1)])  # the first page is blank
    assert f"page {last} words" not in filetext.text_of(data, "a.pdf")
    assert "\f" not in filetext.text_of(data, "a.pdf")
    paged = filetext.text_of(data, "a.pdf", max_pages=None, page_breaks=True).split("\f")
    assert len(paged) == last and paged[0].strip() == "" and paged[-1].strip() == f"page {last} words"
