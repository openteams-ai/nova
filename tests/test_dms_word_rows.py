"""Rows added to a table of a Word document (``modules/dms/lib/word_rows.py``) and to the documents of a package
(``package_fields.fill_document`` with ``rows``): a table that is a list of items grows by one row for each item, in the look of its last row,
and a row that is wrong is refused in words. Every file is built in code and every word is invented."""
import re
from pathlib import Path

import pytest

from conftest import M
from dmslib import filecomments
from dmstree import doc, package, read, ref, release, space, template
from test_dms_next_to_fill import pf, run_on
from test_dms_required_fields import DEF_HEAD, MARK, XLSX_TYPE, dlib, dms, file_of  # noqa: F401 - dms is a fixture
from test_dms_templates import PLACEHOLDER, document_xml, docx, dotx, para, sdt
from nova import pack as packmod

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


# ----------------------------------------------------------------------------------------------------------- tables built in code
def words(text: str) -> str:
    return f"<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{text}</w:t></w:r></w:p>"


def field(i: int, tag: str, alias: str = "", kind: str = "rich", ppr: str = "", shown: str = "Say it") -> str:
    """A paragraph that holds one fill-in field and nothing else, as a template's table cell has it."""
    return f"<w:p>{ppr}{sdt(i, tag, alias or tag.replace('_', ' ').capitalize(), kind, shown)}</w:p>"


def cell(content: str, pr: str = "") -> str:
    return f'<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/>{pr}</w:tcPr>{content}</w:tc>'


def row(*cells: str, pr: str = "") -> str:
    return f"<w:tr>{f'<w:trPr>{pr}</w:trPr>' if pr else ''}{''.join(c if c.startswith('<w:tc>') else cell(c) for c in cells)}</w:tr>"


def table(*rows: str) -> str:
    return '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/></w:tblPr><w:tblGrid/>' + "".join(rows) + "</w:tbl>"


HEAD = row(words("Task"), words("Months"), pr="<w:tblHeader/>")


def tasks(n: int = 2, first: int = 1) -> list[str]:
    return [row(field(first + 2 * i, f"task_{i + 1}", f"Task {i + 1}"), field(first + 2 * i + 1, f"months_{i + 1}", f"Months {i + 1}"))
            for i in range(n)]


def body(*parts: str) -> str:
    """The XML of a document that holds ``parts``."""
    return document_xml(docx(*parts))


def shown(lib, xml: str) -> list[list[str]]:
    """The words of each cell of each row of the body's tables, a row a list."""
    return [[lib.word_controls._plain(xml[a:b]) for a, b in r.cells] for t in lib.word_rows._tables(xml) for r in t]


# --------------------------------------------------------------------------------------------------------------- which tables are lists
def test_a_list_is_a_row_of_headings_over_rows_that_are_all_fields_and_a_form_of_labels_is_none(lib):
    """Undo: take a row with words of its own for an item (the ``words`` check of ``_read``) and the form is a list."""
    form = table(row(words("Detail"), words("Entry")), row(words("Client"), field(1, "client")), row(words("Theme"), field(2, "theme")))
    assert lib.word_rows.lists(body(form, para("Tasks"), table(HEAD, *tasks(2, 10)))) == [
        {"columns": ["Task", "Months"], "rows": [["task_1", "months_1"], ["task_2", "months_2"]]}]
    assert lib.word_rows.lists(body(table(*tasks(2)))) == []                           # no headings: nothing says what a row is
    assert lib.word_rows.lists(body(para("Name: ", sdt(1, "name", "Name")))) == []


def test_a_row_with_words_of_its_own_ends_the_list_and_the_headings_are_found_above_it(lib):
    """A total under the items, and rows the template has named above them. Undo: give up on the first row above that is no heading
    (``_heading``) and the second table is no list."""
    total = table(HEAD, *tasks(1), row(words("Total"), field(9, "total")))
    named = table(row(words("Volume"), words("Writer")), row(words("Cost volume"), field(20, "cost_writer")), row(field(21, "other"), field(22, "other_writer")))
    got = lib.word_rows.lists(body(total, named))
    assert [t["rows"] for t in got] == [[["task_1", "months_1"]], [["other", "other_writer"]]]
    assert got[1]["columns"] == ["Volume", "Writer"]
    xml, _ = lib.word_rows.add_row(body(total), "task_1", ["Dock the buoy", "2"])
    assert [r[0] for r in shown(lib, xml)] == ["Task", "Say it", "Dock the buoy", "Total"]        # above the total


