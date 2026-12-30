"""Excel templates in document control: the fill-in names of a workbook (``fill_*``) are read, checked on upload and filled
with the standard library alone (``modules/dms/lib/xlsx_fill.py``, ``template_check.py``). The workbooks here are built in
the tests, from nothing, with invented words."""
import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from dmslib import collabora as cool, docfill
from nova import pack as packmod
from nova.integrations import convert

ROOT = Path(__file__).resolve().parents[1]
X = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS = ('xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac" mc:Ignorable="x14ac"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
CT_TEMPLATE = "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"
STRINGS = ["Engagement inputs", "Client", "Rate", "Start", "Total", "Labor", "Task", "Hours", "Day", "Notes"]


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


def s(i: str, ref: str, style: int = 0) -> str:
    return f'<c r="{ref}" t="s"{f" s={chr(34)}{style}{chr(34)}" if style else ""}><v>{STRINGS.index(i)}</v></c>'


def num(ref: str, v, style: int = 0) -> str:
    return f'<c r="{ref}"{f" s={chr(34)}{style}{chr(34)}" if style else ""}><v>{v}</v></c>'


def blank(ref: str, style: int = 0) -> str:
    return f'<c r="{ref}"{f" s={chr(34)}{style}{chr(34)}" if style else ""}/>'


def sheet(rows: dict, extra: str = "", head: str = "", cols: str = "") -> str:
    data = "".join(f'<row r="{r}" x14ac:dyDescent="0.25">{"".join(cells)}</row>' for r, cells in sorted(rows.items()))
    return (X + f'<worksheet {NS}><dimension ref="A1:D14"/>{head}{cols}<sheetData>{data}</sheetData>{extra}'
            '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/></worksheet>')


STYLES = (X + f'<styleSheet {NS}><numFmts count="1"><numFmt numFmtId="164" formatCode="d\\-mmm\\-yy"/></numFmts>'
          '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill '
          'patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/>'
          '</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'       # 1 a date
          '<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'        # 2 0.00
          '<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'       # 3 text
          '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyProtection="1"><protection locked="0"/></xf>'  # 4
          '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'      # 5 d-mmm-yy
          '</cellXfs></styleSheet>')

DV = ('<dataValidations count="1"><dataValidation type="decimal" allowBlank="1" showInputMessage="1" promptTitle="Rate" '
      'prompt="The hourly rate in dollars, numbers only." sqref="B3"><formula1>0</formula1></dataValidation></dataValidations>')


def book(names: list | None = None, *, template: bool = False, inputs: dict | None = None, labor: dict | None = None,
         merges: tuple = (), protect: bool = False, date1904: bool = False, extra_parts: dict | None = None,
         extra_types: str = "", calc_chain: bool = True, workbook_extra: str = "", ct_main: str | None = None) -> bytes:
    """A workbook: ``Inputs`` (a client, a rate, a start date, a total that is a formula with a cached value) and ``Labor``
    (a table of ten rows). ``names``: ``(name, reference[, local sheet id])``; the default is the usual fill-in names."""
    names = names if names is not None else [
        ("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3"), ("fill_start", "Inputs!$B$4"),
        ("fill_labor", "Labor!$A$5:$C$14"), ("calc_total", "Inputs!$B$5")]
    rows1 = inputs or {
        1: [s("Engagement inputs", "A1")],
        2: [s("Client", "A2"), blank("B2")],
        3: [s("Rate", "A3"), blank("B3", 2)],
        4: [s("Start", "A4"), blank("B4", 1)],
        5: [s("Total", "A5"), '<c r="B5"><f>B3*2</f><v>999</v></c>'],
    }
    rows2 = labor or {
        3: [s("Labor", "A3")],
        4: [s("Task", "A4"), s("Hours", "B4"), s("Day", "C4")],
        5: [blank("A5"), blank("B5", 2), blank("C5", 1)],  # the table's first row is formatted: that gives each column its kind
        6: [blank("B6", 2)],                      # one cell of the next row made already; the rest are not
        7: [blank("A7"), blank("B7", 2), blank("C7", 1)],
    }
    mc = f'<mergeCells count="{len(merges)}">' + "".join(f'<mergeCell ref="{m}"/>' for m in merges) + "</mergeCells>" if merges else ""
    prot = '<sheetProtection sheet="1" objects="1" scenarios="1"/>' if protect else ""
    dn = "".join(f'<definedName name="{n[0]}"{f" localSheetId={chr(34)}{n[2]}{chr(34)}" if len(n) > 2 else ""}>{n[1]}</definedName>'
                 for n in names)
    wb = (X + f'<workbook {NS}><workbookPr{" date1904=" + chr(34) + "1" + chr(34) if date1904 else ""}/><sheets>'
          '<sheet name="Inputs" sheetId="1" r:id="rId1"/><sheet name="Labor" sheetId="2" r:id="rId2"/></sheets>'
          f'<definedNames>{dn}</definedNames><calcPr calcId="191029"/>{workbook_extra}</workbook>')
    sst = X + f'<sst {NS} count="{len(STRINGS)}" uniqueCount="{len(STRINGS)}">' + "".join(f"<si><t>{t}</t></si>" for t in STRINGS) + "</sst>"
    main_type = ct_main or (CT_TEMPLATE if template else CT_SHEET)
    overrides = {"/xl/workbook.xml": main_type,
                 "/xl/worksheets/sheet1.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
                 "/xl/worksheets/sheet2.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
                 "/xl/styles.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml",
                 "/xl/sharedStrings.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"}
    rels = [("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "worksheet", "worksheets/sheet2.xml"),
            ("rId3", "styles", "styles.xml"), ("rId4", "sharedStrings", "sharedStrings.xml")]
    parts = {"xl/workbook.xml": wb, "xl/worksheets/sheet1.xml": sheet(rows1, DV, prot),
             "xl/worksheets/sheet2.xml": sheet(rows2, mc), "xl/styles.xml": STYLES, "xl/sharedStrings.xml": sst}
    if merges and not protect:
        parts["xl/worksheets/sheet1.xml"] = sheet(rows1, mc + DV)
    if calc_chain:
        parts["xl/calcChain.xml"] = X + f'<calcChain {NS}><c r="B5" i="1"/></calcChain>'
        overrides["/xl/calcChain.xml"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.calcChain+xml"
        rels.append(("rId5", "calcChain", "calcChain.xml"))
    parts.update(extra_parts or {})
    types = "".join(f'<Override PartName="{p}" ContentType="{t}"/>' for p, t in overrides.items()) + extra_types
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", X + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Default Extension="xml" ContentType="application/xml"/>{types}</Types>')
        z.writestr("_rels/.rels", X + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/_rels/workbook.xml.rels", X + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'relationships">' + "".join(f'<Relationship Id="{i}" Type="{REL}/{t}" Target="{tg}"/>' for i, t, tg in rels)
                   + "</Relationships>")
        for name, text in parts.items():
            z.writestr(name, text)
    return b.getvalue()


def part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def cell(data: bytes, sheet_part: str, ref: str) -> str:
    m = re.search(rf'<c r="{ref}"[^>]*?(?:/>|>.*?</c>)', part(data, sheet_part), re.S)
    return m.group(0) if m else ""


S1, S2 = "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"


def problems(lib, data: bytes, ext: str = "xltx") -> list[str]:
    return lib.template_check.file_problems(data, ext)


# ------------------------------------------------------------------------------------------------------ reading
def test_the_fill_names_are_read_with_their_kind_guidance_labels_and_table_columns(lib):
    got = lib.xlsx_fill.read_fields(book(template=True))
    by = {f["alias"]: f for f in got["fields"]}
    assert list(by) == ["client", "rate", "start", "labor"]  # calc_total is not a fill name
    assert (by["client"]["name"], by["client"]["sheet"], by["client"]["cells"], by["client"]["kind"]) == (
        "fill_client", "Inputs", "Inputs!B2", "text")
    assert by["client"]["labels"] == {"left": "Client"} and by["labor"]["labels"] == {"above": "Task"}
    assert by["rate"]["labels"] == {"left": "Rate"} and by["start"]["labels"] == {"left": "Start"}
    assert by["rate"]["kind"] == "number" and by["rate"]["guidance"] == "Rate: The hourly rate in dollars, numbers only."
    assert by["start"]["kind"] == "date" and by["client"]["guidance"] == ""
    labor = by["labor"]
    assert labor["cells"] == "Labor!A5:C14" and labor["rows_max"] == 10
    assert labor["columns"] == [{"header": "Task", "kind": "text"}, {"header": "Hours", "kind": "number"},
                                {"header": "Day", "kind": "date"}]  # the format of the table's first row, per column
    assert got["skipped"] == [] and "Engagement inputs" in got["text"]


def test_a_custom_date_format_is_a_date_and_a_text_format_is_text(lib):
    wb = lib.xlsx_fill.Book(book())
    assert wb.kind_of(5) == ("date", False) and wb.kind_of(3) == ("text", True) and wb.kind_of(0) == ("text", False)
    assert wb.kind_of(1) == ("date", False) and wb.kind_of(2) == ("number", False)


# ------------------------------------------------------------------------------------------------------- filling
def test_the_values_are_written_in_the_cells_own_styles_and_nothing_else_changes(lib):
    src = book(template=True)
    out = lib.xlsx_fill.fill(src, {"client": "Maple Lane Bakery (invented)", "rate": 150.5, "start": "2026-12-31",
                                   "labor": [["Scan the files", 12, "2026-01-05"], ["Name them", "7.5", "2026-01-06"]]})
    assert 't="inlineStr"' in cell(out, S1, "B2") and "Maple Lane Bakery (invented)" in cell(out, S1, "B2")
    assert cell(out, S1, "B3") == '<c r="B3" s="2"><v>150.5</v></c>'  # a number, with the style it had
    assert cell(out, S1, "B4") == '<c r="B4" s="1"><v>46387</v></c>'   # 31 December 2026 as Excel counts it
    assert '<v>12</v>' in cell(out, S2, "B5") and 's="2"' in cell(out, S2, "B5")
    assert "Scan the files" in cell(out, S2, "A5") and "<v>46027</v>" in cell(out, S2, "C5")
    assert "<v>7.5</v>" in cell(out, S2, "B6")  # a number given as text, into a cell that was already there
    z, orig = zipfile.ZipFile(io.BytesIO(out)), zipfile.ZipFile(io.BytesIO(src))
    for name in ("xl/styles.xml", "xl/sharedStrings.xml", "_rels/.rels"):
        assert z.read(name) == orig.read(name)  # parts that are not touched are copied byte for byte
    assert z.namelist()[0] == "[Content_Types].xml"
    assert 'mc:Ignorable="x14ac"' in part(out, S1) and 'x14ac:dyDescent="0.25"' in part(out, S1)  # namespaces as they were
    root = __import__("xml.etree.ElementTree", fromlist=["x"]).fromstring(part(out, S2))  # still well-formed
    assert root is not None


HOURS = {4: [s("Task", "A4"), s("Hours", "B4")], 5: [blank("A5"), blank("B5")], 9: [s("Total", "A9"), '<c r="B9"><f>SUM(B5:B8)</f></c>']}


def hours_book() -> bytes:
    """A workbook whose hours stand in cells of the General format, under a total of them."""
    return book([("fill_labor", "Labor!$A$5:$B$8")], labor=HOURS)


def test_a_number_given_as_text_in_a_general_cell_is_a_number_so_a_total_counts_it(lib):
    out = lib.xlsx_fill.fill(hours_book(), {"labor": [["Scan the files", "40"], ["Name them", "+7.5"], ["Take back", "-2"], ["Check", " 0.25 "]]})
    assert [cell(out, S2, f"B{r}") for r in (5, 6, 7, 8)] == [
        '<c r="B5"><v>40</v></c>', '<c r="B6"><v>7.5</v></c>', '<c r="B7"><v>-2</v></c>', '<c r="B8"><v>0.25</v></c>']   # no text is left for SUM to skip
    assert lib.xlsx_fill.field_words(out)["labor"].startswith("Scan the files | 40 | Name them | 7.5")   # read back as it was given


@pytest.mark.parametrize("words", ["007", "-05", "00.5", "1234567890123456", "0.1234567890123456", "1,200", "$40", "12%", "1e5", "1.2.3", "40 hours", "+", "."])
def test_a_text_that_is_no_plain_number_stays_the_text_it_was_in_a_general_cell(lib, words):
    """A code with a leading zero, a number longer than a spreadsheet keeps, and anything but digits, a sign and one decimal point."""
    got = cell(lib.xlsx_fill.fill(book(), {"client": words}), S1, "B2")
    assert got == f'<c r="B2" t="inlineStr"><is><t xml:space="preserve">{words}</t></is></c>'


def test_the_longest_number_a_spreadsheet_keeps_is_a_number_and_a_cell_of_the_text_format_keeps_every_number_as_text(lib):
    assert cell(lib.xlsx_fill.fill(book(), {"client": "123456789012345"}), S1, "B2") == '<c r="B2"><v>123456789012345</v></c>'
    as_text = book(inputs={2: [s("Client", "A2"), blank("B2", 3)]})
    assert ">40</t>" in cell(lib.xlsx_fill.fill(as_text, {"client": "40"}), S1, "B2")


def test_a_missing_row_and_cell_are_made_in_order_and_the_dimension_grows(lib):
    out = lib.xlsx_fill.fill(book(inputs={1: [s("Engagement inputs", "A1")], 2: [s("Client", "A2")],
                                          3: [s("Rate", "A3")], 4: [s("Start", "A4")]}),
                             {"client": "Maple Lane", "rate": 10, "labor": [["a", 1, "2026-01-01"]] * 10})
    xml = part(out, S1)
    assert re.search(r'<row r="2"[^>]*><c r="A2" t="s"><v>1</v></c><c r="B2" t="inlineStr">', xml)  # B2 made after A2
    refs = re.findall(r'<row r="(\d+)"', part(out, S2))
    assert refs == sorted(refs, key=int) and refs[-1] == "14" and refs.count("5") == 1
    assert re.findall(r'<c r="([A-C])8"', part(out, S2)) == ["A", "B", "C"]
    assert '<dimension ref="A1:D14"/>' in part(out, S2)
    assert "<row r=\"14\"" in part(out, S2)


def test_formula_caches_are_dropped_and_the_workbook_is_told_to_calculate_and_the_chain_goes(lib):
    src = book(template=True)
    out = lib.xlsx_fill.fill(src, {"rate": 10})
    assert cell(out, S1, "B5") == '<c r="B5"><f>B3*2</f></c>'
    assert 'fullCalcOnLoad="1"' in part(out, "xl/workbook.xml") and 'calcId="191029"' in part(out, "xl/workbook.xml")
    z = zipfile.ZipFile(io.BytesIO(out))
    assert "xl/calcChain.xml" not in z.namelist()
    assert "calcChain" not in part(out, "xl/_rels/workbook.xml.rels") and "calcChain" not in part(out, "[Content_Types].xml")
    assert "rId3" in part(out, "xl/_rels/workbook.xml.rels")  # the other relationships stay
    assert SHEET_MAIN in part(out, "[Content_Types].xml") and CT_TEMPLATE not in part(out, "[Content_Types].xml")  # a workbook, not a template


SHEET_MAIN = CT_SHEET


def test_a_workbook_with_no_calc_settings_is_given_them_and_a_string_formula_loses_its_type(lib):
    wb = book(calc_chain=False, inputs={1: [s("Client", "A1")], 2: [s("Client", "A2"), blank("B2")], 3: [blank("B3", 2)], 4: [blank("B4", 1)],
                                        5: ['<c r="B5" t="str"><f>A2</f><v>old</v></c>', '<c r="C5" t="b"><f>1=1</f><v>1</v></c>']})
    z = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(wb)) as src, zipfile.ZipFile(z, "w") as dst:
        for i in src.infolist():
            raw = src.read(i)
            if i.filename == "xl/workbook.xml":
                raw = raw.replace(b'<calcPr calcId="191029"/>', b"")
            dst.writestr(i, raw)
    out = lib.xlsx_fill.fill(z.getvalue(), {"client": "x"})
    assert part(out, "xl/workbook.xml").endswith('</definedNames><calcPr fullCalcOnLoad="1"/></workbook>')
    assert cell(out, S1, "B5") == '<c r="B5"><f>A2</f></c>' and cell(out, S1, "C5") == '<c r="C5"><f>1=1</f></c>'


def test_only_the_top_left_cell_of_a_merged_area_is_written_and_a_name_for_the_whole_area_is_that_cell(lib):
    src = book([("fill_title", "Inputs!$B$2:$D$2")], merges=("B2:D2",))
    out = lib.xlsx_fill.fill(src, {"title": "Quarterly plan"})
    assert "Quarterly plan" in cell(out, S1, "B2") and cell(out, S1, "C2") == ""
    assert lib.xlsx_fill.read_fields(src)["fields"][0]["cells"] == "Inputs!B2:D2"  # as the name has it
    assert problems(lib, src) == []


def test_the_1904_date_system_is_honoured(lib):
    out = lib.xlsx_fill.fill(book(date1904=True), {"start": "2026-12-31"})
    assert "<v>44925</v>" in cell(out, S1, "B4")  # 1904-01-01 is day 0, 1462 days after the 1900 system's
    with pytest.raises(ValueError, match="from 1904 on"):
        lib.xlsx_fill.fill(book(date1904=True), {"start": "1900-01-01"})
    with pytest.raises(ValueError, match="from 1900 on"):
        lib.xlsx_fill.fill(book(), {"start": "1899-12-31"})
    assert "<v>61</v>" in cell(lib.xlsx_fill.fill(book(), {"start": "1900-03-01"}), S1, "B4")  # Excel's own count, its leap day included
    assert "<v>59</v>" in cell(lib.xlsx_fill.fill(book(), {"start": "1900-02-28"}), S1, "B4")
    assert "<v>46387.5</v>" in cell(lib.xlsx_fill.fill(book(), {"start": "2026-12-31T12:00:00"}), S1, "B4")


def test_nothing_is_written_when_a_value_is_refused_and_each_refusal_says_why(lib):
    f = lib.xlsx_fill.fill
    ten = [["a", 1, "2026-01-01"]] * 10
    with pytest.raises(ValueError) as e:
        f(book(), {"labor": ten + [["b", 2, "2026-01-02"]] * 2})
    assert str(e.value) == "Labor holds 10 rows; 12 were given; nothing was written."
    with pytest.raises(ValueError, match=r"Labor, row 2, needs 3 values \(one for each column\), not 2"):
        f(book(), {"labor": [["a", 1, "2026-01-01"], ["b", 2]]})
    with pytest.raises(ValueError, match=r'Labor, row 1, column 2 \("Hours"\), takes a number, not "many"'):
        f(book(), {"labor": [["a", "many", "2026-01-01"]]})
    with pytest.raises(ValueError, match=r"Start takes a date \(like 2026-12-31\), not \"soon\""):
        f(book(), {"start": "soon"})
    with pytest.raises(ValueError, match='Rate takes a number, not "True"'):
        f(book(), {"rate": True})
    with pytest.raises(ValueError, match="takes a list of rows"):
        f(book(), {"labor": "a"})
    with pytest.raises(ValueError, match="one cell: it takes one value, not a list"):
        f(book(), {"client": ["a"]})
    with pytest.raises(ValueError, match=r"not fields of the workbook: colour \(its fields are client, labor, rate, start\)"):
        f(book(), {"colour": "red"})
    with pytest.raises(ValueError) as e:  # several at once: all named, then said once that nothing was written
        f(book(), {"rate": "abc", "start": "x"})
    assert "Rate takes a number" in str(e.value) and "Start takes a date" in str(e.value) and str(e.value).endswith("Nothing was written.")


def test_there_is_no_guard_on_a_value_that_looks_like_a_formula_and_a_named_cell_may_hold_one(lib):
    out = lib.xlsx_fill.fill(book(), {"client": "=SUM(1,2)", "labor": [["-cmd", -3, "2026-01-01"], ["@sum", "+4", "2026-01-02"]]})
    assert "=SUM(1,2)" in cell(out, S1, "B2") and "<f>" not in cell(out, S1, "B2")  # written as text, as it was given
    assert "-cmd" in cell(out, S2, "A5") and "<v>-3</v>" in cell(out, S2, "B5") and "@sum" in cell(out, S2, "A6") and "<v>4</v>" in cell(out, S2, "B6")
    named = book([("fill_total", "Inputs!$B$5")])  # a named cell that holds a formula: accepted on upload, and overwritten by a fill
    assert problems(lib, named) == []
    out = lib.xlsx_fill.fill(named, {"total": 5})
    assert cell(out, S1, "B5") == '<c r="B5"><v>5</v></c>'


def test_a_blank_value_leaves_its_cell_as_it_is(lib):
    out = lib.xlsx_fill.fill(book(), {"client": "", "rate": 3, "labor": [["", None, ""]]})
    assert cell(out, S1, "B2") == '<c r="B2"/>' and "<v>3</v>" in cell(out, S1, "B3") and cell(out, S2, "A5") == '<c r="A5"/>'


def test_a_shared_formula_master_is_not_overwritten(lib):
    wb = book([("fill_total", "Inputs!$B$5")], inputs={5: ['<c r="B5"><f t="shared" ref="B5:B6" si="0">A5*2</f><v>1</v></c>']})
    with pytest.raises(ValueError, match="formula that other cells share"):
        lib.xlsx_fill.fill(wb, {"total": 1})


def test_the_fill_names_may_be_given_by_their_full_name_and_in_any_case(lib):
    out = lib.xlsx_fill.fill(book(), {"FILL_CLIENT": "A", "Rate": 2})
    assert "<t xml:space=\"preserve\">A</t>" in cell(out, S1, "B2") and "<v>2</v>" in cell(out, S1, "B3")


def test_text_and_xml_in_a_value_cannot_break_the_sheet(lib):
    out = lib.xlsx_fill.fill(book(), {"client": 'A <b> & "c" \x00 line\nbreak'})
    import xml.etree.ElementTree as ET
    root = ET.fromstring(part(out, S1))
    assert 'A <b> & "c"  line\nbreak' in "".join(t.text for t in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))


# ---------------------------------------------------------------------------------------------- upload problems
def test_a_good_template_has_no_problems(lib):
    assert problems(lib, book(template=True)) == []


def test_a_name_that_is_not_one_cell_or_one_rectangle_or_points_to_ref_is_refused_with_its_part(lib):
    got = problems(lib, book([("fill_a", "Inputs!$B$2,Inputs!$B$3"), ("fill_b", "Inputs!#REF!"), ("fill_c", "Inputs!$B:$B"),
                              ("fill_d", "Nowhere!$A$1"), ("fill_ok", "Inputs!$B$2")]))
    assert len(got) == 4 and all("xl/workbook.xml" in g for g in got)
    assert "fill_a is not one cell or one rectangle on one sheet" in got[0]
    assert "fill_b points to #REF!" in got[1] and "fill_c is not one cell" in got[2] and "'Nowhere', which is not in the workbook" in got[3]


def test_a_name_defined_twice_across_scopes_is_refused(lib):
    got = problems(lib, book([("fill_client", "Inputs!$B$2"), ("fill_client", "Labor!$A$5", 1)]))
    assert len(got) == 1 and "fill_client is defined 2 times (the workbook, the sheet Labor)" in got[0]


def test_a_cell_inside_a_merged_area_that_is_not_its_top_left_and_a_range_through_merged_cells_are_refused(lib):
    got = problems(lib, book([("fill_a", "Inputs!$C$2"), ("fill_b", "Inputs!$B$3:$B$4")], merges=("B2:D2", "B3:B4")))
    assert any("Inputs!C2 (fill_a) is inside the merged area B2:D2 but is not its top-left cell: name B2 instead" in g
               and "xl/worksheets/sheet1.xml" in g for g in got)
    assert [g for g in problems(lib, book([("fill_b", "Inputs!$A$2:$C$3")], merges=("B2:D2",)))] == [
        "The range Inputs!A2:C3 (fill_b) runs through merged cells (B2:D2): unmerge them, or name the one top-left cell "
        "(xl/worksheets/sheet1.xml)."]


def test_a_locked_fill_cell_on_a_protected_sheet_is_refused_and_an_unlocked_one_is_not(lib):
    got = problems(lib, book([("fill_client", "Inputs!$B$2")], protect=True))
    assert len(got) == 1 and "Inputs!B2 of fill_client is locked on a protected sheet" in got[0] and "sheet1.xml" in got[0]
    assert problems(lib, book([("fill_client", "Inputs!$B$2")], protect=True, inputs={
        1: [s("Client", "A1")], 2: [s("Client", "A2"), blank("B2", 4)]})) == []  # the cell's style unlocks it
    assert problems(lib, book([("fill_client", "Inputs!$B$2")])) == []  # no protection: locked is only the default


@pytest.mark.parametrize("name,types,words", [
    ("xl/vbaProject.bin", '<Override PartName="/xl/vbaProject.bin" ContentType="application/vnd.ms-office.vbaProject"/>',
     "xl/vbaProject.bin holds macros"),
    ("xl/pivotTables/pivotTable1.xml", "", "xl/pivotTables/pivotTable1.xml is a pivot table"),
    ("xl/pivotCache/pivotCacheDefinition1.xml", "", "is a pivot table"),
    ("xl/externalLinks/externalLink1.xml", "", "xl/externalLinks/externalLink1.xml is an external link"),
    ("xl/connections.xml", "", "xl/connections.xml is a data connection"),
    ("xl/queryTables/queryTable1.xml", "", "is a data connection"),
])
def test_macros_pivot_tables_external_links_and_connections_are_refused_and_named(lib, name, types, words):
    got = problems(lib, book(extra_parts={name: "<x/>"}, extra_types=types))
    assert len(got) == 1 and words in got[0]


def test_a_macro_enabled_template_by_type_or_extension_is_refused(lib):
    got = problems(lib, book(ct_main="application/vnd.ms-excel.template.macroEnabled.main+xml"))
    assert len(got) == 1 and "[Content_Types].xml holds macros" in got[0]
    assert "macro-enabled template (.xltm)" in problems(lib, book(), "xltm")[0]


def test_an_encrypted_or_old_format_or_strict_or_unreadable_file_is_refused_in_words(lib):
    assert "password-protected" in problems(lib, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)[0]
    assert "not an Office file" in problems(lib, b"nope")[0]
    strict = book()
    z = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(strict)) as src, zipfile.ZipFile(z, "w") as dst:
        for i in src.infolist():
            raw = src.read(i)
            if i.filename == "xl/workbook.xml":
                raw = raw.replace(b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
                                  b"http://purl.oclc.org/ooxml/spreadsheetml/main")
            dst.writestr(i, raw)
    assert "xl/workbook.xml is in Strict Open XML" in problems(lib, z.getvalue())[0]
    # a part that is encrypted inside the zip
    z = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(book())) as src, zipfile.ZipFile(z, "w") as dst:
        for i in src.infolist():
            dst.writestr(i, src.read(i))
    raw = bytearray(z.getvalue())
    at = raw.index(b"PK\x01\x02")  # the first central directory entry: set its "encrypted" flag
    raw[at + 8] |= 1
    assert "is encrypted" in problems(lib, bytes(raw))[0]


