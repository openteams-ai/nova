"""A submission's tables grow to the items the sources hold (#229): the analyst agent fills the rows a table of its template has and gives each
further item as a line of ``rows``, and the write that follows its step adds them, with the fields, as plain rows of the draft. Which
table is a list, and what a new row is, is document control's (``tests/test_dms_word_rows.py``). The template, the topics and the
company are invented; the model is the stand-in."""
import json

import pytest

from nova.fields import ONCE
from test_dms_templates import document_xml, dotx, para, sdt
from test_dms_word_rows import field, row, table, words
from test_openteams_sbir import AGENT, OVERLAY, _fielded_documents, firm, history_comments, package_docs, read  # noqa: F401 - firm is a fixture
from test_openteams_sbir_left_blank import LETTER, WHEN, WHY, guarded, shown, write
from test_openteams_sbir_rw_fill import _module, file_comments
from test_openteams_sbir_submission import accepted_defined, comments_on, fill_loop, pf, states_of  # noqa: F401

PLAN = "Approach"
TASKS = {"task_1": "Build the buoy", "months_1": "2", "task_2": "Float it in the tank", "months_2": "1"}
MORE = ["task_2 | Moor it in the harbour | 3 |", "task_2 | Read a winter of data [[DOC-99]] | 4 |", "task_2 | Write the report | 1 |"]


def _with_tables(h, ref):
    """The fielded template's two documents, a letter needed only at times that has a table, and a page with a table of tasks (two rows)
    and one of risks (one row)."""
    from dmstree import doc
    _fielded_documents(h, ref)
    doc(h, "priya", LETTER, ref, ("Letter.dotx", dotx(
        para("Partner: ", sdt(21, "partner", "Partner")), table(row(words("Part of the work"), words("Hours")), row(field(22, "part_1"), field(23, "hours_1"))))), needed_when=WHEN)
    lines = [row(field(30 + 3 * i, f"task_{i}"), field(31 + 3 * i, f"months_{i}"), field(32 + 3 * i, f"signed_by_{i}", "Signed by")) for i in (1, 2)]
    doc(h, "priya", PLAN, ref, ("Approach.dotx", dotx(
        para("Aim: ", sdt(20, "aim", "Aim")), table(row(words("Task"), words("Months"), words("Approval"), pr="<w:tblHeader/>"), *lines),
        para("What may go wrong"), table(row(words("Risk"), words("What is done")), row(field(50, "risk_1"), field(51, "answer_1"))))))


@pytest.fixture
def sub(firm):  # noqa: F811
    """One submission, made and waiting for the analyst agent."""
    return firm, accepted_defined(firm, build=_with_tables)["DEMO-C01-01"]


def answering(h, monkeypatch, rows, blank=True):
    """The stand-in analyst that answers the page's tasks as :data:`TASKS` and gives ``rows`` (or what ``rows(ctx)`` gives) with them, and,
    with ``blank``, leaves the letter blank. The chunks it was shown."""
    real, seen = h.pack.standins["openteams-sbir-fill"], []

    def standin(ctx):
        out, chunk = real(ctx), ctx["context"]["provider:dms-next-to-fill"]
        seen.append(chunk)
        if blank and chunk.get("needed_when"):
            return {**out, "answer": {"fields": [], "notes": [], "gaps": "", "left_blank": WHY}}
        if "task_2" not in (chunk.get("tags") or []):
            return out
        lines = [f"{t} | {TASKS[t]}" if (t := line.split(" |")[0]) in TASKS else line for line in out["answer"]["fields"]]
        return {**out, "answer": {**out["answer"], "fields": lines, "rows": rows(ctx) if callable(rows) else rows}}
    monkeypatch.setitem(h.pack.standins, "openteams-sbir-fill", standin)
    return seen


def cells(h, docref) -> list[list[list[str]]]:
    """The words of the cells of each table of a document, row by row."""
    lib = next(m for m in h.pack.modules if m.id == "dms").module.lib
    xml = document_xml(h.db.get_file(read(h, docref)["file"]["blob"])[0])
    return [[[lib.word_controls._plain(xml[a:b]) for a, b in r.cells] for r in t] for t in lib.word_rows._tables(xml)]


def to_the_plan(h, ref) -> str:
    """The submission's chunks passed over, marked, until the page with the tables is the next one: its document."""
    page = package_docs(h, ref)[PLAN]
    for _ in range(6):
        if shown(h, ref)["document"] == page:
            return page
        write(h, ref, {"fields": [], "by_kind": "agent"})
    raise AssertionError("the page with the tables is never a chunk")


def answer(h, ref, rows, **more) -> dict:
    tags = shown(h, ref)["tags"]
    fields = [f"{t} | {TASKS.get(t, 'A plain answer.')}" if not t.startswith("signed") else f"{t} |" for t in tags]
    return {"fields": fields, "notes": ["signed_by_1, signed_by_2 | decision | Who signs?"], "rows": rows, **more}


