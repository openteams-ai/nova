"""The rows a form shows (#774): a table shows what it holds and an Add button, never rows nobody asked for. The new row is
drawn once, marked, for a browser without scripts; the script takes it out and adds it when it is asked for
(tests/test_form_rows_in_browser.py)."""

import re

import pytest

from conftest import M
from test_rules import _type
from test_web import call, server, token  # noqa: F401 - server is a fixture

CRATE = '''id = "Crate"
key = "CRT"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "parts"
label = "Parts"
type = "table"
max_rows = 3
help = "what is packed in it"
[[field.column]]
name = "part"
label = "Part"
required = true
row_key = true
[[field.column]]
name = "checked"
label = "Checked"
type = "boolean"
[[field]]
name = "trips"
label = "Trips"
type = "table"
[[field.column]]
name = "checked"
label = "Arrived"
type = "boolean"
[[field.column]]
name = "where_to"
label = "Where to"
'''


@pytest.fixture
def crates(hub):
    _type(hub, CRATE, "Crate")
    return hub


def _crate(hub, **data) -> str:
    return f"Crate/{hub.create_record(M(hub, 'amara'), 'Crate', {'title': 'Spares', **data})['id']}"


def _grid(page: str, name: str) -> str:
    return re.search(rf'<fieldset class="grid[^>]*data-grid="{name}".*?</fieldset>', page, re.S).group(0)


def _rows(grid: str) -> list[str]:
    """The rows the script leaves in the table: not the new one."""
    return re.findall(r"<tr>(.*?)</tr>", grid.split("<tbody", 1)[1], re.S)


def test_a_new_record_s_table_has_no_row_and_says_what_it_is_for(crates, server):  # noqa: F811
    form = call(server, "GET", "/records/Crate/new", token(crates, "amara"))[1]
    parts, trips = _grid(form, "parts"), _grid(form, "trips")
    for grid in (parts, trips):
        assert _rows(grid) == [] and grid.count("data-grid-new=") == 1 and 'class="grid none"' in grid
        assert '<button type="button" class="btn secondary" data-grid-add hidden>Add a row</button>' in grid
    assert '<small class="help">What is packed in it. A row with no part is dropped.</small>' in parts and "grid-none" not in parts
    assert '<p class="grid-none">Nothing here yet. A row holds: Arrived, Where to.</p>' in trips   # no help: what a row holds


def test_a_filled_table_shows_no_more_rows_than_it_holds(crates, server):  # noqa: F811
    ref = _crate(crates, parts=[{"part": "Lid"}, {"part": "Seal"}])
    grid = _grid(call(server, "GET", f"/records/{ref}?edit=1", token(crates, "amara"))[1], "parts")
    assert [re.search(r'value="(\w+)"', r).group(1) for r in _rows(grid)] == ["Lid", "Seal"]
    assert 'class="grid"' in grid and grid.count('data-grid-new="2"') == 1 and 'name="parts.3.part"' not in grid


def test_without_the_script_a_row_is_added_each_time_until_the_table_is_full(crates, server):  # noqa: F811
    amara = token(crates, "amara")
    ref = _crate(crates)
    for n, part in enumerate(["Lid", "Seal", "Strap"]):
        grid = _grid(call(server, "GET", f"/records/{ref}?edit=1", amara)[1], "parts")
        new = grid.split(f'<tr data-grid-new="{n}">', 1)[1]
        assert f'name="parts.{n}.part"' in new and "<template>" not in grid   # it is there to be filled in
        assert "Save, then edit again, to add another." in grid
        held = [(f"parts.{i}.part", r["part"]) for i, r in enumerate(crates.records.read(*ref.split("/")).get("parts") or [])]
        code, _ = call(server, "POST", f"/records/{ref}/edit", amara, form=[
            ("title", "Spares"), ("parts", "rows"), *held, (f"parts.{n}.part", part)])
        assert code == 303
    assert [r["part"] for r in crates.records.read(*ref.split("/"))["parts"]] == ["Lid", "Seal", "Strap"]
    grid = _grid(call(server, "GET", f"/records/{ref}?edit=1", amara)[1], "parts")
    assert len(_rows(grid)) == 3 and '<template><tr data-grid-new="3">' in grid and 'data-max="3"' in grid   # full: none to fill in


def test_rows_sent_with_a_number_left_out_are_the_rows_that_are_left(crates, server):  # noqa: F811
    """A row taken out on the page is not sent, and the others keep their numbers."""
    ref = _crate(crates, parts=[{"part": "Lid", "checked": True}, {"part": "Seal"}, {"part": "Strap"}])
    code, _ = call(server, "POST", f"/records/{ref}/edit", token(crates, "amara"), form=[
        ("title", "Spares"), ("parts", "rows"), ("parts.0.part", "Lid"), ("parts.0.checked", "true"), ("parts.2.part", "Strap"), ("parts.4.part", "Hinge")])
    assert code == 303
    assert [r["part"] for r in crates.records.read(*ref.split("/"))["parts"]] == ["Lid", "Strap", "Hinge"]
    code, _ = call(server, "POST", f"/records/{ref}/edit", token(crates, "amara"), form=[("title", "Spares"), ("parts", "rows")])
    assert code == 303 and not crates.records.read(*ref.split("/")).get("parts")   # every one taken out