def test_a_part_that_declares_a_dtd_or_is_too_large_is_refused_with_its_name(lib):
    bad = book(extra_parts={"xl/worksheets/sheet1.xml": sheet({}).replace("<worksheet", '<!DOCTYPE x [<!ENTITY a "b">]><worksheet')})
    assert "xl/worksheets/sheet1.xml declares a DTD or an entity" in problems(lib, bad)[0]
    big = book(extra_parts={"xl/sharedStrings.xml": "<sst>" + "x" * (21 * 1024 * 1024) + "</sst>"})
    assert "larger than 20 MB" in problems(lib, big)[0]


# --------------------------------------------------------------------------------------------- the upload check
class FakeHub:
    def __init__(self, files):
        self.files, self.read = files, []
        self.db = self

    def get_file(self, blob):
        self.read.append(blob)
        return (self.files[blob], {}) if blob in self.files else None


def test_the_upload_check_reads_a_template_file_that_is_new_or_changed_and_says_each_problem(lib):
    check = lib.template_check.check_template_file
    hub = FakeHub({"b1": book([("fill_a", "Inputs!#REF!")]), "b2": book(template=True)})
    rec = {"file": {"name": "Fees.xltx", "blob": "b1", "contentType": ""}}
    assert "fill_a points to #REF!" in check(rec, hub)[0]
    assert check(rec, hub, before={"file": {"blob": "b1"}}) == [] and hub.read == ["b1"]  # unchanged: not read again
    assert check({"file": {"name": "Fees.xltx", "blob": "b2"}}, hub, before={"file": {"blob": "b1"}}) == []
    by_type = {"file": {"name": "upload", "blob": "b1", "contentType": cool.mime_of("xltx")}}
    assert check(by_type, hub) and check({"file": {"name": "Fees.xlsx", "blob": "b1"}}, hub) == []  # a workbook is not a template
    assert check({}, hub) == [] and check({"file": {"name": "x.xltx", "blob": "gone"}}, hub) == []