@pytest.mark.parametrize("rows, why", [
    ([row(words("Task"), field(1, "h"), pr="<w:tblHeader/>")], "is a heading, which is repeated on each page"),
    ([HEAD, row(cell(field(1, "h"), "<w:vMerge/>"), field(2, "b"))], "has cells merged with those of other rows"),
    ([HEAD, row(field(1, "h"), words("Fixed words"))], "has words of its own (“Fixed words”), so it is not one of a list"),
    ([HEAD, row(field(1, "h") + "<w:p><w:r><w:t>and more</w:t></w:r></w:p>", field(2, "b"))], "has words of its own (“and more”), so it is not one of a list"),
    ([HEAD, row(field(1, "h"), field(2, "b") + field(3, "c"))], "has a cell that holds something other than one fill-in field"),
    ([HEAD, row(field(1, "h"), field(2, "b", kind="picture"))], "has a cell that holds something other than one fill-in field"),
    ([HEAD, row(field(1, "h"), "<w:p><w:r><w:drawing/></w:r></w:p>")], "has a cell that holds something other than one fill-in field"),
    ([HEAD, row(field(1, "h"), table(row(words("x"))) + "<w:p/>")], "holds another table"),
    ([HEAD, row(field(1, "h"), field(2, "b"), pr='<w:ins w:id="7" w:author="Ana Roy"/>')], "holds a tracked change that nobody has accepted or declined yet"),
    ([HEAD, row(field(1, "h"), field(2, "same")), row(field(3, "g"), field(4, "same"))], "repeats a field that is in another place too"),
    ([HEAD, f'<w:sdt><w:sdtPr/><w:sdtContent>{row(field(1, "h"), field(2, "b"))}</w:sdtContent></w:sdt>'], "is inside a field that holds whole rows or cells"),
])
def test_a_row_that_cannot_be_copied_is_no_item_and_is_refused_in_words(lib, rows, why):
    """Undo: take the check that gives each reason out of ``_read`` and its case fails."""
    xml = body(table(*rows))
    assert not any("h" in r for t in lib.word_rows.lists(xml) for r in t["rows"])
    with pytest.raises(lib.word_rows.RowError) as e:
        lib.word_rows.add_row(xml, "h", ["Dock the buoy", "2"])
    assert str(e.value) == why


def test_a_table_inside_another_or_in_a_text_box_is_left_alone(lib):
    inner = table(HEAD, *tasks(1))
    boxed = f"<w:p><w:r><w:pict><w:txbxContent>{inner}</w:txbxContent></w:pict></w:r></w:p>"
    for xml in (body(table(row(words("Plan"), inner + "<w:p/>"))), body(boxed)):
        assert lib.word_rows.lists(xml) == []
        with pytest.raises(lib.word_rows.RowError, match="cannot be found: the field is in no table|holds another table"):
            lib.word_rows.add_row(xml, "task_1", ["Dock the buoy", "2"])


# --------------------------------------------------------------------------------------------------------------- one row more
def test_a_new_row_has_the_look_of_the_row_above_it_and_fields_of_its_own(lib):
    """The height, the shading, the alignment and the run's type are the row's above; the placeholder's look and the mark's red are not. Every
    tag, title and id is its own. Undo: leave the tag (or the id) of the copy as it was and this fails."""
    ppr, height = '<w:pPr><w:jc w:val="right"/></w:pPr>', '<w:cantSplit/><w:trHeight w:val="400"/>'
    size = '<w:rPr><w:sz w:val="18"/></w:rPr>'
    last = row(cell(field(3, "task_2", "Task 2").replace(PLACEHOLDER, size), '<w:shd w:val="clear" w:fill="EEF"/>'), field(4, "months_2", "Months 2", ppr=ppr), pr=height)
    before = body(para("The plan"), table(HEAD, *tasks(1), last), para("After it"))
    xml, tags = lib.word_rows.add_row(before, "task_2", ["Dock & tie", "4"])
    assert tags == ["task_2.row3", "months_2.row3"] and [lib.word_rows.added_to(t) for t in tags] == ["task_2", "months_2"]
    assert shown(lib, xml) == [["Task", "Months"], ["Say it", "Say it"], ["Say it", "Say it"], ["Dock & tie", "4"]]
    new = lib.word_rows._tables(xml)[0][-1]
    made = xml[new.start:new.end]
    assert xml[:new.start] + xml[new.end:] == before                                     # nothing else changed
    assert height in made and 'w:fill="EEF"' in made and ppr in made and '<w:sz w:val="18"/>' in made
    assert "showingPlcHdr" not in made and "PlaceholderText" not in made
    controls = lib.word_controls.scan(xml)
    assert [c.alias for c in controls[-2:]] == ["Task 2 (row 3)", "Months 2 (row 3)"]
    ids = re.findall(r'<w:id w:val="(\d+)"/>', xml)
    assert len(ids) == len(set(ids)) == 6
    xml, tags = lib.word_rows.add_row(xml, "task_2.row3", ["Pack", "5"])                 # and one after it
    assert tags == ["task_2.row4", "months_2.row4"] and shown(lib, xml)[-1] == ["Pack", "5"]
    assert lib.word_controls.scan(xml)[-1].alias == "Months 2 (row 4)"


