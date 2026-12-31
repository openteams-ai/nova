"""The settings of the view editor and the screen builder, in the popup the workflow editor has (``settingsPopup``), in
headless Chrome: opening a part and pressing Done changes nothing, on every shipped view and on screens; Cancel and Escape
leave the definition as it was, with one press to bring the changes back; one Done is one Undo.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json

import pytest

from test_screen_canvas_in_browser import PLACED, SHOWN_SCREEN, VIEWED
from test_screens import put
from test_screen_canvas import BERTH
from test_type_form_in_browser import opened

pytestmark = pytest.mark.integration   # a browser

# the text of what is edited, from the Code side, and the canvas again
HELPERS = """
const until = async (f, what) => { for (let n = 0; n < 750; n++) { if (f()) return; await new Promise((r) => setTimeout(r, 20)); } throw new Error("timed out: " + what); };
const mode = (m) => document.querySelector(`.dz-mode [data-mode="${m}"]`).click();
const text = async () => {
  mode("code"); await until(() => !document.getElementById("dz-code").hidden, "the text");
  const got = document.getElementById("dz-toml").value;
  mode("canvas"); await until(() => !document.getElementById("dz-main").hidden, "the canvas");
  return got;
};
const open = () => document.querySelector("dialog.sp[open]");
const cards = () => [...document.querySelectorAll("#dz-canvas .dz-w")];
const primary = () => document.querySelector("dialog.sp[open] [data-primary]").click();
const everything = async () => {   // each part and the whole document, opened and Done
  const held = [];
  const look = () => { held.push(document.querySelectorAll("#dz-panel input, #dz-panel select, #dz-panel a").length); primary(); };
  document.getElementById("dz-settings").click(); look();
  const tabs = document.querySelectorAll(".dz-tab").length || 1;
  for (let t = 0; t < tabs; t++) {
    const tab = document.getElementById("dz-tab-" + t);
    if (tab) tab.click();
    for (let i = 0; i < cards().length; i++) if (!cards()[i].hidden) { cards()[i].click(); look(); }
  }
  if (document.getElementById("dz-tab-0")) document.getElementById("dz-tab-0").click();
  return held;
};
"""


def script(tab, js: str):
    return json.loads(tab.run("(async () => {" + HELPERS + js + "})()"))


def settled(tab):
    tab.until('document.getElementById("dz-settings")?.textContent')


DETAILED = {"id": "berth-summary", "title": "Berth at a glance", "for": "Berth", "shows": True, "tab": [
    {"label": "Main", "fields": ["name", {"widget": "details", "title": "At a glance", "fields": ["since", "depth"]}]},
    {"label": "Dates", "fields": [{"field": "since", "width": 6}]}]}


def test_every_screen_is_the_same_after_each_part_was_opened_and_done(hub):
    put(hub, "type", BERTH)
    screens = [SHOWN_SCREEN, DETAILED, {**PLACED, "id": "berth-placed"}]
    for screen in screens:
        put(hub, "screen", screen)
    with opened(hub) as tab:
        for screen in screens:
            tab.go(f"/define/screens/{screen['id']}/edit")
            settled(tab)
            got = script(tab, """
              const before = await text();
              const held = await everything();
              return JSON.stringify({ before, held, after: await text() });""")
            assert got["after"] == got["before"], screen["id"]
            assert len(got["held"]) >= 3, (screen["id"], got["held"])


def titles(tab) -> list:
    return tab.run('[...document.querySelectorAll("#dz-canvas .dz-title")].map((t) => t.textContent)')


def rename(tab, words: str):
    tab.click("#dz-w-title")
    tab.run('document.getElementById("dz-w-title").select()')
    tab.type(words)


def escape(tab):
    for kind in ("keyDown", "keyUp"):
        tab.call("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape", windowsVirtualKeyCode=27)
    tab.settle()


def is_open(tab) -> bool:
    return tab.run('!!document.querySelector("dialog.sp[open]")')


def test_a_new_view_is_asked_for_a_title_and_no_problem_is_shown_for_a_name_nobody_typed(hub):
    said = 'document.getElementById("dz-status").textContent'
    with opened(hub) as tab:
        tab.go("/define/views/new")
        tab.until('document.getElementById("dz-settings").textContent')
        tab.click('#dz-palette [data-kind="table"]')
        tab.click("dialog.sp [data-primary]")
        tab.until(f'{said}.includes("Give it a title under") || {said}.includes("title:")')
        assert "title:" not in tab.run(said) and "id:" not in tab.run(said), tab.run(said)


def test_done_is_one_undo_and_cancel_or_escape_leave_the_view_as_it_was(hub):
    with opened(hub) as tab:
        tab.go("/define/views/new")
        tab.until('document.getElementById("dz-settings").textContent')
        add = '#dz-palette [data-kind="table"]'
        # a widget just added and cancelled was never there
        tab.click(add)
        assert is_open(tab) and tab.run('document.querySelector("dialog.sp [data-primary]").textContent') == "Add"
        tab.click("dialog.sp .sp-foot .secondary")
        assert not is_open(tab) and titles(tab) == [] and tab.run('document.getElementById("dz-undo").disabled')
        tab.click(add)
        rename(tab, "Open jobs")
        tab.click("dialog.sp [data-primary]")
        assert titles(tab) == ["Open jobs"]
        # two things set in one opening are one step
        tab.click("#dz-canvas .dz-w")
        rename(tab, "Jobs this week")
        tab.click("#dz-limit")
        tab.type("5")
        tab.click("dialog.sp [data-primary]")
        tab.click("#dz-undo")
        assert titles(tab) == ["Open jobs"]
        tab.click("#dz-canvas .dz-w")
        assert tab.run('document.getElementById("dz-limit").value') == ""
        tab.click("dialog.sp [data-primary]")
        tab.click("#dz-redo")
        assert titles(tab) == ["Jobs this week"]
        # Escape leaves it as it was, and one press brings the change back
        tab.click("#dz-canvas .dz-w")
        rename(tab, "Left out")
        escape(tab)
        assert not is_open(tab) and titles(tab) == ["Jobs this week"]
        tab.click(".sp-toast button")
        assert is_open(tab) and tab.run('document.getElementById("dz-w-title").value') == "Left out"
        tab.click("dialog.sp [data-primary]")
        assert titles(tab) == ["Left out"]
        # removed from the popup, and back with Undo
        tab.click("#dz-canvas .dz-w")
        tab.click("dialog.sp .sp-remove")
        assert titles(tab) == []
        tab.click(".sp-toast button")
        assert titles(tab) == ["Left out"]


def test_a_drawing_asked_for_while_the_mouse_is_down_waits_until_the_press_has_been_answered(hub):
    """The popup is the one place every editor is drawn again through: what is under the pointer is not replaced while it is held."""
    with opened(hub) as tab:
        tab.go("/define/views/new")
        tab.until('document.getElementById("dz-settings").textContent')
        tab.click('#dz-palette [data-kind="table"]')
        rename(tab, "Open jobs")
        spot = tab.run("""(() => { const r = document.querySelector("dialog.sp [data-primary]").getBoundingClientRect();
          window.held = document.querySelector("dialog.sp [data-primary]"); return [r.x + r.width / 2, r.y + r.height / 2]; })()""")
        at = {"x": spot[0], "y": spot[1], "button": "left", "clickCount": 1}
        tab.call("Input.dispatchMouseEvent", type="mousePressed", buttons=1, **at)
        tab.run("""(() => { const s = document.querySelector("dialog.sp .sp-body select");
          s.dispatchEvent(new Event("change", { bubbles: true })); })()""")   # what draws the popup again
        assert tab.run("window.held.isConnected")
        tab.call("Input.dispatchMouseEvent", type="mouseReleased", **at)
        tab.settle()
        assert not is_open(tab) and titles(tab) == ["Open jobs"]
