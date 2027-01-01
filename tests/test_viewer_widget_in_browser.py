"""A viewer widget in headless Chrome (#771): it is put on a record's page on the canvas with the keyboard, and on the page it
stays the frame it was while a save of the file has the rest of the page drawn again.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import base64
import json
import os

import pytest

from conftest import M
from dmslib import collabora as cool
from test_collabora_connector import mock_cool, server  # noqa: F401 - fixtures
from test_screen_canvas_in_browser import approve_screen, done, kept, press, propose, still
from test_screens import put
from test_type_form_in_browser import opened
from test_viewer_widget import BINDER, binder, installed, page_screen, scan

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("field_lists_of_old")]   # a browser

VIEW = {"id": "binder-paper", "title": "Paper", "of": "Binder", "widget": [{"kind": "collabora.viewer", "title": "The scan", "of": "scan"}]}
FRAME = 'document.querySelector(".rec-tab iframe.doc-office")'


def picture(page, name: str) -> None:
    """Kept for a person to look at, where NOVA_TEST_PICTURES names a folder."""
    if folder := os.environ.get("NOVA_TEST_PICTURES"):
        with open(os.path.join(folder, f"{name}.png"), "wb") as f:
            f.write(base64.b64decode(page.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]))


def test_a_viewer_is_placed_and_its_frame_stays_while_the_page_is_drawn_again(hub, server):
    installed(hub)
    put(hub, "type", BINDER)
    put(hub, "screen", page_screen())
    put(hub, "type", {**BINDER, "screens": {"view": "binder-page"}})
    held = scan(hub)
    rec = binder(hub, scan=held)
    with opened(hub) as tab:
        tab.go("/define/screens/binder-page/edit")
        tab.until('document.querySelector("#dz-status .done")')
        still(tab)
        tab.run("""document.querySelector('.dz-palette [data-kind="widget:collabora.viewer"]').focus()""")
        press(tab, "Enter")
        tab.until('document.getElementById("dz-w-of")?.value === "scan"')
        tab.until('document.querySelector("#dz-canvas")?.textContent.includes("The file in Scan is shown here.") '
                  '&& document.querySelector("#dz-status .done")')
        picture(tab, "canvas-1440")
        done(tab)
        propose(tab)
    assert kept(hub, "binder-page")["tab"][0]["fields"][-1] == {"widget": "collabora.viewer", "of": "scan"}
    approve_screen(hub, "binder-page")
    with opened(hub) as tab:
        tab.go(f"/records/Binder/{rec['id']}", "amara")
        tab.until(f'{FRAME}?.contentDocument?.readyState === "complete"')
        picture(tab, "record-1440")
        tab.run(f"{FRAME}.mine = true")
        tab.run("window.watched = document.querySelector('[data-files-watch]').dataset.filesStamp")
        newer = hub.add_file(M(hub, "amara"), "Binder", cool.blank_document("odt") + b" ", "Newer.odt", cool.mime_of("odt"))
        hub.update_record(M(hub, "amara"), f"Binder/{rec['id']}", {"scan": newer})
        tab.until('document.querySelector(".rec-tab figure[data-doc] > .rec-file-head b")?.textContent === "Newer.odt"')
        assert tab.run(f"{FRAME}.mine") is True
    with opened(hub, window=(390, 900)) as tab:
        tab.go(f"/records/Binder/{rec['id']}", "amara")
        tab.until(FRAME)
        picture(tab, "record-390")
        assert tab.run("document.documentElement.scrollWidth") <= 390


def test_the_view_editor_keeps_one_and_says_which_field_it_shows(hub, server):
    installed(hub)
    put(hub, "type", BINDER)
    hub.save_view(M(hub, "amara"), json.dumps(VIEW))
    with opened(hub) as tab:
        tab.go("/define/views/binder-paper/edit", "amara")
        tab.until('document.querySelector("#dz-canvas .dz-w")')
        tab.run('document.querySelector("#dz-canvas .dz-w").focus()')
        press(tab, "Enter")
        tab.until('document.getElementById("dz-w-title")?.value === "The scan"')
        assert "It shows the file in the field scan" in tab.run("document.body.innerText")
        tab.until('document.getElementById("dz-canvas").textContent.includes("The file in the field scan of the record is shown here.")')
        assert "Document viewer" in tab.run("document.body.innerText")
        picture(tab, "view-editor-1440")
        tab.run('(() => { const i = document.getElementById("dz-w-title"); i.value = "Paper"; i.dispatchEvent(new Event("input")); })()')
        tab.until('document.querySelector("#dz-status .done")')
        done(tab)
        tab.fill("note", "a shorter title")
        tab.press("#dz-propose button.primary")
        tab.until('location.pathname === "/views/binder-paper"')
    saved, = json.loads(hub.view("binder-paper").source)["widget"]
    assert {k: v for k, v in saved.items() if k != "grid"} == {**VIEW["widget"][0], "title": "Paper"}


def test_the_viewer_is_placed_with_the_keyboard_alone(hub, server):
    installed(hub)
    put(hub, "type", BINDER)
    put(hub, "screen", page_screen())
    with opened(hub) as tab:
        tab.go("/define/screens/binder-page/edit")
        tab.until('document.querySelector("#dz-status .done")')
        still(tab)
        for _ in range(200):
            for kind in ("keyDown", "keyUp"):
                tab.call("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab", windowsVirtualKeyCode=9)
            tab.settle()
            if tab.run("""document.activeElement.matches('.dz-palette [data-kind="widget:collabora.viewer"]')"""):
                break
        else:
            pytest.fail("Tab never reaches the viewer")
        press(tab, "Enter")
        tab.until('document.getElementById("dz-w-of")?.value === "scan"')