def test_an_empty_cell_is_marked_and_a_row_after_a_marked_one_is_not_red(lib):
    """Undo: write the words with the colour of the row above, or leave an empty cell empty, and this fails."""
    marked, _, _ = lib.word_controls.write_fields(body(table(HEAD, *tasks(1))), {}, mark=True)
    xml, tags = lib.word_rows.add_row(marked, "months_1", ["Dock the buoy", " "])
    states = {c.tag: (lib.word_controls.state(c), "FF0000" in xml[c.start:c.end]) for c in lib.word_controls.scan(xml)}
    assert states == {"task_1": ("marked", True), "months_1": ("marked", True), "task_1.row2": ("filled", False), "months_1.row2": ("marked", True)}


@pytest.mark.parametrize("label, then", [("2", "3"), ("2.", "3."), ("(2)", "(3)"), ("Task 9", "Task 10"), ("", "")])
def test_a_cell_that_counts_the_rows_goes_on_by_one(lib, label, then):
    """A cell with no field that only counts is no words of its own, and is not one of the columns to answer. Undo: leave the count as it was and this fails."""
    head = row(words("No."), words("Task"))
    xml = body(table(head, row(words("1"), field(1, "task_1")), row(words(label) if label else "<w:p/>", field(2, "task_2"))))
    assert lib.word_rows.lists(xml)[0]["columns"] == ["Task"]
    xml, _ = lib.word_rows.add_row(xml, "task_2", ["Dock the buoy"])
    assert shown(lib, xml)[-1] == [then, "Dock the buoy"]


def test_the_marks_of_one_place_are_not_copied(lib):
    """A comment, a bookmark and Word's own paragraph ids are of the row above alone (two of one id, and Word calls the file damaged).
    Undo: leave :data:`_OF_ONE_PLACE` or the comments' marks in the copy and this fails."""
    marks = ('<w:bookmarkStart w:id="3" w:name="here"/><w:commentRangeStart w:id="5"/>', '<w:commentRangeEnd w:id="5"/><w:r><w:commentReference w:id="5"/></w:r><w:bookmarkEnd w:id="3"/>')
    last = row(f'<w:p w14:paraId="0A0B0C0D" w14:textId="77777777">{marks[0]}{sdt(1, "task_1", "Task 1")}{marks[1]}</w:p>', field(2, "months_1"))
    xml, _ = lib.word_rows.add_row(body(table(HEAD, last)), "task_1", ["Dock the buoy", "2"])
    for once in ("bookmarkStart", "bookmarkEnd", "commentRangeStart", "commentRangeEnd", "w:commentReference", "w14:paraId", "w14:textId"):
        assert xml.count(once) == 1, once


def test_a_row_needs_a_cell_for_each_field_and_some_words(lib):
    xml = body(table(HEAD, *tasks(1)))
    for cells, why in ((["Dock the buoy"], "has 2 fields, and 1 cell was given"), (["a", "b", "c"], "has 2 fields, and 3 cells were given"),
                       ([" ", ""], "has nothing to say: every cell given is empty")):
        with pytest.raises(lib.word_rows.RowError, match=re.escape(why)):
            lib.word_rows.add_row(xml, "task_1", cells)
    with pytest.raises(lib.word_rows.RowError, match="the document has no field nothing"):
        lib.word_rows.add_row(xml, "nothing", ["a", "b"])
    long = body(table(HEAD, row(field(1, "t" * 60), field(2, "m"))))
    with pytest.raises(lib.word_rows.RowError, match="tag is too long"):                 # Word takes 64 characters in a tag
        lib.word_rows.add_row(long, "m", ["a", "b"])


