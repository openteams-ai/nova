"""An action describes a Word or Excel file by its blocks or rows and Nova writes it (#770), and reads a table of one (``nova.table``)."""
import decimal
import io
import zipfile

import pytest

from conftest import M, off_the_list
from nova import actions, asks, file_forms, filetext, office_write, sandbox
from nova import workflows as wfmod
from test_action_files import copying, filing, held, run_it, world  # noqa: F401
from test_own_actions import approved, problems

HOSTILE = ['=1+1', '<w:p>&"\'</w:p>', 'a\x00\x01\x0bb', '{ PAGE }', '@SUM(A1)', '\ud800x']


def making(code, **over):
    head = "def run(input, nova):\n    ref = input['record']['ref']\n"
    return copying(code=head + code + "\n    return {}\n", **over)


def part(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name).decode()


def test_a_word_document_and_a_sheet_are_built_and_go_on_as_their_bytes(world):  # noqa: F811
    hub = world
    ref = filing(hub)
    approved(hub, making("    nova.change(ref, {'signed': {'name': 'x.docx', 'document': {'title': 'Invoices', 'blocks': [\n"
                         "        ['h1', 'Invoices'], ['kv', [['Count', 2]]], ['table', ['No', 'Amount'], [['A-1', 40], ['A-2', True]]]]}}})"))
    run, st = run_it(hub, ref)
    assert st["state"] == "done", st
    name, data = held(hub, ref)
    assert name == "x.docx" and filetext.table_of(data, name, 2) == [["No", "Amount"], ["A-1", "40"], ["A-2", "Yes"]]
    assert filetext.table_of(data, name, 1) == [["Count", "2"]]
    rec = hub.records.read(*ref.split("/"))
    assert rec["signed"]["contentType"].endswith("wordprocessingml.document") and rec["signed"]["size"] == len(data)


def test_a_sheet_is_built_in_a_record_the_action_makes():
    form = {"name": "May", "header": ["No", "Amount"], "rows": [["A-1", decimal.Decimal("12.30")], ["A-2", 7]]}
    got = actions.held_value({"name": "scan", "type": "attachment"}, {"name": "x.xlsx", "sheet": form})
    assert filetext.table_of(got["bytes"], "x.xlsx", 1) == [["No", "Amount"], ["A-1", "12.30"], ["A-2", "7"]]
    assert actions.file_of(got)["contentType"].endswith("spreadsheetml.sheet")


def test_words_and_cells_stay_text():
    f = {"name": "scan", "type": "attachment"}
    word = actions.held_value(f, {"name": "x.docx", "document": {"title": HOSTILE[1], "blocks": [["p", t] for t in HOSTILE] + [["p", "y" * 100_000]]}})["bytes"]
    sheet = actions.held_value(f, {"name": "x.xlsx", "sheet": {"name": HOSTILE[1], "header": ["h"], "rows": [[t] for t in HOSTILE]}})["bytes"]
    xml = part(word, "word/document.xml")
    assert "&lt;w:p&gt;" in xml and "<w:instrText" not in xml and "<w:hyperlink" not in xml and "y" * 100_000 in xml
    cells = part(sheet, "xl/worksheets/sheet1.xml")
    assert "<f>" not in cells and ">=1+1</t>" in cells
    for data, name in ((word, "word/document.xml"), (sheet, "xl/worksheets/sheet1.xml"), (word, "docProps/core.xml"), (sheet, "xl/workbook.xml")):
        filetext.ET.fromstring(part(data, name))
    assert [r[0] for r in filetext.table_of(sheet, "x.xlsx", 1)][1:4] == ["=1+1", HOSTILE[1], "ab"]


