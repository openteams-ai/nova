"""The Details widget in headless Chrome (issue #766): put on a page on the canvas, its fields ticked, and after approval on a
record's page; twenty short fields fit on a computer's screen, and a phone has one column.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest

import specs
from conftest import M
from test_screen_canvas import BERTH, yard_of
from test_screen_canvas_in_browser import SHOWN_SCREEN, VIEWED, approve_screen, kept, propose, done
from test_screens import put
from test_type_form_in_browser import opened

pytestmark = pytest.mark.integration   # a browser

LABELS = """[...document.querySelectorAll("main .det dt")].filter((v) => v.offsetParent).map((v) => v.textContent)"""


def test_a_details_block_is_put_on_a_page_and_after_approval_is_on_a_record(hub):
    yard_of(hub, {**SHOWN_SCREEN, "tab": [{"label": "Main", "fields": ["name"]}]}, VIEWED)
    rec = hub.create_record(M(hub, "amara"), "Berth", {"name": "North 4", "depth": 3, "since": "2026-05-04"})
    with opened(hub) as tab:
        tab.go("/define/screens/berth-view/edit")
        tab.until('document.querySelector("#dz-status .done")')
        tab.click('.dz-palette [data-kind="widget:details"]')
        tab.until('document.getElementById("dz-w-title")')
        for name in ("since", "name", "depth"):
            tab.click(f"#dz-w-f-{name}")
        tab.run('document.getElementById("dz-w-up-depth").focus()')
        tab.click("#dz-w-up-depth")
        assert tab.run('document.activeElement.id') == "dz-w-up-depth"
        tab.run('(() => { const i = document.getElementById("dz-w-title"); i.value = "At a glance"; i.dispatchEvent(new Event("input")); })()')
        tab.until('document.querySelector("#dz-canvas .det-title")?.textContent === "At a glance" '
                  '&& document.querySelectorAll("#dz-canvas .det dt").length === 3 && document.querySelector("#dz-status .done")')
        done(tab)
        propose(tab)
    assert kept(hub, "berth-view")["tab"][0]["fields"] == ["name", {"widget": "details", "fields": ["since", "depth", "name"], "title": "At a glance"}]
    approve_screen(hub, "berth-view")
    with opened(hub) as tab:
        tab.go(f"/records/Berth/{rec['id']}", "amara")
        assert tab.run(LABELS) == ["Since", "Depth", "Name"]


MANY = [f"point_{i:02}" for i in range(20)]


def test_twenty_short_fields_fit_on_a_computer_screen_and_stand_in_one_column_on_a_phone(hub):
    kind = {**BERTH, "field": [*BERTH["field"], *({"name": n, "label": f"Point {n[-2:]}", "type": "string"} for n in MANY)]}
    put(hub, "type", kind)
    put(hub, "screen", {"id": "berth-view", "title": "Berth", "for": "Berth", "shows": True,
                        "tab": [{"label": "Main", "fields": [{"widget": "details", "title": "At a glance", "fields": MANY}]}]})
    put(hub, "type", {**kind, "screens": {"view": "berth-view"}})
    rec = hub.create_record(M(hub, "amara"), "Berth", {"name": "North 4", **{n: "Sarah Martin" for n in MANY}})
    columns = """new Set([...document.querySelectorAll("main .det-list>div")].map((v) => Math.round(v.getBoundingClientRect().left))).size"""
    wide = "document.documentElement.scrollWidth <= window.innerWidth"
    for window, fits in (((1440, 900), True), ((390, 900), False)):
        with opened(hub, window=window) as tab:
            tab.go(f"/records/Berth/{rec['id']}", "amara")
            assert len(tab.run(LABELS)) == 20 and tab.run(wide)
            if fits:
                assert tab.run(columns) >= 2
                assert tab.run('document.querySelector("main .det").getBoundingClientRect().bottom') <= 900
            else:
                assert tab.run(columns) == 1
