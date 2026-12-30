"""A workbook whose fields are marked for a person still calculates (#483): a marked cell that takes a number or a date, or that a
formula reads, is left empty, with ``{REQUIRES INPUT}`` in the note on it and red for as long as it is empty; it counts as still to fill
exactly as a cell that holds the mark does. After a fill the workbook is calculated once, and the result names each error value. Every
workbook is invented and built in the test; the office editor is stood in for, but where a real one is given (``NOVA_TEST_COLLABORA_URL``)."""
import io
import re
import types
import zipfile

import pytest

from conftest import M
from dmslib import collabora as cool
from nova import filecomments
from nova.integrations import convert
from test_dms_fill_comments import comments, notes_of
from test_dms_required_fields import MARK, dlib, dms, docs_of, file_of, fill, made, refusal, send  # noqa: F401 - dms is a fixture
from test_dms_xlsx_fill import NS, REAL, REL, S1, S2, X, blank, book, cell, lib, num, part, s  # noqa: F401 - lib is a fixture

NAMES = [("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3"), ("fill_start", "Inputs!$B$4")]
NOTES = "xl/comments1.xml"


def f(ref: str, formula: str, more: str = "") -> str:
    return f'<c r="{ref}"><f{more}>{formula}</f></c>'


def states(lib, data: bytes) -> dict:
    return {fd.alias: state for fd, state in lib.xlsx_fill.field_states(data)}


def rewritten(lib, data: bytes, part_name: str, old: str, new: str) -> bytes:
    text = part(data, part_name)
    assert old in text
    return lib.office_flip.rewrite(data, {part_name: text.replace(old, new, 1).encode()})


def typed(lib, data: bytes, ref: str, style: int, value) -> bytes:
    """A number typed into an empty cell in the office editor: the cell alone changes."""
    return rewritten(lib, data, S1, f'<c r="{ref}" s="{style}"/>', f'<c r="{ref}" s="{style}"><v>{value}</v></c>')


@pytest.fixture
def no_editor(monkeypatch):
    for k in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


@pytest.fixture
def editor(no_editor):
    """An office editor that answers a conversion with what ``editor(answer)`` gives of the file; what it was sent is kept in ``.sent``."""
    def answers(answer):
        no_editor.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9")
        no_editor.setattr(convert, "convert", lambda data, ext, to, url=None, timeout=None: answers.sent.append((data, ext, to)) or answer(data))
    answers.sent = []
    return answers


# --------------------------------------------------------------------------------------------------- which cells, and how
def test_a_marked_number_or_date_is_left_empty_with_the_mark_and_the_question_in_its_note(lib):
    out = lib.xlsx_fill.fill(book(NAMES), {}, mark=["client", "rate", "start"])
    assert cell(out, S1, "B3") == '<c r="B3" s="2"/>' and cell(out, S1, "B4") == '<c r="B4" s="1"/>'   # no text for a formula to choke on, in their own look
    assert notes_of(out, NOTES) == [("B3", f"{MARK} Rate: The hourly rate in dollars, numbers only."), ("B4", f"{MARK} Start")]
    assert {c["author"] for c in comments(out, "xlsx")} == {"Nova"}
    assert MARK in cell(out, S1, "B2")                                                                   # words no formula reads: marked as ever
    assert states(lib, out) == {"client": "marked", "rate": "marked", "start": "marked"} and lib.xlsx_fill.field_words(out) == {}


