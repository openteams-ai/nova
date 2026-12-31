"""Which module a choice came with (#787), as a person meets it in headless Chrome: at the end of its row, under the name on a narrow
window, read out after the name, found by typing it, and beside what is chosen. First on a small page with each kind of list the shared
picker draws, then in the workflow editor and the view editor of the running app. ``NOVA_TEST_PICTURES=<dir>`` keeps a picture of each.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import json
import os

import pytest

from conftest import dms_org
from nova.web.picker import Choice, picker
from test_picker_in_browser import BOX, ROWS, SEEN, bench, heard_by_a_reader, label
from test_workflow_editor_in_browser import editing, pick

pytestmark = pytest.mark.integration   # a browser

KINDS = [Choice("Lease", "Lease", "what is let and until when", origin="Property"),
         Choice("Visit", "Visit", "somebody came to the door"),
         Choice("Meter", "Meter", "what a unit has used", origin="Property, changed here")]
ONE = label("Kind", picker("kind", KINDS, "Lease", blank="Choose a kind", attrs=' aria-describedby="h"'))
SEVERAL = label("Kinds", picker("kinds", KINDS, ["Lease"], several=True))
TICKS = ('<fieldset class="choices options"><legend>Groups</legend><div class="pick-from" data-pick-list="Groups" data-pick-hint="Add a group">'
         '<label class="radio multi" data-pick-row="Letting" data-from="Property"><input type="checkbox" name="g" value="letting"> Letting</label>'
         '<label class="radio multi" data-pick-row="Front desk"><input type="checkbox" name="g" value="desk"> Front desk</label></div></fieldset>')
NAMES = ROWS + ".map((r) => r.querySelector('b').textContent)"


def rows(d) -> list[dict]:
    """Each row of the open list: its name, what it says it came from, and where both are drawn."""
    return d.run(ROWS + """.map((r) => { const box = (x) => x && x.getBoundingClientRect(), b = box(r.querySelector('b')), f = r.querySelector('.from'),
      at = box(f), row = box(r); return { name: r.querySelector('b').textContent, from: f ? f.textContent : null,
      gap: at ? row.right - at.right : null, under: at ? at.top >= b.bottom - 1 : null, left: at ? at.left - b.left : null,
      muted: f ? getComputedStyle(f).color !== getComputedStyle(r.querySelector('b')).color : null }; })""")


def keep(d, name: str) -> None:
    if where := os.environ.get("NOVA_TEST_PICTURES"):
        d.screenshot(os.path.join(where, name + ".png"))


@pytest.mark.parametrize("dark", [False, True])
def test_the_module_is_muted_at_the_end_of_its_row_however_short_the_list(dark):
    with bench(ONE, dark=dark) as d:
        d.key("Tab")
        d.key("ArrowDown")
        got = {r["name"]: r for r in rows(d) if r["name"] != "Choose a kind"}
        assert [(n, r["from"]) for n, r in got.items()] == [("Lease", "Property"), ("Visit", None), ("Meter", "Property, changed here")]
        for name in ("Lease", "Meter"):
            assert not got[name]["under"] and got[name]["gap"] < 40, got[name]
        assert got["Meter"]["muted"]   # (the row the keys are on is drawn in its own colour)
        keep(d, f"list-wide-{'dark' if dark else 'light'}")


def test_on_a_narrow_window_it_wraps_under_the_name():
    with bench(ONE, window=(390, 800)) as d:
        d.call("Emulation.setDeviceMetricsOverride", width=390, height=800, deviceScaleFactor=1, mobile=True)
        d.click(".picker>input[type=text]")
        got = {r["name"]: r for r in rows(d)}
        assert got["Lease"]["under"] and abs(got["Lease"]["left"]) < 2 and got["Meter"]["under"], got
        assert d.run("document.documentElement.scrollWidth") <= 390
        keep(d, "list-narrow")
        d.key("Escape")
        box, said = (d.run(f"(() => {{ const r = document.querySelector('{s}').getBoundingClientRect(); return [r.top, r.bottom, r.right]; }})()")
                     for s in (".picker>input[type=text]", ".picker-from"))
        assert said[0] >= box[1] and said[2] <= 390, (box, said)


def test_a_screen_reader_hears_it_after_the_name():
    with bench(ONE) as d:
        d.key("Tab")
        told = heard_by_a_reader(d)
        assert told["combobox"][0]["value"] == "Lease" and "from Property" in told["combobox"][0]["description"]
        d.key("ArrowDown")
        names = [x["name"] for x in heard_by_a_reader(d)["option"]]
        assert [n for n in names if n.startswith("Lease")] == ["Lease, from Property, what is let and until when"]
        assert [n.split() for n in names if n.startswith("Visit")] == [["Visit", "somebody", "came", "to", "the", "door"]]


def test_typing_the_modules_name_finds_what_it_brought():
    with bench(ONE) as d:
        d.key("Tab")
        d.key("a", 2)
        d.type("property")
        assert d.run(NAMES) == ["Lease", "Meter"]
        d.key("Escape")
        d.key("Escape")
        d.key("a", 2)
        d.type("changed here")
        assert d.run(NAMES) == ["Meter"]


def test_it_stays_beside_what_is_chosen_and_goes_with_an_own_one():
    beside = "(() => { const f = document.querySelector('.picker-from'); return f.hidden ? null : f.textContent; })()"
    with bench(ONE) as d:
        assert d.run(beside) == "from Property" and d.run(BOX + ".value") == "Lease"
        inside = d.run("(() => { const f = document.querySelector('.picker-from').getBoundingClientRect(), b = " + BOX
                       + ".getBoundingClientRect(); return f.right < b.right && f.left > b.left && f.top > b.top && f.bottom < b.bottom; })()")
        assert inside
        d.click(".picker>input[type=text]")
        d.type("visit")
        d.key("Enter")
        assert d.run(beside) is None and d.run(BOX + ".getAttribute('aria-describedby')") == "h"
        d.click(".picker>input[type=text]")
        d.type("meter")
        d.key("Enter")
        assert d.run(beside) == "from Property, changed here"
        keep(d, "chosen")


def test_where_both_do_not_fit_the_name_keeps_the_box_and_the_module_stands_under_it():
    """In a narrow column (Based on, of a record type) the module's name took the room of the one that was chosen."""
    seen = """(() => { const b = document.querySelector('.picker>input[type=text]'), f = document.querySelector('.picker-from'),
      r = b.getBoundingClientRect(), g = f.getBoundingClientRect(); return { cut: b.scrollWidth > b.clientWidth, under: g.top >= r.bottom - 1 }; })()"""
    with bench('<div id="col" style="width:170px">' + ONE + "</div>") as d:
        assert d.run(seen) == {"cut": False, "under": False}   # "Lease" and "Property" fit
        d.click(".picker>input[type=text]")
        d.type("meter")
        d.key("Enter")
        assert d.run(BOX + ".value") == "Meter" and d.run(seen) == {"cut": False, "under": True}
        d.run("document.getElementById('col').style.width = '420px'")
        d.run("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        assert d.run(seen) == {"cut": False, "under": False}
        keep(d, "narrow-column")


def test_of_several_and_of_boxes_to_tick_the_chips_say_it_too():
    with bench(SEVERAL + TICKS) as d:
        chips = "[...document.querySelectorAll('.pick-chips .chip>span')].map((x) => x.textContent)"
        assert d.run(chips) == ["Lease, from Property"]
        d.click(".pick input")
        ticked = "[...document.querySelectorAll('.pick .live-menu [role=option]')].map((r) => [r.querySelector('b').textContent, (r.querySelector('.from') || {}).textContent || null])"
        assert d.run(ticked) == [["Letting", "Property"], ["Front desk", None]]
        d.type("property")
        assert d.run(ticked) == [["Letting", "Property"]]
        d.key("Enter")
        assert d.run(chips) == ["Lease, from Property", "Letting, from Property"]
        keep(d, "chips")


def test_without_the_script_the_plain_list_says_it_in_brackets():
    with bench(ONE, script=False) as d:
        assert d.run("[...document.querySelector('select').options].map((o) => o.text)") == [
            "Choose a kind", "Lease (from Property)", "Visit", "Meter (from Property, changed here)"]


# ------------------------------------------------------------------------------------------ the app's own editors
@pytest.fixture
def dms(hub):
    dms_org(hub)
    return hub


def opened(page, name: str) -> list[dict]:
    """The list of the popup's or the panel's drop-down called ``name``, opened."""
    page.click(f'input[aria-label="{name}"]')
    page.until(ROWS + ".length")
    return rows(page)


@pytest.mark.parametrize("window,dark", [((1440, 900), False), ((390, 800), False), ((1440, 900), True), ((390, 800), True)])
def test_the_workflow_editors_popup_says_the_module_in_its_lists(dms, window, dark):
    with editing(dms, "/workflows/dms-document/edit", who="rana", window=window, touch=window[0] < 500, dark=dark) as page:
        page.click("[data-settings]")
        got = {r["name"]: r["from"] for r in opened(page, "What it is about")}
        assert got["a controlled document"] == "Document control" and got["a visit"] is None, got
        keep(page, f"editor-{window[0]}-{'dark' if dark else 'light'}")
        if window[0] < 500:
            assert all(r["under"] for r in rows(page) if r["from"])