@pytest.mark.parametrize("name, form, said", [
    ("x.xlsx", {"document": {"blocks": []}}, "a document is a .docx file"),
    ("x.docx", {"sheet": {"rows": []}}, "a sheet is a .xlsx file"),
    ("x.docx", {"document": {"title": "t"}}, "it has no blocks"),
    ("x.docx", {"document": {"blocks": [], "font": "x"}}, "'font' is not one of"),
    ("x.docx", {"document": {"blocks": [["h3", "x"]]}}, "block 1: there is no kind of block 'h3'"),
    ("x.docx", {"document": {"blocks": [["p", "a"], ["p"]]}}, "block 2 (p): it is written"),
    ("x.docx", {"document": {"blocks": [["p", {"a": 1}]]}}, "block 1 (p): a text or a number, not a table"),
    ("x.docx", {"document": {"blocks": [["kv", [["a"]]]]}}, "block 1 (kv), row 1: [label, words]"),
    ("x.docx", {"document": {"blocks": [["table", [], []]]}}, "its header names no column"),
    ("x.docx", {"document": {"blocks": [["table", ["a"], [["1", "2"]]]]}}, "block 1 (table), row 1: 2 values, and there are 1 columns"),
    ("x.docx", {"document": {"blocks": [["p", "x"]] * 2001}}, "at most 2000 blocks"),
    ("x.xlsx", {"sheet": {"header": ["a"] * 201}}, "at most 200 columns"),
    ("x.xlsx", {"sheet": {"rows": [["a"]] * 20_000}}, "at most 20000 rows"),
    ("x.xlsx", {"sheet": {"rows": [["a" * 32_001]]}}, "row 1, column 1: a text of 32001 characters"),
    ("x.xlsx", {"sheet": {"rows": [[float("nan")]]}}, "row 1, column 1: a number too large"),
    ("x.xlsx", {"sheet": {"rows": [[10 ** 400]]}}, "row 1, column 1: a number too large"),
    ("x.xlsx", {"sheet": {"rows": "abc"}}, "sheet.rows: a list of rows"),
    ("x.docx", {"document": {"blocks": [["p", "y" * 1_000_000]] * 6}}, "at most 5000000 characters"),
])
def test_a_wrong_form_is_said_in_words_that_say_where(name, form, said):
    with pytest.raises(ValueError, match="^scan to a file that cannot be made: ") as exc:
        actions.held_value({"name": "scan", "type": "attachment"}, {"name": name, **form})
    assert said in str(exc.value)


def test_as_many_cells_as_fit_are_counted_over_the_whole_file():
    assert "at most 400000 cells" in file_forms.problem("x.xlsx", "sheet", {"rows": [["a"] * 200] * 2001})


def test_the_built_file_counts_with_what_a_run_writes(world, monkeypatch):  # noqa: F811
    hub = world
    ref = filing(hub)
    approved(hub, making("    nova.change(ref, {'signed': {'name': 'x.docx', 'document': {'blocks': []}}})"))
    monkeypatch.setattr(actions, "MAX_FILES_BYTES", 100)
    _, st = run_it(hub, ref)
    assert st["state"] == "failed" and "of files in one run" in st["error"], st
    assert held(hub, ref) is None


@pytest.mark.parametrize("values, said", [
    ("{'name': 'x.docx', 'document': {'blocks': [['h3', 'a']]}}", "no kind of block 'h3'"),
    ("{'name': 'x.csv', 'sheet': {'header': ['a'], 'rows': input['params']}}", "a sheet is a .xlsx file"),
    ("{'name': input['name'], 'document': {'blocks': [['p', input['a']], ['table', ['a'], [[1, 2]]]]}}", "block 2 (table), row 1: 2 values"),
])
def test_the_check_says_a_wrong_form_before_it_runs(world, values, said):  # noqa: F811
    found = problems(world, making(f"    nova.change(ref, {{'signed': {values}}})"))
    assert said in " ".join(found), found


def test_the_check_says_nothing_of_what_the_code_works_out():
    import ast
    code = ("a = {'name': n + '.docx', 'document': {'title': t, 'blocks': [['h1', t], *rest, [k, v], ['table', head, [r for r in rows]]]}}\n"
            "b = {'name': 'x.xlsx', 'sheet': {'header': head, 'rows': [[1, x], row]}}\n"
            "c = {'name': 'a person', 'sheet': 'of paper'}\n")
    assert file_forms.written(ast.parse(code)) == []


READ = """def run(input, nova):
    p = input['params']
    ref = p.get('source') or input['record']['ref']
    return {'output': {'said': str([nova.table(ref, 'scan'), nova.table(ref, 'scan', 2)])}}
"""


def test_an_action_reads_a_table_of_a_file_it_may_open(world):  # noqa: F811
    hub = world
    ref = filing(hub, data=office_write.docx("", [("table", ["a", "b"], [["1", ""]])]))
    scan = hub.add_file(M(hub, "liam"), "Filing", office_write.docx("", [("table", ["a", "b"], [["1", ""]])]), "scan.docx")
    ref = "Filing/" + hub.create_record(M(hub, "liam"), "Filing", {"title": "B", "scan": scan})["id"]
    approved(hub, copying(code=READ))
    run, st = run_it(hub, ref)
    assert st["state"] == "done", st
    assert run["ctx"]["copy"]["said"] == "[[['a', 'b'], ['1', '']], None]"


