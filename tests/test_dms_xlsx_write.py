"""A table written as an Excel workbook and read back, with the standard library alone (``modules/dms/lib/xlsx_write.py``):
one sheet of rows under a header row, a drop-down where a column is given choices, the rows read back by header and cells
written by row and header, every other cell kept. The tables here are invented."""
import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from dmslib import collabora as cool
from nova import pack as packmod

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = [{"header": "Topic", "width": 18}, {"header": "Title", "width": 40, "wrap": True},
           {"header": "Assignee", "choices": ["avery", "blake", "casey"], "prompt": "Who writes it: avery, blake or casey.",
            "error": "Pick one of the people in the list."},
           {"header": "Proposal"}]
ROWS = [["T-01", "Reusable sensor <toolkit> & tests", "", ""], ["T-02", "Open data pipelines", "blake", ""], ["T-03", "Cloud audit trail"]]


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


def part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name).decode()


def test_a_table_is_written_as_one_sheet_under_its_headers_and_read_back_by_header(lib):
    data = lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics")
    headers, rows = lib.xlsx_write.read_rows(data, "Topics")
    assert headers == ["Topic", "Title", "Assignee", "Proposal"]
    assert [n for n, _ in rows] == [2, 3, 4]
    assert rows[0][1] == {"Topic": "T-01", "Title": "Reusable sensor <toolkit> & tests", "Assignee": "", "Proposal": ""}
    assert rows[1][1]["Assignee"] == "blake" and rows[2][1]["Proposal"] == ""          # a short row leaves the rest blank
    assert lib.xlsx_write.read_rows(data) == (headers, rows)                           # the first sheet, when none is named
    assert lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics") == data              # the same table is the same file
    main = part(data, "xl/worksheets/sheet1.xml")
    assert '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' in main      # the headers stay in view
    assert '<col min="2" max="2" width="40" customWidth="1" style="2"/>' in main                    # its width, its words wrapped
    assert '<c r="C2"' not in main                                                                  # a blank is no cell at all


def test_a_column_with_choices_is_a_drop_down_from_a_hidden_sheet_with_its_prompt_and_error(lib):
    data = lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics")
    book, main, lists = (part(data, n) for n in ("xl/workbook.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"))
    assert '<sheet name="Lists" sheetId="2" state="hidden" r:id="rId2"/>' in book
    assert "<definedName name=\"choices_1\">Lists!$A$1:$A$3</definedName>" in book
    check = re.search(r"<dataValidation [^>]*>.*?</dataValidation>", main).group(0)
    assert 'type="list"' in check and 'allowBlank="1"' in check and 'showErrorMessage="1"' in check and 'sqref="C2:C4"' in check
    assert 'prompt="Who writes it: avery, blake or casey."' in check and 'error="Pick one of the people in the list."' in check
    assert "<formula1>choices_1</formula1>" in check
    assert re.findall(r"<t[^>]*>([^<]*)</t>", lists) == ["avery", "blake", "casey"]
    plain = lib.xlsx_write.workbook([{"header": "Only"}], [["one"]])
    assert "dataValidation" not in part(plain, "xl/worksheets/sheet1.xml")            # no choices, no drop-down, no hidden sheet
    assert "xl/worksheets/sheet2.xml" not in zipfile.ZipFile(io.BytesIO(plain)).namelist()


def test_cells_are_written_by_row_and_header_and_every_other_cell_and_part_stays(lib):
    data = lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics")
    out = lib.xlsx_write.set_cells(data, {(2, "assignee"): "casey", (3, "Proposal"): "PRO-7", (3, "Assignee"): ""}, "topics")
    _, rows = lib.xlsx_write.read_rows(out, "Topics")
    assert rows[0][1]["Assignee"] == "casey" and rows[1][1]["Proposal"] == "PRO-7" and rows[1][1]["Assignee"] == ""
    assert [c["Title"] for _, c in rows] == [r[1] for r in ROWS]
    main = part(out, "xl/worksheets/sheet1.xml")
    assert "<formula1>choices_1</formula1>" in main and 'state="frozen"' in main     # the drop-down and the frozen row stay
    assert part(out, "xl/worksheets/sheet2.xml") == part(data, "xl/worksheets/sheet2.xml")
    assert lib.xlsx_write.set_cells(data, {}) is data


def test_what_cannot_be_written_or_read_is_refused_in_words_and_nothing_is_written(lib):
    data = lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics")
    for edits, words in (({(2, "Fit"): "Strong"}, "The sheet has no column headed Fit; nothing was written."),
                         ({(1, "Topic"): "x"}, "Row 1 is not a row of values")):
        with pytest.raises(ValueError, match=re.escape(words)):
            lib.xlsx_write.set_cells(data, edits, "Topics")
    with pytest.raises(ValueError, match="no sheet called Elsewhere"):
        lib.xlsx_write.read_rows(data, "Elsewhere")
    for cols, rows, words in (([], [], "at least one column"), ([{"header": "A"}, {"header": "a"}], [], "the same header"),
                              ([{"header": " "}], [], "needs a header"), ([{"header": "A"}], [["1", "2"]], "Row 2 has 2 values")):
        with pytest.raises(ValueError, match=words):
            lib.xlsx_write.workbook(cols, rows)
    with pytest.raises(ValueError):
        lib.xlsx_write.read_rows(b"not a workbook")


def test_values_are_texts_numbers_or_yes_and_no_and_a_sheet_name_is_one_excel_takes(lib):
    data = lib.xlsx_write.workbook([{"header": "N"}, {"header": "B"}, {"header": "T"}], [[3, True, "=1+1"], [2.5, False, "x\x01y"]])
    _, rows = lib.xlsx_write.read_rows(data)
    assert [c for _, c in rows] == [{"N": "3", "B": "Yes", "T": "=1+1"}, {"N": "2.5", "B": "No", "T": "xy"}]
    assert "<f>" not in part(data, "xl/worksheets/sheet1.xml")                        # a text that looks like a formula stays a text
    assert lib.xlsx_write.sheet_name("Q1: [draft]/plan?") == "Q1 draft plan" and lib.xlsx_write.sheet_name(" ") == "Sheet1"
    assert len(lib.xlsx_write.sheet_name("x" * 40)) == 31


REAL = os.environ.get("NOVA_TEST_COLLABORA_URL", "").strip()


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_a_real_collabora_keeps_the_rows_the_drop_down_and_the_hidden_sheet(lib, monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    data = lib.xlsx_write.workbook(COLUMNS, ROWS, sheet="Topics")
    out = cool.convert(data, "xlsx", "xlsx")
    assert out and lib.xlsx_write.read_rows(out, "Topics") == lib.xlsx_write.read_rows(data, "Topics")
    assert "choices_1" in part(out, "xl/workbook.xml") and "dataValidation" in part(out, "xl/worksheets/sheet1.xml")