@pytest.mark.parametrize("inputs, labor, more", [
    ([f("B9", "B2*2")], [], ()),                                                                         # the cell itself
    ([f("B9", "SUM($A$1:B3)")], [], ()),                                                                  # in a range
    ([f("B9", "SUM(B:B)")], [], ()),                                                                       # a whole column
    ([], [f("B9", "'Inputs'!$B$2+1")], ()),                                                                 # from another sheet
    ([], [f("B9", "SUM(Inputs:Labor!B2)")], ()),                                                             # through several sheets
    ([], [f("B9", "fill_client*2")], ()),                                                                     # by its name
    ([], [f("B9", "twice")], (("twice", "Inputs!$B$2*2"),)),                                                    # by a name for a formula
    ([f("C1", "B1*2", ' t="shared" ref="C1:C4" si="0"')], [], ()),                                               # by a formula other cells share
])
def test_words_a_formula_reads_are_marked_in_the_note_too(lib, inputs, labor, more):
    data = book([("fill_client", "Inputs!$B$2"), *more], inputs={1: [c for c in inputs if 'r="C1"' in c], 2: [s("Client", "A2"), blank("B2")],
                                                                 9: [c for c in inputs if 'r="B9"' in c]}, labor={9: labor})
    out = lib.xlsx_fill.fill(data, {}, mark=["client"])
    assert cell(out, S1, "B2") == '<c r="B2"/>' and notes_of(out, NOTES) == [("B2", f"{MARK} Client")]
    assert states(lib, out) == {"client": "marked"}


@pytest.mark.parametrize("formula", ['"B2 and Inputs!B2"', "B22+AB2", "Labor!B2", "LOG10(1)", "SUM(B3:B9)", "[1]Inputs!B2"])
def test_words_no_formula_reads_hold_the_mark_as_they_did(lib, formula):
    data = book([("fill_client", "Inputs!$B$2")], inputs={2: [s("Client", "A2"), blank("B2")], 10: [f("C10", formula)]})
    out = lib.xlsx_fill.fill(data, {}, mark=["client"])
    assert MARK in cell(out, S1, "B2") and NOTES not in zipfile.ZipFile(io.BytesIO(out)).namelist()


def test_words_in_a_table_a_formula_names_are_marked_in_the_note(lib):
    table = (X + '<table xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" id="1" name="People" displayName="People" ref="A1:B3">'
             '<tableColumns count="2"><tableColumn id="1" name="Who"/><tableColumn id="2" name="Rate"/></tableColumns></table>')
    rels = (X + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{REL}/table" '
            'Target="../tables/table1.xml"/></Relationships>')
    data = book([("fill_client", "Inputs!$B$2")], inputs={2: [s("Client", "A2"), blank("B2")]}, labor={9: [f("B9", "SUM(People[Rate])")]},
                extra_parts={"xl/tables/table1.xml": table, "xl/worksheets/_rels/sheet1.xml.rels": rels})
    out = lib.xlsx_fill.fill(data, {}, mark=["client"])
    assert cell(out, S1, "B2") == '<c r="B2"/>' and states(lib, out) == {"client": "marked"}


def test_a_marked_cell_is_red_while_it_is_empty_and_what_is_typed_there_looks_as_the_template_has_it(lib):
    out = lib.xlsx_fill.fill(book(NAMES), {}, mark=["rate"])
    xml, styles = part(out, S1), part(out, "xl/styles.xml")
    rule = re.search(r'<conditionalFormatting sqref="B3"><cfRule type="expression" dxfId="(\d+)" priority="1"><formula>LEN\(B3\)=0</formula>', xml)
    looks = re.findall(r"<dxf>.*?</dxf>", styles)
    assert rule and "FFFF0000" in looks[int(rule.group(1))] and "<bgColor" in looks[int(rule.group(1))]
    assert xml.index("</sheetData>") < rule.start() < xml.index("<dataValidations")          # where the schema has it
    assert "FF0000" not in styles[:styles.index("<dxfs")]                                      # no style of a cell is made red
    cleared = rewritten(lib, lib.xlsx_fill.fill(out, {"rate": 20}), S1, '<v>20</v>', "")
    assert part(lib.xlsx_fill.fill(cleared, {}, mark=["rate"]), S1).count("LEN(B3)=0") == 1     # one rule, however often it is marked


# ------------------------------------------------------------------------------------------------------- what still counts
def test_a_value_typed_into_a_marked_cell_fills_it_whatever_its_note_still_says(lib):
    out = lib.xlsx_fill.fill(book(NAMES), {}, mark=["rate", "start"])
    after = typed(lib, out, "B3", 2, 95)
    assert states(lib, after) == {"client": "empty", "rate": "filled", "start": "marked"} and MARK in dict(notes_of(after, NOTES))["B3"]
    assert lib.xlsx_fill.field_words(after) == {"rate": "95"}
    assert notes_of(lib.xlsx_fill.fill(after, {"rate": 96}), NOTES) == [("B4", f"{MARK} Start")]     # written again by Nova: what was left of the mark goes