# --------------------------------------------------------------------------------------------------------------- a package's documents
DEFINITIONS = [["task_2", "Task", "What is done.", None, "short text", "40 characters; 6 rows", None, "yes", "agent", None],
               ["months_2", "Months", "How long it takes.", None, "number", "1 to 12", None, "yes", "agent", None],
               ["owner_2", "Owner", "Who does it.", None, "short text", None, None, "yes", "person", None]]


def plan_doc(h, *parts, title: str = "Plan") -> tuple[str, str]:
    """A package that holds one Word document of ``parts``: ``(package ref, the document's)``."""
    pkg = package(h, "Buoy pack", space(h, "Work"))
    return ref(pkg), ref(doc(h, "sam", title, pkg, (f"{title}.docx", docx(*parts))))


def defined_plan(h) -> tuple[str, str]:
    """A package made from a template with :data:`DEFINITIONS`: a table of tasks, with a column a person answers."""
    t = template(h, "sam", "Buoy pack", space(h, "Templates"))
    book = dlib(h).xlsx_write.workbook([{"header": c} for c in DEF_HEAD], DEFINITIONS)
    h.update_record(M(h, "sam"), ref(t), {"field_definitions": h.add_file(M(h, "sam"), "Template", book, "definitions.xlsx", XLSX_TYPE)})
    lines = [row(field(1 + 3 * i, f"task_{i + 1}"), field(2 + 3 * i, f"owner_{i + 1}"), field(3 + 3 * i, f"months_{i + 1}")) for i in range(2)]
    doc(h, "sam", "Plan", t, ("Plan.dotx", dotx(table(row(words("Task"), words("Owner"), words("Months")), *lines))))
    release(h, ref(t))
    run = {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(t), "started_by": "sam"}
    params = {"template": ref(t), "where": ref(space(h, "Work")), "keeper": "sam", "title": "Buoys (invented)"}
    pkg = dlib(h).folders.act_use_template(h.engine, run, None, params, h.engine.automation_actor(run))["package"]
    return pkg, pf(h).package_documents(h, pkg)[0][0]


def add(h, pkg: str, docref: str, values: dict, rows: list, **kw):
    run = run_on(pkg)
    return pf(h).fill_document(h, h.engine.automation_actor(run), docref, read(h, docref), values, rows=rows, run_id=run["id"], **kw)


def rows_shown(h, docref: str) -> list[list[str]]:
    return shown(dlib(h), document_xml(file_of(h, docref)))


ANSWERS = {"task_1": "Build it", "months_1": "1", "task_2": "Float it", "months_2": "2"}
MORE = [{"table": "task_2", "cells": [t, str(i)]} for i, t in enumerate(("Test it", "Dock it", "Ship it"), 3)]


def test_the_chunk_says_which_of_its_tables_can_take_more_rows(dms):
    """Undo: leave ``tables`` out of the chunk (next_to_fill) or of the provider's answer and this fails."""
    h = dms
    pkg, _ = plan_doc(h, para("Name: ", sdt(90, "name", "Name")), table(HEAD, *tasks(2)))
    (t,) = pf(h).next_to_fill(h, pkg)["tables"]
    assert (t["name"], t["columns"], t["rows"], t["more"]) == ("task_2", ["Task", "Months"], [["task_1", "months_1"], ["task_2", "months_2"]], 18)
    show = lambda: h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))   # noqa: E731
    assert show()["tables"] == ["task_2: Task | Months (2 rows; at most 18 more)"]
    plain, _ = plan_doc(h, para("Name: ", sdt(1, "name", "Name")))
    assert "tables" not in pf(h).next_to_fill(h, plain) and "tables" not in h.pack.providers["dms-next-to-fill"](h.engine, run_on(plain), None, M(h, "sam"))