def test_the_collabora_module_knows_the_template_types():
    assert {"dotx", "xltx"} <= cool.OFFICE_EXTENSIONS
    assert cool.extension("Fees.xltx") == "xltx" and cool.extension("a.DOTX") == "dotx"
    assert cool.extension("upload", "application/vnd.openxmlformats-officedocument.spreadsheetml.template") == "xltx"
    assert cool.mime_of("dotx") == "application/vnd.openxmlformats-officedocument.wordprocessingml.template"
    with pytest.raises(docfill.CollaboraError, match="not template files"):
        docfill.structure(b"x", "dotx")
    with pytest.raises(docfill.CollaboraError, match="not template files"):
        docfill.fill(b"x", "xltx", {0: "a"})


# -------------------------------------------------------------------------------------------------- recalculate
def test_recalculate_makes_one_pass_through_collabora_when_it_is_set_up_and_otherwise_returns_the_data(lib, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    data = lib.xlsx_fill.fill(book(), {"rate": 2})
    assert lib.xlsx_fill.recalculate(None, data) is data
    calls = []
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(convert, "convert", lambda d, ext, to, **kw: calls.append((ext, to)) or b"CALCULATED")
    assert lib.xlsx_fill.recalculate(None, data) == b"CALCULATED" and calls == [("xlsx", "xlsx")]
    monkeypatch.setattr(convert, "convert", lambda *a, **kw: None)  # Collabora did not answer: the data as it is
    assert lib.xlsx_fill.recalculate(None, data) is data


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_recalculates_a_filled_workbook(lib, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    filled = lib.xlsx_fill.fill(book(template=True), {"rate": 21, "client": "Maple Lane (invented)"})
    out = lib.xlsx_fill.recalculate(None, filled)
    assert out != filled
    assert "<v>42</v>" in part(out, "xl/worksheets/sheet1.xml")  # B3*2, calculated where it was empty
    again = lib.xlsx_fill.read_fields(out)
    assert {f["alias"] for f in again["fields"]} >= {"client", "rate", "start", "labor"}  # the names and the table survive


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_adds_up_hours_given_as_text(lib, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    out = lib.xlsx_fill.recalculate(None, lib.xlsx_fill.fill(hours_book(), {"labor": [["Scan", "40"], ["Name", "8"], ["Check", "2.5"]]}))
    assert "<v>50.5</v>" in cell(out, S2, "B9")