def test_a_value_nova_writes_takes_the_mark_out_of_the_note_and_leaves_whatever_else_it_says(lib):
    fc = filecomments
    data, _ = fc.add_cell_notes(book(NAMES), [(S1, "B4", "Ask the client for this.")], "Sam Tremblay")
    out = lib.xlsx_fill.fill(data, {}, mark=["rate", "start"])
    assert dict(notes_of(out, NOTES))["B4"] == f"{MARK} Start\nAsk the client for this."         # the template's own note is kept, under the mark
    assert {c["text"].split("\n")[-1]: c["author"] for c in comments(out, "xlsx")}["Ask the client for this."] == "Sam Tremblay"
    after = lib.xlsx_fill.fill(out, {"rate": 95, "start": "2026-12-31"})
    assert notes_of(after, NOTES) == [("B4", "Ask the client for this.")]                        # Rate's note held the mark alone: it is gone
    drawing = next(n for n in zipfile.ZipFile(io.BytesIO(after)).namelist() if n.endswith(".vml"))
    assert re.findall(r"<x:Row>(\d+)</x:Row>", part(after, drawing)) == ["3"]                    # and so is the shape that showed it
    assert states(lib, after) == {"client": "empty", "rate": "filled", "start": "filled"}


def test_a_cell_whose_note_cannot_be_written_holds_the_mark_itself_so_it_is_never_lost(lib):
    data, _ = filecomments.add_cell_notes(book(NAMES), [(S1, "B2", "A note.")], "Sam Tremblay")
    broken = lib.office_flip.rewrite(data, {NOTES: b"<comments"})
    out = lib.xlsx_fill.fill(broken, {}, mark=["rate"])
    assert MARK in cell(out, S1, "B3") and states(lib, out)["rate"] == "marked"


def test_a_package_with_a_cell_marked_in_its_note_is_refused_until_the_cell_is_filled(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)", "theme": "Tides", "lead": "Sam"})
    costs = docs_of(h, pkg)["Costs"][0]
    got = fill(h, pkg, {}, mark=True)
    assert got["marked"] == 2 and cell(file_of(h, costs), S1, "B3") == '<c r="B3" s="2"/>'
    left = dlib(h).package_fields.unfilled_fields(h, pkg)
    assert [(x["key"], x["state"]) for d in left for x in d["fields"]] == [("rate", "marked"), ("start", "marked")]
    assert f"Rate (marked {MARK}) and Start (marked {MARK}) in {h.key_of(costs)} Costs" in refusal(h, pkg)
    fill(h, pkg, {"rate": "95", "start": "2026-12-31"})
    assert send(h, pkg)["status"] == "review"


def test_a_note_of_the_one_who_fills_follows_the_mark_on_the_cell(dms):
    h = dms
    pkg = made(h)
    costs = docs_of(h, pkg)["Costs"][0]
    doc = h.records.read(*costs.split("/", 1))
    notes = [{"keys": ["rate"], "text": "Missing: ask @sam for the rate."}, {"keys": ["client"], "text": "Which client?"}]
    got = dlib(h).package_fields.fill_document(h, M(h, "sam"), costs, doc, {}, mark={"rate", "start"}, by="The writer", notes=notes)
    assert (got["noted"], got["unplaced"], got["marked"]) == (2, [], ["Rate", "Start"])
    assert dict(notes_of(file_of(h, costs), NOTES)) == {
        "B3": f"{MARK} Rate: The hourly rate in dollars, numbers only.\nMissing: ask sam for the rate.", "B4": f"{MARK} Start", "B2": "Which client?"}
    assert sorted((c["text"][:20], c["author"]) for c in comments(file_of(h, costs), "xlsx")) == [
        ("Which client?", "The writer"), (f"{MARK} Rat", "The writer"), (f"{MARK} Sta", "Nova")]     # a mark alone is Nova's, whoever fills