def test_a_table_parted_between_chunks_takes_its_rows_with_the_last_of_it(dms):
    """Undo: leave ``later`` off (``_shown_growing``) and a row could go in before the rows above it are filled."""
    h = dms
    pkg, docref = plan_doc(h, table(HEAD, *tasks(2)))
    first = pf(h).next_to_fill(h, pkg, limit=3)
    assert first["tables"][0]["later"] and pf(h).table_words(first["tables"]) == ["task_2: Task | Months (2 rows; the rest of it is shown later, and takes new rows then)"]
    good, bad = pf(h).sort_rows(h, read(h, docref), first["tables"], MORE[:1], ANSWERS)
    assert good == [] and bad[0][1] == "is for a table whose other rows are shown later: give it then"
    add(h, pkg, docref, {k: v for k, v in ANSWERS.items() if k != "months_2"}, [])
    then = pf(h).next_to_fill(h, pkg, limit=3)
    assert "later" not in then["tables"][0] and then["tables"] == pf(h).tables_shown(h, read(h, docref), ["months_2"])


def test_rows_are_added_with_the_fields_in_one_version_and_are_fields_from_then_on(dms):
    """Five items in a table of two rows. The new cells are in the digest, are said to come from the documents given and are not asked for
    again; the table takes no more. Undo: leave ``rows`` out of ``fill_document``, or their fields out of ``wrote``, and this fails."""
    h = dms
    pkg, docref = plan_doc(h, table(HEAD, *tasks(2)), para("After it"))
    versions = lambda: h.record_history(M(h, "sam"), docref)   # noqa: E731
    before = len(versions())
    got = add(h, pkg, docref, ANSWERS, [{**r, "from": ["DOC-12"]} for r in MORE], mark=True, source={"task_1": ["DOC-31"]}, by="Ana Roy", notes=[])
    assert (got["rows"], got["rows_left"], len(got["filled"]), got["marked"], got["left"]) == (3, [], 4, [], 0)
    assert rows_shown(h, docref) == [["Task", "Months"], ["Build it", "1"], ["Float it", "2"], ["Test it", "3"], ["Dock it", "4"], ["Ship it", "5"]]
    assert len(versions()) == before + 1
    assert dlib(h).template_check.file_problems(file_of(h, docref), "docx") == []
    said = pf(h).still_filled(h, docref, read(h, docref))
    assert said["task_2.row5"] == {"from": "DOC-12", "by": "Ana Roy"} and said["task_1"]["from"] == "DOC-31"
    assert len([v for v in versions() if "Added 3 rows to the table of Task and Months, from DOC-12." in (v.get("comment") or "")]) == 1
    assert "task_2.row4: Dock it" in pf(h).package_digest(h, pkg, current=docref)
    assert pf(h).next_to_fill(h, pkg) is None
    assert pf(h)._growing(file_of(h, docref), "docx", {}) == []                          # it has grown: never twice
    again = add(h, pkg, docref, {}, MORE)
    assert again["rows"] == 0 and len(again["rows_left"]) == 3 and len(rows_shown(h, docref)) == 6


def test_a_document_given_no_rows_is_what_a_fill_always_made(dms):
    h = dms
    pkg, docref = plan_doc(h, table(HEAD, *tasks(2)))
    made, _, _ = pf(h).fill_file(file_of(h, docref), "docx", ANSWERS)
    got = add(h, pkg, docref, ANSWERS, [])
    assert "rows" not in got and document_xml(file_of(h, docref)) == document_xml(made)


def test_a_wrong_row_is_named_with_why_and_costs_no_other(dms):
    """Undo: leave any check out of ``sort_rows`` and its row goes in."""
    h = dms
    pkg, docref = plan_doc(h, table(HEAD, *tasks(2)))
    tables = pf(h).next_to_fill(h, pkg)["tables"]
    given = [("nothing", ["a", "b"]), ("task_2", ["Dock it"]), ("task_2", ["", " "]), ("task_2", ["FLOAT  it", "2"]), ("TASK_2", ["Dock it", "4", ""]),
             ("task_2", ["dock it", "4"]), ("task_2", ["Ship it", ""])]
    good, bad = pf(h).sort_rows(h, read(h, docref), tables, [{"table": t, "cells": c, "cited": [n]} for n, (t, c) in enumerate(given)], ANSWERS)
    assert [(r["table"], r["cells"], r["cited"]) for r in good] == [("task_2", ["Dock it", "4"], [4]), ("task_2", ["Ship it", ""], [6])]
    assert [(r["cited"][0], why) for r, why in bad] == [
        (0, "is for no table that takes more rows here"), (1, "has 1 cell, and the table has 2: Task | Months"), (2, "has no words"),
        (3, "says what another row of the table says"), (5, "says what another row of the table says")]
    _, bad = pf(h).sort_rows(h, read(h, docref), tables, MORE[:1], {"task_1": "Build it"})
    assert bad[0][1] == "is one more in a table that still has an empty row: fill that one first"
    many = [{"table": "task_2", "cells": [f"Item {n}", "1"]} for n in range(20)]
    good, bad = pf(h).sort_rows(h, read(h, docref), tables, many, ANSWERS)
    assert len(good) == 18 and [why for _, why in bad] == ["is one too many: the table takes at most 18 more"] * 2
    got = add(h, pkg, docref, ANSWERS, many)                                             # given unsorted, the write holds to it too
    assert got["rows"] == 18 and [why for _, why in got["rows_left"]] == ["cannot be added: its table takes no such row"] * 2


