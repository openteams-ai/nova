"""The module's tests of the rows a fill adds to a table, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
from test_sbir_rows import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture
from test_sbir_rows import MORE, PLAN, answering, cells

kept_here(globals())


def test_the_rows_are_added_and_what_was_left_out_of_them_is_said_in_the_document(sub, monkeypatch):
    h, ref = sub
    answering(h, monkeypatch, [*MORE, "task_2 | See www.example.org | 1 |"])
    fill_loop(h, ref)
    page = package_docs(h, ref)[PLAN]
    tasks = cells(h, page)[0]
    assert [r[0] for r in tasks[1:]] == ["Build the buoy", "Float it in the tank", "Moor it in the harbour", "Read a winter of data", "Write the report"]
    said = [c["text"] for c in file_comments(h, page)]
    assert any("a row for this table was left out" in t and "holds a web address" in t and "www." not in t for t in said), said
    assert any("DOC-99" in t and "not shown" in t for t in said), said