def test_a_table_is_opened_by_the_rules_a_file_is(world, monkeypatch):  # noqa: F811
    hub = world
    data = office_write.docx("", [("table", ["a"], [["1"]])])
    ref = filing(hub, data=data)

    def asked(definition, who="liam"):
        block = actions.OwnBlock(actions.parse(definition), 1)
        block.follows = hub.reach(None).follows(ref)
        step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
        clock = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
        cause = hub.track.append(M(hub, who), "test.clicked", "")
        return asks.Asks(hub, block, step, ref, clock, cause)("table", {"ref": ref, "field": "scan", "n": 1})

    assert asked(copying()) == [["a"], ["1"]]
    with pytest.raises(sandbox.Refused, match="does not name"):
        asked(copying(reads=[], asks={}))
    off_the_list(hub, monkeypatch, "Filing", "liam")
    try:
        got = asked(copying())
    except sandbox.Refused as exc:
        got = str(exc)
    assert got is None or "may not" in got, got


def test_the_table_of_what_is_no_word_or_excel_file_is_refused(world):  # noqa: F811
    hub = world
    ref = filing(hub)
    approved(hub, copying(code=READ))
    _, st = run_it(hub, ref)
    assert st["state"] == "failed" and "the file cannot be read" in st["error"], st


def test_rows_of_a_word_table_through_what_wraps_them():
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    cell = lambda t: f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>"
    inner = f"<w:tbl><w:tr>{cell('in')}</w:tr></w:tbl>"
    body = (f"<w:tbl><w:tr>{cell('a')}<w:sdt><w:sdtContent>{cell('b')}</w:sdtContent></w:sdt></w:tr>"
            f"<w:tr><w:tc>{inner}<w:p/></w:tc></w:tr></w:tbl>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    assert filetext.table_of(out.getvalue(), "x.docx", 1) == [["a", "b"], [""]]
    assert filetext.table_of(out.getvalue(), "x.docx", 2) == [["in"]]
    with pytest.raises(ValueError, match=".docx or an Excel"):
        filetext.table_of(out.getvalue(), "x.pdf", 1)


def test_more_than_is_read_of_a_table_is_refused(monkeypatch):
    data = office_write.xlsx("S", ["a"], [["b"], ["c"]])
    monkeypatch.setattr(filetext, "MAX_SHEET_ROWS", 2)
    with pytest.raises(ValueError, match="over 2 rows"):
        filetext.table_of(data, "x.xlsx", 1)
    with pytest.raises(ValueError, match="over 2 rows"):
        filetext.table_of(office_write.docx("", [("table", ["a"], [["b"], ["c"]])]), "x.docx", 1)


def test_a_record_it_makes_holds_the_file_it_described(world):  # noqa: F811
    hub = world
    ref = filing(hub)
    made = ("def run(input, nova):\n    return {'create': [{'type': 'Filing', 'data': {'title': 'Made', "
            "'scan': {'name': 'l.xlsx', 'sheet': {'header': ['a'], 'rows': [[1]]}}}}]}\n")
    approved(hub, copying(writes={"create": ["Filing"]}, code=made))
    _, st = run_it(hub, ref, writes=False)
    assert st["state"] == "done", st
    new = next(r for r in hub.records.search("Filing", limit=None) if r["title"] == "Made")
    assert filetext.table_of(hub.db.get_file(new["scan"]["blob"])[0], "l.xlsx", 1) == [["a"], ["1"]]


def test_a_built_file_of_a_kind_the_field_does_not_take_is_refused(world):  # noqa: F811
    hub = world
    ref = filing(hub)
    approved(hub, making("    nova.change(ref, {'signed': {'name': 'x.xlsx', 'sheet': {'header': ['a']}}})"))
    _, st = run_it(hub, ref)
    assert st["state"] == "failed" and "is not a kind of file it takes" in st["error"], st


def test_nothing_is_built_for_a_field_that_is_not_a_file():
    got = actions.held_value({"name": "title", "type": "string"}, {"name": "x.docx", "document": {"blocks": []}})
    assert not actions.has_bytes(got)
