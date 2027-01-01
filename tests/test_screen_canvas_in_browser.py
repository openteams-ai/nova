"""A screen on the canvas (``nova/web/screen_assets.py`` over ``canvas_assets.py``), in headless Chrome: a field is dragged between
two others and onto a second tab with the mouse, one is moved to it with the keyboard alone, and after approval the real form has them
there. A page's fields are placed, and put back in order when it becomes a form. Two spaces get two screens of one type, each made on
the canvas from the space's specification. The canvas has room at computer width.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
import re

import pytest

import specs
from conftest import M
from nova import remarks, schema
from specs import SCREENS, approve, draft, space
from test_module_added_pages import _get
from test_screen_canvas import BERTH, yard_of
from test_screens import put
from test_type_form_in_browser import opened

pytestmark = pytest.mark.integration   # a browser

PAGE = "/define/screens/berth-create/edit"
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


def open_field(tab, label: str):
    """The field's settings, in the popup."""
    tab.click(marked(tab, label))
    tab.until('document.querySelector("dialog.sp[open]")')


def done(tab):
    tab.click("dialog.sp [data-primary]")
    assert not tab.run('!!document.querySelector("dialog.sp[open]")')


def card_says(tab, label: str) -> str:
    return tab.run(f"""[...document.querySelectorAll("#dz-canvas .dz-w")].find((v) => !v.hidden
        && v.querySelector(".dz-title").textContent === {json.dumps(label)}).getAttribute("aria-label")""")


def ready(tab):
    tab.until('document.querySelectorAll("#dz-canvas .dz-body input, #dz-canvas .dz-body select").length >= 3 '
              '&& document.querySelector("#dz-status .done")')


