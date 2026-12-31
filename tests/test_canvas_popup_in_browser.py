"""The settings of the view editor and the screen builder, in the popup the workflow editor has (``settingsPopup``), in
headless Chrome: opening a part and pressing Done changes nothing, on every shipped view and on screens; Cancel and Escape
leave the definition as it was, with one press to bring the changes back; one Done is one Undo.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json

import pytest

from conftest import M, snapshot_hub
from nova import web_access
from sbir_people import install_with_people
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


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("sbir:openteams:popup", "openteams", lambda h: install_with_people(h, "openteams"))


def test_every_shipped_view_is_the_same_after_each_part_was_opened_and_done(firm):
    hub = firm
    views = {v: hub.view(v).source for v in hub.view_ids() if hub.view(v).source}
    assert len(views) >= 4
    who = next(m["_id"] for m in hub.db.members.find() if hub.view_change_refusal(M(hub, m["_id"]), None, "create") is None)
    with opened(hub) as tab:
        for vid, source in views.items():
            tab.go("/define/views/new", who)
            settled(tab)
            got = script(tab, f"""
              mode("code"); await until(() => !document.getElementById("dz-code").hidden, "the text");
              const box = document.getElementById("dz-toml");
              box.value = {json.dumps(source)};
              mode("canvas"); await until(() => !document.getElementById("dz-main").hidden, "the canvas");
              const before = await text();
              const held = await everything();
              return JSON.stringify({{ before, held, after: await text() }});""")
            assert got["after"] == got["before"], vid
            assert len(got["held"]) == len(json.loads(got["before"])["widget"]) + 1 and all(got["held"]), (vid, got["held"])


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