# ------------------------------------------------------------------------------------------------------------- the whole way
def test_a_table_of_two_rows_grows_to_the_five_items_the_analyst_gives_and_nothing_else_does(sub, monkeypatch):
    """Undo: leave ``rows`` out of the write step's params, or out of ``act_fill_document``, and the table keeps its two rows."""
    h, ref = sub
    seen = answering(h, monkeypatch, MORE)
    fill_loop(h, ref)
    (chunk,) = [c for c in seen if "task_2" in (c.get("tags") or [])]
    assert chunk["tables"] == ["task_2: Task | Months | Approval (2 rows; at most 18 more)", "risk_1: Risk | What is done (1 row; at most 19 more)"]
    page = package_docs(h, ref)[PLAN]
    tasks, risks = cells(h, page)
    mark = "{REQUIRES INPUT}"
    assert tasks == [["Task", "Months", "Approval"], ["Build the buoy", "2", mark], ["Float it in the tank", "1", mark], ["Moor it in the harbour", "3", mark],
                     ["Read a winter of data", "4", mark], ["Write the report", "1", mark]]
    assert len(risks) == 2                                                                 # nothing to add: as the template drew it
    xml = document_xml(h.db.get_file(read(h, page)["file"]["blob"])[0])
    assert "<w:ins" not in xml and "[[" not in xml                                         # plain rows, not tracked ones, and no citation in them
    assert states_of(h, ref)[(PLAN, "task_2.row4")] == "filled" and states_of(h, ref)[(PLAN, "signed_by_2.row4")] == "marked"
    (said,) = [c for c in history_comments(h, page, "priya") if "Added 3 rows" in c]
    assert "Added 3 rows to the table of Task, Months and Approval." in said
    assert pf(h).still_filled(h, page, read(h, page))["task_2.row3"] == {"from": "", "by": h.member(AGENT)["name"]}   # the agent's, as the others are
    assert any("DOC-99" in c["body"] for c in comments_on(h, ref))                         # cited, and never shown to it
    letter = package_docs(h, ref)[LETTER]
    assert read(h, letter)["left_blank"] and cells(h, letter) == []                        # left blank: it holds nothing of the form


def test_with_no_item_beyond_the_rows_the_table_is_as_the_fields_alone_make_it(sub, monkeypatch):
    h, ref = sub
    answering(h, monkeypatch, [])
    fill_loop(h, ref)
    assert [len(t) for t in cells(h, package_docs(h, ref)[PLAN])] == [3, 2]
    assert not [c for c in history_comments(h, package_docs(h, ref)[PLAN], "priya") if "row" in c]


# ------------------------------------------------------------------------------------------------------------- a row that is wrong
def test_each_wrong_row_is_told_to_an_agent_once_and_to_a_person_as_any_other_problem(sub):
    """Undo: leave the rows out of ``guard_fill``, or the ONCE mark off, and this fails."""
    h, ref = sub
    to_the_plan(h, ref)
    agent = {"id": AGENT, "kind": "agent"}
    found = lambda rows, by=agent: guarded(h, ref, answer(h, ref, rows), by=by)   # noqa: E731
    assert found([]) == found("") == found(None) == found(MORE) == []
    for bad, why in (("task_2 | Moor it", "of task_2 has 1 cell, and the table has 3: Task | Months | Approval"),
                     ("nothing | a | b | c", "is for no table that takes more rows here"), ("a row of words", "does not read: a line of rows is TAG | cell | cell"),
                     ("task_2 | Moor it | TBD |", "holds a placeholder"), ("task_2 | See https://example.org | 1 |", "holds a web address or HTML"),
                     ("task_2 | " + "w" * 1001 + " | 1 |", "has a cell of more than 1000 characters"),
                     ("task_2 | Moor it | 3 | Ana Roy", "signs or certifies in somebody's name: leave the cell under Approval empty"),
                     ("task_2 | build the BUOY | 2 |", "says what another row of the table says")):
        (one,) = found([bad])
        assert one.startswith(ONCE + "rows: the row “") and why in one, bad
        assert len(one) < 260
    many = found([f"task_2 | Item {n}" for n in range(9)])
    assert len(many) == 5 and many[-1] == ONCE + "rows: 5 more are wrong too"
    (one,) = found(["task_2 | Moor it"], by={"id": "chloe", "kind": "person"})
    assert one.startswith("rows: the row ")
    assert "either filled or left blank" in guarded(h, ref, {"left_blank": WHY, "rows": MORE})[0 if shown(h, ref).get("needed_when") else 1]


def test_an_agent_told_what_is_wrong_with_a_row_may_put_it_right(sub, monkeypatch):
    h, ref = sub
    told = []

    def rows(ctx):
        told.append(ctx["step"].get("instructions") or "")
        return MORE if "rows: the row" in told[-1] else ["task_2 | Moor it in the harbour"]
    answering(h, monkeypatch, rows)
    fill_loop(h, ref)
    assert len(told) == 2 and "has 1 cell, and the table has 3" in told[1] and ONCE not in told[1]
    assert len(cells(h, package_docs(h, ref)[PLAN])[0]) == 6


