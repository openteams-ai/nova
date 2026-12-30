"""A record type's screen on the canvas (``nova/web/screen_assets.py`` over ``canvas_assets.py``), in headless Chrome: a field is
dragged between two others and onto a second tab with the mouse, one is moved to it with the keyboard alone, and after approval the
real form has them there.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
import re

import pytest

from conftest import M
from nova import remarks
from test_screens import put
from test_type_form_in_browser import opened
from test_type_screen_canvas import BERTH, _page

pytestmark = pytest.mark.integration   # a browser

PAGE = "/define/types/Berth/screens/create"
CARDS = """[...document.querySelectorAll("#dz-canvas .dz-w")].filter((v) => !v.hidden).map((v) => v.querySelector(".dz-title").textContent)"""
KEYS = {"Tab": (9, ""), "Enter": (13, "\r"), "ArrowUp": (38, "")}


def shown(tab) -> list:
    return tab.run(CARDS)


def marked(tab, label: str, part: str = ".dz-head") -> str:
    """A selector for ``part`` of the card of the field ``label``."""
    tab.run(f"""(() => {{ for (const x of document.querySelectorAll("#grab")) x.id = "";
        [...document.querySelectorAll("#dz-canvas .dz-w")].find((v) => v.querySelector(".dz-title").textContent === {json.dumps(label)})
        .querySelector({json.dumps(part)}).id = "grab"; }})()""")
    return "#grab"


def ready(tab):
    tab.until('document.querySelectorAll("#dz-canvas .dz-body input, #dz-canvas .dz-body select").length >= 3 '
              '&& document.querySelector("#dz-status .done")')


def form_tabs(hub) -> dict:
    """The create form's parts, in their order: each one's label and the names it asks for."""
    page = _page(hub, "amara", "/records/Berth/new")
    return {label: list(dict.fromkeys(n for n in re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([a-z]\w*)"', body)))
            for label, body in re.findall(r'class="tabpanel"><legend>(.*?)</legend>(.*?)</fieldset>', page, re.S)}


def approve(hub):
    waiting = next(v for v in hub.definition_versions("type", "Berth") if v["status"] == "proposed")
    assert form_tabs(hub) == {"Main": ["name", "depth"], "Dates": ["since"]}, "nothing before the approval"
    hub.approve(M(hub, "amara"), "type", "Berth", waiting["version"])


def propose(tab):
    tab.fill("note", "depth with the dates")
    tab.press("#dz-propose button.primary")


def test_fields_are_dragged_with_the_mouse_and_after_approval_the_form_has_them_there(hub):
    put(hub, "type", BERTH)
    with opened(hub) as tab:
        tab.go(PAGE)
        ready(tab)
        assert shown(tab) == ["Name", "Depth"]
        # between two others
        tab.drag(tab.at(marked(tab, "Depth")), tab.at(marked(tab, "Name"), dy=0.1))
        assert shown(tab) == ["Depth", "Name"]
        # off the screen, and back from the list of fields, dropped before the other
        tab.click(marked(tab, "Depth", ".dz-x"))
        assert shown(tab) == ["Name"]
        tab.drop('.dz-palette [data-kind="depth"]', marked(tab, "Name"))
        tab.until(f"{CARDS}.length === 2")
        assert shown(tab) == ["Depth", "Name"]
        assert tab.run('document.querySelectorAll(".dz-palette [data-kind]").length') == 0, "a field is on a screen once"
        # onto the second tab
        tab.drag(tab.at(marked(tab, "Depth")), tab.at("#dz-tab-1"))
        assert shown(tab) == ["Since", "Depth"] and tab.run('document.querySelector("#dz-tab-1").ariaPressed') == "true"
        assert tab.run('document.getElementById("dz-say").textContent').endswith("2 of 2 on Dates.")
        # a tab with fields on it asks before it goes
        tab.run("window.confirm = () => false")
        tab.click("#dz-tab-remove")
        assert shown(tab) == ["Since", "Depth"]
        propose(tab)
    approve(hub)
    assert form_tabs(hub) == {"Main": ["name"], "Dates": ["since", "depth"]}


def test_a_field_is_moved_to_a_second_tab_with_the_keyboard_alone(hub):
    put(hub, "type", BERTH)
    with opened(hub) as tab:
        tab.go(PAGE)
        ready(tab)

        def key(name: str):
            code, text = KEYS[name]
            tab.call("Input.dispatchKeyEvent", type="keyDown", key=name, code=name, windowsVirtualKeyCode=code, text=text)
            tab.call("Input.dispatchKeyEvent", type="keyUp", key=name, code=name, windowsVirtualKeyCode=code)
            tab.settle()

        def tab_to(holds: str):
            for _ in range(80):
                key("Tab")
                if tab.run(holds):
                    return
            raise AssertionError(f"Tab never reaches {holds}")

        tab_to('document.activeElement.getAttribute("aria-label") === "Number: Depth. 2 of 2 on Main."')
        key("ArrowUp")
        assert shown(tab) == ["Depth", "Name"]
        key("Enter")
        assert tab.run("document.activeElement.id") == "dz-to-tab"
        tab.call("Input.dispatchKeyEvent", type="keyDown", key="d", code="KeyD", windowsVirtualKeyCode=68, text="d")   # "Dates"
        tab.call("Input.dispatchKeyEvent", type="keyUp", key="d", code="KeyD", windowsVirtualKeyCode=68)
        tab.settle()
        tab.until('document.getElementById("dz-say").textContent === "Number: Depth. 2 of 2 on Dates."')
        assert shown(tab) == ["Since", "Depth"]
        assert tab.run("document.activeElement.id") == "dz-to-tab"
        tab_to('document.activeElement.name === "note"')
        tab.type("depth with the dates")
        tab.chrome.events.clear()
        key("Enter")
        tab.chrome.event("Page.loadEventFired")
    approve(hub)
    assert form_tabs(hub) == {"Main": ["name"], "Dates": ["since", "depth"]}


BOXES = """Object.fromEntries([...document.querySelectorAll("#dz-canvas .dz-w")].filter((v) => !v.hidden).map((v) => {
  const r = v.getBoundingClientRect(); return [v.querySelector(".dz-title").textContent, [Math.round(r.left), Math.round(r.top), Math.round(r.width)]]; }))"""
CELLS = """Object.fromEntries([...document.querySelectorAll("main .scr-cell")].filter((v) => v.offsetParent).map((v) => {
  const r = v.getBoundingClientRect(); return [(v.querySelector("[name]") || {}).name || v.querySelector("th").textContent,
    [Math.round(r.left), Math.round(r.top), Math.round(r.width)]]; }))"""
VIEWED = {**BERTH, "screen": [*BERTH["screen"], {"id": "view", "tab": [{"label": "Main", "fields": ["name", "depth", "since"]}]}]}


def still(tab):
    """No card slides to its place while it is measured."""
    tab.run('document.head.appendChild(document.createElement("style")).textContent = ".dz-w{transition:none!important}"')


def press(tab, name: str, times: int = 1, shift: bool = False):
    code = {"ArrowLeft": 37, "ArrowRight": 39, "ArrowUp": 38, "ArrowDown": 40, "Enter": 13}[name]
    for _ in range(times):
        for kind in ("keyDown", "keyUp"):
            tab.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code,
                     modifiers=8 if shift else 0, text="\r" if name == "Enter" and kind == "keyDown" else "")
    tab.settle()


def focus(tab, label: str):
    tab.run(f'[...document.querySelectorAll("#dz-canvas .dz-w")].find((v) => !v.hidden && v.querySelector(".dz-title").textContent === {json.dumps(label)}).focus()')


def kept(hub) -> list:
    return remarks.raw(next(v for v in hub.definition_versions("type", "Berth") if v["status"] == "proposed")["source"])["screen"]


def test_fields_are_given_widths_and_stand_side_by_side_and_in_one_column_on_a_phone(hub):
    put(hub, "type", BERTH)
    with opened(hub) as tab:
        tab.go(PAGE)
        ready(tab)
        focus(tab, "Depth")
        press(tab, "ArrowLeft", 2, shift=True)   # whole, two thirds, half
        assert tab.run('document.getElementById("dz-width").value') == "6"
        tab.click(marked(tab, "Name"))
        tab.run('(() => { const s = document.getElementById("dz-width"); s.value = "6"; s.dispatchEvent(new Event("change")); })()')
        tab.settle()
        boxes = tab.run(BOXES)
        seen = tab.run('[document.querySelector(".dz-stage").clientWidth, document.getElementById("dz-canvas").className, [...document.querySelectorAll("#dz-canvas .dz-w")].map((v) => v.style.gridColumn)]')
        assert boxes["Name"][1] == boxes["Depth"][1] and boxes["Name"][0] < boxes["Depth"][0], (boxes, seen)
        assert abs(boxes["Name"][2] - boxes["Depth"][2]) <= 1
        # dropped on the left half of the other, it goes before it, on the same row
        tab.drag(tab.at(marked(tab, "Depth")), tab.at(marked(tab, "Name"), dx=0.2))
        assert shown(tab) == ["Depth", "Name"]
        tab.until('document.querySelector("#dz-status .done")')
        propose(tab)
    assert kept(hub)[0]["tab"][0]["fields"] == [{"field": "depth", "width": 6}, {"field": "name", "width": 6}]
    approve_all(hub)
    with opened(hub) as tab:
        tab.go("/records/Berth/new", "amara")
        cells = tab.run(CELLS)
        assert cells["depth"][1] == cells["name"][1] and cells["depth"][0] < cells["name"][0], (cells, tab.run('document.querySelector("main .scr-grid").innerHTML'))
    with opened(hub, window=(390, 900)) as tab:
        tab.go("/records/Berth/new", "amara")
        cells = tab.run(CELLS)
        assert cells["depth"][0] == cells["name"][0] and cells["depth"][1] < cells["name"][1]
        tab.go(PAGE)
        ready(tab)
        boxes = tab.run(BOXES)
        assert boxes["Depth"][0] == boxes["Name"][0] and boxes["Depth"][1] < boxes["Name"][1]


def approve_all(hub):
    waiting = next(v for v in hub.definition_versions("type", "Berth") if v["status"] == "proposed")
    hub.approve(M(hub, "amara"), "type", "Berth", waiting["version"])


def test_a_view_screen_s_tab_is_placed_freely_and_back(hub):
    put(hub, "type", VIEWED)
    with opened(hub) as tab:
        tab.go("/define/types/Berth/screens/view")
        tab.until('document.querySelectorAll("#dz-canvas .dz-w").length === 3 && document.querySelector("#dz-status .done")')
        still(tab)
        tab.run('document.getElementById("dz-lay-free").focus()')
        press(tab, "Enter")
        assert tab.run('document.getElementById("dz-lay-free").ariaPressed') == "true"
        assert "read top to bottom" in tab.run('document.querySelector(".dz-layout p").textContent')
        # with the keyboard: two made half wide, the second moved beside the first
        focus(tab, "Name")
        press(tab, "ArrowLeft", 6, shift=True)
        focus(tab, "Depth")
        press(tab, "ArrowLeft", 6, shift=True)
        press(tab, "ArrowRight", 6)
        boxes = tab.run(BOXES)
        assert boxes["Name"][1] == boxes["Depth"][1] < boxes["Since"][1] and boxes["Name"][0] < boxes["Depth"][0]
        # with the mouse: the third is dragged to the right
        width = tab.run('document.getElementById("dz-canvas").clientWidth')
        x, y = tab.at(marked(tab, "Since"), dx=0.2)
        tab.drag((x, y), (x + width / 2, y))
        tab.settle()
        assert tab.run('document.getElementById("dz-g-x").value') in ("1", "")   # (a whole-wide one has nowhere to go)
        focus(tab, "Since")
        press(tab, "ArrowLeft", 6, shift=True)
        x, y = tab.at(marked(tab, "Since"), dx=0.2)
        tab.drag((x, y), (x + width / 2, y))
        assert tab.run('document.getElementById("dz-g-x").value') == "7"
        # back to order and out again keeps the fields and their widths
        tab.click("#dz-lay-order")
        assert shown(tab) == ["Name", "Depth", "Since"] and tab.run('document.getElementById("dz-width").value') == "6"
        tab.click("#dz-lay-free")
        tab.until('document.querySelector("#dz-status .done")')
        focus(tab, "Since")
        press(tab, "ArrowRight", 6)
        tab.until('document.querySelector("#dz-status .done")')
        propose(tab)
    fields = kept(hub)[1]["tab"][0]["fields"]
    assert [(f["field"], f["at"]["x"], f["at"]["y"], f["at"]["w"]) for f in fields] == [("name", 0, 0, 6), ("depth", 6, 0, 6), ("since", 6, 2, 6)]
    approve_all(hub)
    berth = hub.create_record(M(hub, "amara"), "Berth", {"name": "North", "depth": 3, "since": "2027-03-01"})["id"]
    for window in ((1440, 1000), (390, 900)):
        with opened(hub, window=window) as tab:
            tab.go(f"/records/Berth/{berth}", "amara")
            cells = tab.run(CELLS)   # (the name is the record's title, said above: its place stays empty)
            whole_ = tab.run('document.querySelector("main .scr-grid").clientWidth')
            assert list(cells) == ["Depth", "Since"] and cells["Depth"][0] == cells["Since"][0] and cells["Depth"][1] < cells["Since"][1]
            assert (cells["Depth"][2] < whole_ * 0.6) if window[0] > 500 else (abs(cells["Depth"][2] - whole_) <= 1), (cells, whole_)