def test_a_reviewer_of_the_package_reads_the_mark_where_its_empty_cell_is(dms):
    h = dms
    pkg = made(h)
    fill(h, pkg, {}, mark=True)
    costs = next(d for d in dlib(h).scores.read_package(h, pkg) if d["title"] == "Costs")
    assert any(re.search(r"^3 \| Rate \| \{REQUIRES INPUT\}$", line) for one in costs["sections"] for line in one["text"].split("\n"))


def test_the_copy_a_reviewer_reads_keeps_what_the_formulas_were_worked_out_to(lib):
    out = lib.xlsx_fill.fill(book(NAMES), {}, mark=["rate"])
    worked = rewritten(lib, out, S1, "<f>B3*2</f>", "<f>B3*2</f><v>0</v>")
    shown = lib.xlsx_fill.marks_shown(worked)
    assert MARK in cell(shown, S1, "B3") and "<v>0</v>" in cell(shown, S1, "B5")


# ------------------------------------------------------------------------------------------------------- calculated once
def test_without_an_office_editor_a_fill_succeeds_and_says_the_workbook_was_not_checked(dms, no_editor):
    h = dms
    pkg = made(h)
    got = fill(h, pkg, {"client": "Acme (invented)", "rate": "95", "start": "2026-12-31"})
    costs = next(d for d in got["documents"] if d["title"] == "Costs")
    assert costs["filled"] == ["Client", "Rate", "Start"] and (costs["checked"], costs["errors"]) == (False, [])
    assert got["summary"].endswith(f"{costs['key']} Costs could not be checked for error values: the office editor, which calculates a workbook, "
                                   "is not running or did not answer in time.")
    assert all("checked" not in d for d in got["documents"] if d["title"] != "Costs")


def test_an_error_value_is_named_in_the_result_and_does_not_stop_the_package(dms, editor, lib):
    h = dms
    pkg = made(h)
    editor(lambda data: rewritten(lib, data, S1, '<c r="B5"><f>B3*2</f></c>', '<c r="B5" t="e"><f>B3*2</f><v>#VALUE!</v></c>'))
    got = fill(h, pkg, {"client": "Acme (invented)", "rate": "95", "start": "2026-12-31", "theme": "Tides", "lead": "Sam"})
    costs = next(d for d in got["documents"] if d["title"] == "Costs")
    assert (costs["checked"], costs["errors"]) == (True, ["Inputs, Total: #VALUE!"])
    assert got["summary"].endswith(f"{costs['key']} Costs shows 1 error value once it is calculated: Inputs, Total: #VALUE!.")
    assert [(ext, to) for _, ext, to in editor.sent] == [("xlsx", "xlsx")]                         # once, and the file kept is the one Nova wrote
    assert "#VALUE!" not in part(file_of(h, docs_of(h, pkg)["Costs"][0]), S1)
    assert send(h, pkg)["status"] == "review"


@pytest.fixture
def slow(no_editor):
    """An office editor that takes ``slow.takes`` seconds over a workbook, or all it is given when that is less and then has no answer, on a
    clock of the check's own (``slow.now``). How long it was given each time is kept in ``.given``."""
    s = types.SimpleNamespace(now=1000.0, takes=0.0, given=[])

    def answer(data, ext, to, url=None, timeout=None):
        s.given.append(timeout)
        s.now += min(s.takes, timeout)
        return data if s.takes <= timeout else None
    no_editor.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9")
    no_editor.setattr(convert, "convert", answer)
    s.on = lambda formulas: no_editor.setattr(formulas, "time", types.SimpleNamespace(monotonic=lambda: s.now))
    return s


def test_the_workbooks_of_one_fill_have_one_time_limit_and_one_past_it_is_not_asked_about(lib, slow):
    fo, unchecked = lib.xlsx_formulas, {"checked": False, "errors": []}
    slow.on(fo)
    slow.takes, until = 15, fo.time_limit()
    assert [fo.check(book(NAMES), until) for _ in range(3)] == [{"checked": True, "errors": []}, unchecked, unchecked]
    assert slow.given == [20, 5]                                                                    # what the first left, and nothing for the third
    assert fo.check(book([], inputs={1: [s("Client", "A1")]}, labor={}), until) is None             # nothing to check is no failure
    assert fo.check(book(NAMES)) == {"checked": True, "errors": []} and slow.given[2:] == [20]      # another fill has its own