def form_tabs(hub) -> dict:
    """The create form's parts, in their order: each one's label and the names it asks for."""
    page = _get(hub, "amara", "/records/Berth/new")
    return {label: list(dict.fromkeys(n for n in re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([a-z]\w*)"', body)))
            for label, body in re.findall(r'class="tabpanel"><legend>(.*?)</legend>(.*?)</fieldset>', page, re.S)}


def waiting_screen(hub, sid: str = "berth-create") -> dict:
    return next(v for v in hub.definition_versions("screen", sid) if v["status"] == "proposed")


def approve_screen(hub, sid: str = "berth-create"):
    hub.approve(M(hub, "amara"), "screen", sid, waiting_screen(hub, sid)["version"])


def approved_after(hub):
    assert form_tabs(hub) == {"Main": ["name", "depth"], "Dates": ["since"]}, "nothing before the approval"
    approve_screen(hub)


def propose(tab):
    tab.fill("note", "depth with the dates")
    tab.press("#dz-propose button.primary")


def test_fields_are_dragged_with_the_mouse_and_after_approval_the_form_has_them_there(hub):
    yard_of(hub)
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
    approved_after(hub)
    assert form_tabs(hub) == {"Main": ["name"], "Dates": ["since", "depth"]}


def test_a_field_is_moved_to_a_second_tab_with_the_keyboard_alone(hub):
    yard_of(hub)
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
        tab_to('document.activeElement.id === "dz-to-tab"')
        tab.call("Input.dispatchKeyEvent", type="keyDown", key="d", code="KeyD", windowsVirtualKeyCode=68, text="d")   # "Dates"
        tab.call("Input.dispatchKeyEvent", type="keyUp", key="d", code="KeyD", windowsVirtualKeyCode=68)
        tab.settle()
        tab.until('document.getElementById("dz-say").textContent === "Number: Depth. 2 of 2 on Dates."')
        assert shown(tab) == ["Since", "Depth"]
        assert tab.run("document.activeElement.id") == "dz-to-tab"
        tab_to('document.activeElement.hasAttribute("data-primary")')
        key("Enter")
        assert not tab.run('!!document.querySelector("dialog.sp[open]")')
        tab_to('document.activeElement.name === "note"')
        tab.type("depth with the dates")
        tab.chrome.events.clear()
        key("Enter")
        tab.chrome.event("Page.loadEventFired")
    approved_after(hub)
    assert form_tabs(hub) == {"Main": ["name"], "Dates": ["since", "depth"]}


BOXES = """Object.fromEntries([...document.querySelectorAll("#dz-canvas .dz-w")].filter((v) => !v.hidden).map((v) => {
  const r = v.getBoundingClientRect(); return [v.querySelector(".dz-title").textContent, [Math.round(r.left), Math.round(r.top), Math.round(r.width)]]; }))"""
CELLS = """Object.fromEntries([...document.querySelectorAll("main .scr-cell")].filter((v) => v.offsetParent).map((v) => {
  const r = v.getBoundingClientRect(); return [(v.querySelector("[name]") || {}).name || v.querySelector("th").textContent,
    [Math.round(r.left), Math.round(r.top), Math.round(r.width)]]; }))"""
SHOWN_SCREEN = {"id": "berth-view", "title": "Berth page", "for": "Berth", "shows": True, "tab": [{"label": "Main", "fields": ["name", "depth", "since"]}]}
VIEWED = {**BERTH, "screens": {"view": "berth-view"}}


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


def kept(hub, sid: str = "berth-create") -> dict:
    return remarks.raw(waiting_screen(hub, sid)["source"])


def test_fields_are_given_widths_and_stand_side_by_side_and_in_one_column_on_a_phone(hub):
    yard_of(hub)
    with opened(hub) as tab:
        tab.go(PAGE)
        ready(tab)
        focus(tab, "Depth")
        press(tab, "ArrowLeft", 2, shift=True)   # whole, two thirds, half
        assert "6 of 12 columns" in card_says(tab, "Depth")
        open_field(tab, "Name")
        tab.run('(() => { const s = document.getElementById("dz-width"); s.value = "6"; s.dispatchEvent(new Event("change")); })()')
        done(tab)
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
    assert kept(hub)["tab"][0]["fields"] == [{"field": "depth", "width": 6}, {"field": "name", "width": 6}]
    approve_screen(hub)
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


def test_a_page_s_tab_is_placed_freely_and_back(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", SHOWN_SCREEN)
    put(hub, "type", VIEWED)
    with opened(hub) as tab:
        tab.go("/define/screens/berth-view/edit")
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
        assert "Column 1," in card_says(tab, "Since")   # (a whole-wide one has nowhere to go)
        focus(tab, "Since")
        press(tab, "ArrowLeft", 6, shift=True)
        x, y = tab.at(marked(tab, "Since"), dx=0.2)
        tab.drag((x, y), (x + width / 2, y))
        assert "Column 7," in card_says(tab, "Since")
        # back to order and out again keeps the fields and their widths
        tab.click("#dz-lay-order")
        assert shown(tab) == ["Name", "Depth", "Since"] and "6 of 12 columns" in card_says(tab, "Since")
        tab.click("#dz-lay-free")
        tab.until('document.querySelector("#dz-status .done")')
        focus(tab, "Since")
        press(tab, "ArrowRight", 6)
        tab.until('document.querySelector("#dz-status .done")')
        propose(tab)
    fields = kept(hub, "berth-view")["tab"][0]["fields"]
    assert [(f["field"], f["at"]["x"], f["at"]["y"], f["at"]["w"]) for f in fields] == [("name", 0, 0, 6), ("depth", 6, 0, 6), ("since", 6, 2, 6)]
    approve_screen(hub, "berth-view")
    berth = hub.create_record(M(hub, "amara"), "Berth", {"name": "North", "depth": 3, "since": "2027-03-01"})["id"]
    for window in ((1440, 1000), (390, 900)):
        with opened(hub, window=window) as tab:
            tab.go(f"/records/Berth/{berth}", "amara")
            cells = tab.run(CELLS)   # (the name is the record's title, said above: its place stays empty)
            whole_ = tab.run('document.querySelector("main .scr-grid").clientWidth')
            assert list(cells) == ["Depth", "Since"] and cells["Depth"][0] == cells["Since"][0] and cells["Depth"][1] < cells["Since"][1]
            assert (cells["Depth"][2] < whole_ * 0.6) if window[0] > 500 else (abs(cells["Depth"][2] - whole_) <= 1), (cells, whole_)


PLACED = {**SHOWN_SCREEN, "tab": [{"label": "Main", "fields": [
    {"field": "name", "at": {"x": 6, "y": 0, "w": 6, "h": 2}}, {"field": "depth", "at": {"x": 0, "y": 0, "w": 6, "h": 2}},
    {"field": "since", "at": {"x": 0, "y": 2, "w": 12, "h": 2}}]}]}


@pytest.mark.parametrize("by", ["mouse", "keyboard"])
def test_a_page_made_a_form_has_its_placed_fields_put_in_order_and_says_so(hub, by):
    put(hub, "type", BERTH)
    put(hub, "screen", PLACED)
    with opened(hub) as tab:
        tab.go("/define/screens/berth-view/edit")
        tab.until('document.querySelectorAll("#dz-canvas .dz-w").length === 3 && document.querySelector("#dz-status .done")')
        tab.click("#dz-settings")
        assert tab.run('document.getElementById("dz-shown").checked')
        if by == "mouse":
            tab.click("#dz-filled")
        else:
            tab.run('document.getElementById("dz-shown").focus()')
            press(tab, "ArrowLeft")
        assert "now in order" in tab.run('document.getElementById("dz-panel").textContent')
        assert tab.run('document.activeElement.id') == "dz-filled" and tab.run('document.getElementById("dz-lay-free")') is None
        done(tab)
        assert shown(tab) == ["Depth", "Name", "Since"]
        tab.until('document.querySelector("#dz-status .done")')
        propose(tab)
    assert kept(hub, "berth-view")["shows"] is False
    assert kept(hub, "berth-view")["tab"][0]["fields"] == [{"field": "depth", "width": 6}, {"field": "name", "width": 6}, "since"]


# ------------------------------------------------------------------------------------------------ two spaces, one type, two screens
def add(tab, name: str):
    tab.click(f'.dz-palette [data-kind="{name}"]')


def titles(page: str) -> list:
    form = re.search(r'<form method="post" action="/records/EquipmentLoan".*?</form>', page, re.S).group(0)
    return list(dict.fromkeys(n for n in re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([a-z]\w*)"', form)))


def test_two_spaces_show_one_type_on_two_screens_each_made_on_the_canvas_from_its_specification(hub):
    specs.lending(hub)
    homes = {}
    for name in ("Yard", "Shed"):
        ref = approve(hub, draft(hub, SCREENS, name=name))
        homes[name] = (ref, space(hub, name, screen_specification=ref))
    link = 'a[href*="for=EquipmentLoan&use=create"]'
    for name, (ref, _) in homes.items():
        with opened(hub) as tab:
            tab.go(f"/records/{ref}")
            tab.click(link)
            tab.until('document.querySelectorAll("#dz-canvas .dz-body input, #dz-canvas .dz-body select").length >= 2 '
                      '&& document.querySelector("#dz-status .done")')
            assert shown(tab) == ["Item", "Belongs to"]
            add(tab, "due")
            tab.until('document.querySelectorAll("#dz-canvas .dz-w").length === 3')
            if name == "Yard":   # the date first, with the mouse
                tab.drag(tab.at(marked(tab, "Due back")), tab.at(marked(tab, "Item"), dy=0.1))
                assert shown(tab) == ["Due back", "Item", "Belongs to"]
            else:   # what it belongs to first, with the keyboard
                still(tab)
                focus(tab, "Belongs to")
                press(tab, "ArrowUp")
                assert shown(tab) == ["Belongs to", "Item", "Due back"]
            tab.until('document.querySelector("#dz-status .done")')
            tab.fill("note", f"asked in the {name}")
            tab.press("#dz-propose button.primary")
    proposed = [(name, next(v["screen_id"] for v in hub.db[hub.KINDS["screen"][0]].find({"status": "proposed"}) if v["pick"]["spec"] == ref))
                for name, (ref, _) in homes.items()]
    for name, sid in proposed:
        approve_screen(hub, sid)
        hub.approve_record(M(hub, "amara"), homes[name][0], "in-force")
    wanted = {"Yard": ["due", "item", "owned_by"], "Shed": ["owned_by", "item", "due"]}
    for name, (_, home) in homes.items():
        assert titles(_get(hub, "amara", f"/records/EquipmentLoan/new?owned_by={home}"))[:3] == wanted[name], name
        with opened(hub) as tab:
            tab.go(f"/records/EquipmentLoan/new?owned_by={home}", "amara")
            tab.fill("item", f"Ladder of the {name}")
            tab.run('document.querySelector("form [name=due]").value = "2027-03-02"')
            tab.press('form[action="/records/EquipmentLoan"] button.primary')
        made = [r for r in hub.records.search("EquipmentLoan", limit=None) if r["item"] == f"Ladder of the {name}"]
        assert [schema.ref_of(r["owned_by"]) for r in made] == [home], name


# ------------------------------------------------------------------------------------------------ room
ROOM = """[document.getElementById("dz-canvas").clientWidth, document.documentElement.classList.contains("nav-hidden"),
  document.querySelector(".dz-palette").getBoundingClientRect().bottom <= document.querySelector(".dz-stage").getBoundingClientRect().top + 1]"""


@pytest.mark.parametrize("width", [1440, 1280])
def test_the_canvas_has_room_and_the_second_column_starts_closed(hub, width):
    yard_of(hub)
    with opened(hub, window=(width, 900)) as tab:
        tab.go(PAGE)
        ready(tab)
        canvas, closed, above = tab.run(ROOM)
        page = tab.run('document.getElementById("screen-editor").clientWidth')
        assert closed and above == (page < 700), (canvas, closed, above, page)
        assert canvas >= (560 if width == 1440 else 400), (canvas, page)


@pytest.mark.parametrize("width", [1440, 390])
def test_the_word_that_a_tab_is_empty_stands_in_the_canvas_and_not_over_its_tabs(hub, width):
    put(hub, "type", BERTH)
    with opened(hub, window=(width, 900)) as tab:
        tab.go("/define/screens/new?for=Berth")
        tab.until('document.querySelector(".dz-palette [data-kind]") && !document.getElementById("dz-empty").hidden')
        assert tab.run("""(() => { const m = document.getElementById("dz-empty").getBoundingClientRect(),
          c = document.getElementById("dz-canvas").getBoundingClientRect(); return m.top >= c.top && m.bottom <= c.bottom; })()""")


def test_when_a_widget_is_there_is_said_in_its_settings(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", {"id": "berth-view", "title": "Berth", "for": "Berth", "shows": True, "tab": [
        {"label": "Main", "fields": ["name", {"widget": "details", "title": "Soundings", "fields": ["depth"]}]}]})
    with opened(hub) as tab:
        tab.go("/define/screens/berth-view/edit?for=Berth")
        tab.until('document.querySelectorAll("#dz-canvas .dz-w").length === 2 && document.querySelector("#dz-status .done")')
        open_field(tab, "Soundings")
        add = lambda words: tab.run(f"""(() => {{ const s = document.getElementById("dz-w-when-add");
            s.value = [...s.options].find((o) => o.textContent === {json.dumps(words)}).value;
            s.dispatchEvent(new Event("change", {{ bubbles: true }})); }})()""")
        add("it is where its workflow starts")
        add("Depth is filled in")
        assert tab.run('document.getElementById("dz-w-when").value') == "record.at_start and record.depth"
        done(tab)
        propose(tab)
    assert remarks.raw(waiting_screen(hub, "berth-view")["source"])["tab"][0]["fields"][1]["when"] == "record.at_start and record.depth"
