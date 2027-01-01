"""A picture put on a record's page (#511), in headless Chrome, wide and on a phone: added on the canvas from its palette, approved, drawn
on the page by its sealed code; and nothing of it for who may not open it, on the page or on the canvas."""
import os

import pytest

from conftest import M
from nova import drawings
from test_change_in_place_in_browser import sideways
from test_pictures import CODE
from test_screen_canvas import in_force
from test_screen_pictures import Orchards, screen
from test_screens import put
from test_space_views_in_browser import opened
from yard_world import at

pytestmark = pytest.mark.integration   # it needs a browser

FRAME = "document.querySelector('.scr-listed .picture iframe') && !document.querySelector('.scr-listed .picture [data-box] button')"
CANVAS = "document.querySelector('#dz-canvas').innerText"


def shot(d, window, name: str) -> None:
    assert sideways(d) <= 0, name
    if shots := os.environ.get("NOVA_TEST_SHOTS"):
        d.screenshot(f"{shots}/screen-{window[0]}-{name}.png")


@pytest.mark.parametrize("window", [(1440, 900), (390, 844)], ids=["wide", "phone"])
def test_a_picture_is_put_on_a_page_and_drawn_there(hub, window):
    world = Orchards(hub)
    amara = M(hub, "amara")
    code = world.make("Drawing", by="liam", name="Boxes", code=CODE)
    hub.move_record(M(hub, "liam"), code, "review")
    hub.move_record(amara, code, "in-force", signature={"meaning": drawings.APPROVED, "seen": hub.record_digest(amara, code)})
    hub.update_record(amara, world.ref, {"drawing": at(code), "title": "The fair's work"})
    put(hub, "screen", screen())
    put(hub, "type", {"id": "Orchard", "label": "Orchard", "plural": "Orchards", "key": "ORCH", "scheme": "workshop-visits", "title": "{name}",
                      "owner": ["Space"], "field": [{"name": "name", "label": "Name", "type": "string", "required": True}],
                      "screens": {"view": "orchard-page"}})
    rec = f"Orchard/{hub.create_record(amara, 'Orchard', {'name': 'Gagnon Orchard', 'owned_by': at(world.website)})['id']}"

    with opened(hub, "/define/screens/orchard-page/edit?for=Orchard", window, who="amara") as d:
        d.until("document.querySelector('#dz-status .done') && document.querySelector('[data-kind=\"widget:picture\"]')")
        d.click('[data-kind="widget:picture"]')
        d.until("document.getElementById('dz-w-picture')")
        d.run(f"(() => {{ const s = document.getElementById('dz-w-picture'); s.value = '{world.ref}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")
        d.until(f"{CANVAS}.includes(\"The fair's work\") && document.querySelector('#dz-status .done')")
        shot(d, window, "1-canvas-settings")
        d.click("dialog.sp [data-primary]")
        d.until("document.querySelector('#dz-canvas .picture') && document.querySelector('#dz-status .done')")
        shot(d, window, "2-canvas")
        d.run("document.querySelector('[name=note]').value = 'the fair beside it'")
        d.click("#dz-propose button.primary")
        d.chrome.event("Page.loadEventFired")
    waiting = next(v for v in hub.definition_versions("screen", "orchard-page") if v["status"] == "proposed")
    hub.approve(M(hub, "rana"), "screen", "orchard-page", waiting["version"])
    assert world.ref in in_force(hub, "screen", "orchard-page")

    with opened(hub, f"/records/{rec}", window, who="amara") as d:
        d.until(FRAME)
        d.until("document.querySelector('.scr-listed iframe').getBoundingClientRect().height > 0")
        d.run("document.querySelector('.scr-listed').scrollIntoView()")
        shot(d, window, "3-page")

    with opened(hub, f"/records/{rec}", window, who="rana") as d:
        d.until("document.querySelector('main h1')")
        html = d.run("document.documentElement.innerHTML")
        assert "fair's work" not in html and world.ref not in html and not d.run("!!document.querySelector('.picture, .scr-listed')")
        shot(d, window, "4-page-not-open")

    with opened(hub, "/define/screens/orchard-page/edit?for=Orchard", window, who="rana") as d:
        d.until("document.querySelector('#dz-status .done')")
        d.until(f"{CANVAS}.includes('not open to you')")
        html = d.run("document.documentElement.innerHTML")
        assert "fair's work" not in html and world.ref not in html
        shot(d, window, "5-canvas-not-open")