@pytest.mark.parametrize("kind, text, limit", [
    ("text", "6 rows", {"rows": 6}), ("text", "40 characters; 6 rows", {"characters": 40, "rows": 6}), ("", "at most 1 row, 300 words", {"words": 300, "rows": 1}),
    ("number", "0 to 100; 6 rows", {"min": 0.0, "max": 100.0, "rows": 6}), ("date", "6 rows", {"rows": 6}), ("number", "at most 6", {"min": None, "max": 6.0}),
    ("text", "0 rows", "leaves its table no row"), ("text", "many; 6 rows", "is not a number of characters or words"), ("choice", "5; 6 rows", "takes no limit")])
def test_a_definitions_limit_may_say_how_many_rows_the_table_has(lib, kind, text, limit):
    """Undo: leave the rows out of ``field_definitions._limit`` and every one but the plain number fails."""
    got, why = lib.field_definitions._limit(kind, text)
    assert (got, why) == (limit, "") if isinstance(limit, dict) else got is None and limit in why


def test_a_definition_limits_the_rows_and_the_cells_and_keeps_a_persons_column_for_them(dms):
    """The template says six rows at most, twelve months at most, and that a person says who does the work: the column is not shown, its new
    cells are marked, and one comment says whose they are. Undo: take the rows of a definition's limit (or its person) out of ``_growing`` and this fails."""
    h = dms
    pkg, docref = defined_plan(h)
    chunk = pf(h).next_to_fill(h, pkg)
    assert pf(h).table_words(chunk["tables"]) == ["task_2: Task | Months (2 rows; at most 4 more)"]
    good, bad = pf(h).sort_rows(h, read(h, docref), chunk["tables"], [*MORE[:1], {"table": "task_2", "cells": ["Wait", "40"]}, {"table": "task_2", "cells": ["w" * 41, "3"]}], ANSWERS)
    assert len(good) == 1 and [why for _, why in bad] == ["does not fit: Months takes a number of at most 12, not 40.",
                                                         "does not fit: Task takes at most 40 characters, and this is 41."]
    got = add(h, pkg, docref, ANSWERS, good, mark=True, by="Ana Roy", notes=[])
    assert rows_shown(h, docref)[-1] == ["Test it", MARK, "3"] and got["person"] == ["Owner 2", "Owner 2 (row 3)"] and got["noted"] == 1
    assert pf(h).person_left(h, pkg) == 2                                                # an added cell has its column's definition
    said = [c["text"] for t in filecomments.threads(filecomments.comments_in(file_of(h, docref), "docx")) for c in t["comments"]]
    assert len(said) == 1 and said[0].startswith("The template says a person answers these fields.")


def test_an_added_cell_is_held_to_its_columns_words_in_a_packages_limits(dms):
    """Undo: look a field's limit up by its own tag alone (``_word_problems``) and an added row passes any length."""
    h = dms
    pkg, docref = plan_doc(h, table(HEAD, *tasks(1)))
    add(h, pkg, docref, {"task_1": "Build it", "months_1": "1"}, [{"table": "task_1", "cells": ["Test it in salt water twice", "2"]}])
    (problem,) = pf(h)._word_problems(h, pf(h).package_documents(h, pkg), {"task_1": 3})
    assert problem.startswith("Task 1 (row 2) in ") and "has 6 words, 3 more than the 3 it may have" in problem
