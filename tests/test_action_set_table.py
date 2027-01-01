"""An action that sets a record's table: its rows are a record's, a reference in a cell written as a record writes one. (``coerce`` reads
a table that is an action's output, whose cells are plain; a record's rows are checked by the write.)"""
from nova.actions import held_value
from nova.fields import normalize

COLUMN = normalize({"name": "task", "label": "Task", "type": "reference", "target": ["Task"]})
ROWS = {"name": "made", "label": "Made", "type": "table", "columns": [COLUMN]}   # (as a record type holds its table)


def test_rows_with_a_reference_are_set_as_they_are():
    rows = [{"task": {"reference": "Task/1"}}]
    assert held_value(ROWS, rows) == rows