def test_an_editor_that_hangs_on_the_first_of_three_workbooks_does_not_hold_up_or_undo_the_fill(dms, slow):
    h, titles = dms, ["Costs", "Travel", "Year two"]
    pkg = made(h, workbooks=titles)
    slow.on(dlib(h).xlsx_formulas)
    slow.takes = 1000
    got = fill(h, pkg, {"client": "Acme (invented)", "rate": "95", "start": "2026-12-31"})
    assert slow.given == [20] and slow.now == 1020                                                   # asked once, for all the time there is
    sheets = [d for d in got["documents"] if d["title"] in titles]
    assert sorted(d["title"] for d in sheets) == titles and all((d["checked"], d["errors"]) == (False, []) for d in sheets)
    assert all(f"{d['key']} {d['title']} could not be checked for error values" in got["summary"] for d in sheets)
    assert all("<v>95</v>" in cell(file_of(h, docs_of(h, pkg)[t][0]), S1, "B3") for t in titles)     # each is filled, and kept


def test_a_check_names_a_cell_by_its_sheet_and_the_words_beside_or_above_it_and_counts_the_rest(lib, editor):
    bad = {4: [s("Task", "A4"), s("Hours", "B4")], 5: [s("Notes", "A5"), '<c r="B5" t="e"><f>1/0</f><v>#DIV/0!</v></c>'],
           6: ['<c r="B6" t="e"><f>1/0</f><v>#DIV/0!</v></c>'], 7: ['<c r="D7" t="e"><f>1/0</f><v>#N/A</v></c>', '<c r="E7" t="e"><v>#N/A</v></c>']}
    editor(lambda data: book(NAMES, labor=bad))
    fo = lib.xlsx_formulas
    got = fo.check(book(NAMES))
    assert got == {"checked": True, "errors": ["Labor, Notes: #DIV/0!", "Labor, Hours: #DIV/0!", "Labor, D7: #N/A"]}   # E7 is no formula's
    editor(lambda data: book(NAMES, labor={r: [f'<c r="D{r}" t="e"><f>1/0</f><v>#N/A</v></c>'] for r in range(1, 21)}))
    many = fo.check(book(NAMES))
    assert (len(many["errors"]), many["more"]) == (12, 8)
    assert re.fullmatch(r"DOC-1 Costs shows 20 error values once it is calculated: Labor, D1: #N/A; .*; Labor, D12: #N/A; and 8 more\.", fo.said(many, "DOC-1 Costs"))
    assert fo.check(book([], inputs={1: [s("Client", "A1")]}, labor={1: [num("A1", 4)]})) is None and len(editor.sent) == 2   # no formula: nobody is asked
    editor(lambda data: b"not a workbook")
    assert fo.check(book(NAMES)) == {"checked": False, "errors": []}


@pytest.mark.integration   # a real Collabora
@pytest.mark.skipif(not REAL, reason="NOVA_TEST_COLLABORA_URL names no Collabora Online")
def test_with_half_its_rates_marked_a_real_office_editor_still_totals_the_rest(lib, no_editor):
    no_editor.setenv("NOVA_COLLABORA_CONVERT_URL", REAL)
    cool.reset_conversion()
    rows = {r: [num(f"A{r}", 10), blank(f"B{r}", 2), f(f"C{r}", f"A{r}*B{r}")] for r in (5, 6, 7, 8)} | {9: [s("Total", "A9"), f("C9", "SUM(C5:C8)")]}
    data = book([(f"fill_rate_{r}", f"Labor!$B${r}") for r in rows if r < 9], labor=rows)
    out = lib.xlsx_fill.fill(data, {"rate_5": "20", "rate_7": 30}, mark=["rate_6", "rate_8"])
    assert lib.xlsx_formulas.check(out) == {"checked": True, "errors": []}
    worked = lib.xlsx_fill.calculated(out)
    assert "<v>500</v>" in cell(worked, S2, "C9")
    assert states(lib, worked) == {"rate_5": "filled", "rate_6": "marked", "rate_7": "filled", "rate_8": "marked"}     # its own save keeps the marks
