"""#766 as its "Done when" says it, in the browser only: a screen that came as JSON is opened, seen as the form is, a field dragged
to another tab, two put side by side and sent for approval; another person approves it and the next record is made on that form;
the same by keyboard alone; at computer and at phone width. Then the text is what an overlay ships, and a screen nobody touched
has the text it had.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
from pathlib import Path

import pytest

import specs
from conftest import M, workshop_overlay
from nova import remarks
from nova.hub import Hub
from specs import SCREENS, approve, change
from test_module_added_pages import _get
from test_context_action import made  # noqa: F401  (what ``listed`` is made from)
from test_list_actions import ROWS, listed, listing  # noqa: F401
from test_own_actions import approved as own_code
from test_screen_canvas import BERTH, NAMED, boot, in_force, yard_of
from test_screen_canvas_in_browser import BOXES, CELLS, done, form_tabs, marked, press, ready, shown, still
from test_screens import put
from test_type_form_in_browser import opened
from test_workflow_screen_acts import reach

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("field_lists_of_old")]

LEFT = {"id": "moor", "remark": "at the desk", "title": "Mooring", "tab": [
    {"label": "Then", "fields": [{"field": "since", "width": 6, "remark": "why"}, {"field": "depth"}]}, {"fields": ["name"]}]}
CODE_HIDDEN = "document.getElementById('dz-code').hidden"
NO_JSON = """!/"(fields|tab)"\\s*:/.test(document.body.innerText)"""   # none of the screen's text is to be read on the page


@pytest.mark.parametrize("width, by", [(1440, "mouse"), (390, "finger"), (1440, "keyboard"), (390, "keyboard")])
def test_a_screen_that_came_as_json_is_changed_approved_and_filled_in_without_seeing_any(hub, tmp_path, width, by):
    yard_of(hub)
    put(hub, "screen", LEFT)
    left = in_force(hub, "screen", "moor")
    with opened(hub, window=(width, 900)) as tab:
        if width < 500:
            tab.call("Emulation.setDeviceMetricsOverride", width=width, height=900, deviceScaleFactor=1, mobile=True)
            tab.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)

        def push(selector, loads=False):
            """A link or a button, pressed as this walk presses things."""
            tab.chrome.events.clear()
            if by == "keyboard":
                reach(tab, selector)
                tab.key("Enter")
            elif by == "finger":
                tab.swipe(tab.at(selector))
            else:
                tab.click(selector)
            if loads:
                tab.chrome.event("Page.loadEventFired")

        def card(label):
            return f'#dz-canvas .dz-w[aria-label*="{label}."]'

        tab.go("/define/screens/berth-create", "rana")
        assert tab.run(NO_JSON)
        push('a[href="/define/screens/berth-create/edit"]', loads=True)
        ready(tab)
        still(tab)
        assert tab.run(CODE_HIDDEN)
        assert shown(tab) == ["Name", "Depth"]
        assert tab.run('document.querySelector("#dz-canvas .dz-body input[type=number]") !== null')   # drawn as the form draws it

        # Depth onto the second tab
        if by == "keyboard":
            reach(tab, card("Depth"))
            tab.key("Enter")
            reach(tab, "#dz-to-tab")
            for kind in ("keyDown", "keyUp"):   # "Dates"
                tab.call("Input.dispatchKeyEvent", type=kind, key="d", code="KeyD", windowsVirtualKeyCode=68,
                         **({"text": "d"} if kind == "keyDown" else {}))
            tab.until('document.getElementById("dz-say").textContent.endsWith("on Dates.")')
            push("dialog.sp [data-primary]")
        elif by == "finger":
            tab.swipe(tab.at(marked(tab, "Depth")), tab.at("#dz-tab-1"))
            # (this Chrome gives no click for the first tap after a finger's drag, on any page: one where nothing is pressed)
            tab.swipe(tab.at("#dz-status"))
        else:
            tab.drag(tab.at(marked(tab, "Depth")), tab.at("#dz-tab-1"))
        tab.until('document.querySelector("#dz-tab-1").ariaPressed === "true"')
        assert shown(tab) == ["Since", "Depth"]

        # the two side by side
        for label in ("Date: Since", "Number: Depth"):
            if by == "keyboard":
                tab.run(f"document.querySelector({json.dumps(card(label.split(': ')[1]))}).focus()")
                press(tab, "ArrowLeft", 2, shift=True)   # whole, two thirds, half
            else:
                push(marked(tab, "Since" if "Since" in label else "Depth"))
                tab.until('document.querySelector("dialog.sp[open] #dz-width")')
                tab.run('(() => { const s = document.getElementById("dz-width"); s.value = "6"; s.dispatchEvent(new Event("change")); })()')
                push("dialog.sp [data-primary]")
            tab.until('!document.querySelector("dialog.sp[open]")')
        tab.settle()
        boxes = tab.run(BOXES)
        since, depth = boxes["Since"], boxes["Depth"]
        assert (since[1] == depth[1] and since[0] < depth[0]) if width > 500 else (since[0] == depth[0] and since[1] < depth[1]), boxes
        tab.until('document.querySelector("#dz-status .done")')
        assert tab.run(CODE_HIDDEN)

        # sent for approval
        if by == "keyboard":
            reach(tab, "#dz-propose [name=note]")
        else:
            push("#dz-propose [name=note]")
        tab.type("depth with the dates")
        push("#dz-propose button.primary", loads=True)
        assert tab.run(NO_JSON)
        assert form_tabs(hub) == {"Main": ["name", "depth"], "Dates": ["since"]}, "nothing before the approval"

        # another person approves, and makes the next record on that form
        tab.go("/define/screens/berth-create", "amara")
        assert tab.run(NO_JSON)
        said = tab.run("document.querySelector('.screen-proposed').innerText")   # what is approved, in the words of the form
        assert "Dates" in said and "Since 6 of 12 columns" in said and "Depth 6 of 12 columns" in said, said
        push('form[action$="/approve"] button', loads=True)
        assert tab.run(NO_JSON)
        tab.go("/records/Berth/new", "amara")
        if by == "keyboard":
            reach(tab, "form [name=name]")
        else:
            push("form [name=name]")
        tab.type("North quay")
        dates = tab.run("""(() => { const t = [...document.querySelectorAll('main [role=tab]')].find((b) => b.textContent.trim() === 'Dates');
          t.id = "dates-tab"; return "#dates-tab"; })()""")
        if by == "keyboard":
            reach(tab, "#dates-tab, [role=tab][aria-selected=true]")   # (the tabs are one stop: the arrows go between them)
            for kind in ("keyDown", "keyUp"):
                tab.call("Input.dispatchKeyEvent", type=kind, key="ArrowRight", code="ArrowRight", windowsVirtualKeyCode=39)
            tab.until("document.activeElement.id === 'dates-tab' || document.getElementById('dates-tab').ariaSelected === 'true'")
        else:
            push(dates)
        cells = tab.run(CELLS)
        since, depth = cells["since"], cells["depth"]
        assert (since[1] == depth[1] and since[0] < depth[0]) if width > 500 else (since[0] == depth[0] and since[1] < depth[1]), cells
        if by == "keyboard":
            reach(tab, "form [name=depth]")
        else:
            push("form [name=depth]")
        tab.type("4")
        push('form[action="/records/Berth"] button.primary', loads=True)
    made = hub.records.search("Berth", limit=None)
    assert [(r["name"], r["depth"]) for r in made] == [("North quay", 4)]

    # the text is what an overlay ships: another organization that ships it shows the same form; and what nobody touched is as it was
    text = in_force(hub, "screen", "berth-create")
    assert in_force(hub, "screen", "moor") == left
    overlay = Path(workshop_overlay(tmp_path / "overlay"))
    (overlay / "types" / "Berth.json").write_text(json.dumps(NAMED))
    (overlay / "screens").mkdir(exist_ok=True)
    (overlay / "screens" / "berth-create.json").write_text(text)
    other = Hub(tmp_path / "state", pack=str(overlay))
    other.install(str(overlay))
    assert in_force(other, "screen", "berth-create") == text
    assert other.screen_for(other.record_type("Berth"), "create").tabs == hub.screen_for(hub.record_type("Berth"), "create").tabs


def test_a_screen_of_cards_is_made_from_nothing_with_a_list_an_action_gives(listed):
    """``beside``: the screen of cards drawn beside a record's page (#770), which holds widgets only."""
    hub, refs = listed
    own_code(hub, listing(reads=[], code=ROWS))
    with opened(hub) as tab:
        tab.go("/define/types/Slip", "rana")
        tab.press('a.btn[href="/define/screens/new?for=Slip"]')
        tab.until("!!document.querySelector('.dz-palette [data-kind]')")
        still(tab)
        tab.click("#dz-settings")
        tab.click("#dz-shown")
        done(tab)
        tab.run("""document.querySelector('.dz-palette [data-kind="widget:list"]').focus()""")
        press(tab, "Enter")
        tab.until('document.querySelector("dialog.sp[open] #dz-w-lists")')
        tab.run('(() => { const s = document.getElementById("dz-w-lists"); s.value = "action"; s.dispatchEvent(new Event("change")); })()')
        tab.until('document.getElementById("dz-w-action")?.value === "own.open"')
        done(tab)
        tab.until('document.querySelector("#dz-status .done")')
        tab.fill("note", "what is open, beside the page")
        tab.press("#dz-propose button.primary")
        sid = next(r["screen_id"] for r in hub.db[hub.KINDS["screen"][0]].find({"status": "proposed"}))
        tab.go(f"/define/screens/{sid}", "amara")
        assert "List" in tab.run("document.querySelector('.screen-proposed').innerText")   # the card is named, not only its JSON
        tab.press('form[action$="/approve"] button')
    widgets = [t for t in remarks.raw(in_force(hub, "screen", sid))["tab"] if t["fields"]]
    assert [x["action"] for t in widgets for x in t["fields"]] == ["own.open"], widgets
    # the specification now has the place beside the type's pages and offers the screen there; picked and approved, a record shows the
    # card with what the action gives
    standard = f"{SCREENS}/standard"
    lines = [r for r in hub.records.read(SCREENS, "standard")["screens"]]
    change(hub, standard, screens=lines)
    assert f'value="{sid}"' in _get(hub, "liam", f"/records/{standard}?edit=1")
    hub.update_record(M(hub, "liam"), standard, {"screens": [*lines, {"type": "Slip", "action": "beside", "screen": sid}]})
    approve(hub, standard)
    # and the place's own "New screen" starts as one that is shown, which is what can hold a card
    assert boot(_get(hub, "rana", "/define/screens/new?for=Slip&use=beside"))["doc"]["screen"]["shows"] is True
    rtype, rid = refs["slip"].split("/")
    with opened(hub) as tab:
        tab.go(f"/records/{rtype}/{rid}", "amara")
        tab.until("document.querySelector('main').innerText.includes('Open audits') || document.querySelector('main').innerText.includes('What is open')")
        said = tab.run("document.querySelector('main').innerText")
        assert any(r["title"] in said for r in hub.records.search("Audit", limit=None)), said
