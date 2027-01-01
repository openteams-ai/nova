"""A viewer widget in headless Chrome (#771): it is put on a record's page on the canvas with the keyboard, and on the page it
stays the frame it was while a save of the file has the rest of the page drawn again.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import base64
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
