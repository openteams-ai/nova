"""A record type's screen on the canvas (``nova/web/screen_assets.py`` over ``canvas_assets.py``), in headless Chrome: a field is
dragged between two others and onto a second tab with the mouse, one is moved to it with the keyboard alone, and after approval the
real form has them there.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
import re

import pytest

from conftest import M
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
