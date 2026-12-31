"""A list and a number on a record's page, in headless Chrome (issue #766): the list is dragged onto the page on the canvas with the
pointer, the number is placed with the keyboard alone, and after approval both are on a record's page with the records that point at
it.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest

import specs
from conftest import M
from test_screen_canvas import BERTH
from test_screen_canvas_in_browser import SHOWN_SCREEN, VIEWED, approve_screen, kept, marked, press, propose, still, done
from test_screens import put
from test_type_form_in_browser import opened

pytestmark = pytest.mark.integration   # a browser

STAY = {"id": "Stay", "label": "Stay", "plural": "Stays", "key": "STAY", "scheme": "drawings", "title": "{name}",
        "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                  {"name": "berth", "label": "Berth", "type": "reference", "target": "Berth"}]}


def test_a_list_and_a_number_are_placed_and_after_approval_are_on_a_record(hub):
    # whoever makes the screen reads berths, so the canvas has one to draw it for
    put(hub, "type", {**BERTH, "scheme": "drawings"})
    put(hub, "screen", {**SHOWN_SCREEN, "tab": [{"label": "Main", "fields": ["name"]}]})
    put(hub, "type", {**VIEWED, "scheme": "drawings"})
    put(hub, "type", STAY)
    rec = hub.create_record(M(hub, "amara"), "Berth", {"name": "North 4"})
    hub.create_record(M(hub, "amara"), "Stay", {"name": "Sarah Martin", "berth": f"Berth/{rec['id']}"})
    with opened(hub) as tab:
        tab.go("/define/screens/berth-view/edit")
        tab.until('document.querySelector("#dz-status .done")')
        still(tab)
        tab.drop('.dz-palette [data-kind="widget:list"]', marked(tab, "Name"))
        tab.until('document.getElementById("dz-w-type")?.value === "Stay" && document.getElementById("dz-w-via").value === "berth"')
        tab.until('document.querySelector("#dz-canvas .scr-listed")?.textContent.includes("Sarah Martin") '
                  '&& document.querySelector("#dz-status .done")')
        done(tab)
        tab.run("""document.querySelector('.dz-palette [data-kind="widget:number"]').focus()""")
        press(tab, "Enter")
        tab.until('document.querySelector("#dz-canvas .stat")?.textContent === "1" && document.querySelector("#dz-status .done")')
        done(tab)
        propose(tab)
    entries = kept(hub, "berth-view")["tab"][0]["fields"]
    assert [x if isinstance(x, str) else (x["widget"], x["type"], x["via"]) for x in entries] == [
        ("list", "Stay", "berth"), "name", ("number", "Stay", "berth")]
    approve_screen(hub, "berth-view")
    with opened(hub) as tab:
        tab.go(f"/records/Berth/{rec['id']}", "amara")
        said = tab.run('[...document.querySelectorAll("main .scr-listed")].map((v) => v.innerText)')
        assert "Sarah Martin" in said[0] and said[1].split() == ["Number", "of", "stays", "1"]