def test_a_row_still_wrong_is_left_out_and_named_and_costs_no_other_row_and_no_field(sub, monkeypatch):
    """Refused once, then taken: the good rows and the words go in, the wrong row is named in a comment at the table (one of no table of
    the document, on the submission), and it names nobody. Undo: give up on all of them over one, or leave the comment out."""
    h, ref = sub
    answering(h, monkeypatch, [MORE[0], "task_2 | Ask @priya | see www.example.org |", "elsewhere | a | b", MORE[2]])
    fill_loop(h, ref)
    page = package_docs(h, ref)[PLAN]
    assert [r[0] for r in cells(h, page)[0][1:]] == ["Build the buoy", "Float it in the tank", "Moor it in the harbour", "Write the report"]
    (said,) = [c["text"] for c in file_comments(h, page) if "a row for this table was left out" in c["text"]]
    assert said.startswith("Please check: ") and "Ask priya" in said and "holds a web address" in said and "@" not in said and "www." not in said
    (said,) = [c for c in comments_on(h, ref) if "Rows left out" in c["body"]]
    assert "a | b" in said["body"] and "is for no table that takes more rows here" in said["body"] and said["outside"]


def test_no_more_than_twenty_rows_and_never_the_same_rows_twice(sub):
    """A second answer finds the table grown, and the round of changes after the score writes fields alone, an added one among them. Undo: let a table
    that has grown grow again (``_growing``) and the table of risks, which has room, takes the row a second time."""
    h, ref = sub
    page = to_the_plan(h, ref)
    got = write(h, ref, {**answer(h, ref, [*(f"task_2 | Item {n} | 1 |" for n in range(30)), "risk_1 | Ice | Tow it in"]), "by_kind": "agent", "agent": h.member(AGENT)["name"]})
    assert got["rows"] == 19 and [len(t) for t in cells(h, page)] == [21, 3] and "added 19 row(s) to its tables" in got["summary"]
    (said,) = [c["text"] for c in file_comments(h, page) if "left out" in c["text"]]
    assert "is one too many: the table takes at most 18 more" in said and "And 8 more." in said
    lib = next(m for m in h.pack.modules if m.id == "dms").module.lib
    twice = [{"table": name, "cells": ["Ice", "Tow it in"]} for name in ("risk_1", "risk_1.row2")]       # by its old name, and by its last row's now
    again = pf(h).fill_document(h, h.member("priya"), page, read(h, page), {}, rows=twice)
    assert again["rows"] == 0 and pf(h).tables_shown(h, read(h, page), ["risk_1"]) == [] and [len(t) for t in cells(h, page)] == [21, 3]
    done = lib.scores.change_fields(h, h.member("priya"), page, {"task_2.row3": "Item 0, in the tank"}, by=h.member(AGENT)["name"])
    assert done == {"changed": ["task_2.row3"], "refused": []}
    assert cells(h, page)[0][3][0] == "Item 0, in the tank" and len(cells(h, page)[0]) == 21


# ------------------------------------------------------------------------------------------------------------- the words
def test_rows_of_reads_a_table_and_a_cell_for_each_bar_and_takes_the_citations_out():
    rows_of = _module().rows_of
    assert rows_of(["- task_2 | Moor it [[DOC-12]] | 3 [[DOC-12]] [[DOC-31]] |", "", "| task_2 | a | b |", "no bar", "two words | a"]) == (
        [{"table": "task_2", "cells": ["Moor it", "3", ""], "cited": ["DOC-12", "DOC-31"]}, {"table": "task_2", "cells": ["a", "b", ""], "cited": []}],
        ["no bar", "two words | a"])
    assert rows_of("task_2 | a\ntask_2 | b")[0] == [{"table": "task_2", "cells": [w], "cited": []} for w in "ab"]


def test_the_skill_asks_for_a_row_for_each_item_and_no_padding_and_the_write_s_words_say_rows_are_added(firm):  # noqa: F811
    """Undo: take the paragraph out of the skill, or the rows out of ``UNREAD``, and this fails."""
    skill = json.loads((OVERLAY / "skills" / "openteams-sbir-fill.json").read_text())
    text = " ".join(skill["instructions"])
    for say in ("has one row for each item the sources support, however many rows the template drew", "Never put a list in one cell. Never pad:"):
        assert say in text
    assert [o["name"] for o in skill["output"]] == ["fields", "rows", "notes", "gaps", "figures", "left_blank"]
    unread = firm.pack.guards["openteams-sbir-fill"].__globals__["scripts"].sbir_hooks.UNREAD["openteams.sbir-fill-document"]
    assert "rows" in unread["params"] and "plain rows, not tracked changes" in unread["words"]
