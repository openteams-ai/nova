"""A picture made a tab of its space where a person is (tests/test_picture_tab.py), in headless Chrome over the running app: from the picture's
menu to the new tab, and in the editor from following the picture to keeping one version of it. Goes through tests/chrome_helper.py."""
import json

import pytest

from conftest import M
from test_picture_tab import tabs  # noqa: F401 - a fixture
from test_space_views_in_browser import opened

pytestmark = pytest.mark.integration   # it needs a browser


def test_a_picture_is_shown_as_a_tab_from_its_menu_and_may_be_held_still(tabs):  # noqa: F811
    ref = tabs.picture()
    widget = lambda: [{k: v for k, v in w.items() if k != "grid"} for w in json.loads(tabs.hub.view("what-is-written").source)["widget"]]  # noqa: E731
    with opened(tabs.hub, f"/records/{ref}", (1280, 900), who="amara") as d:
        d.click(".rec-menu > summary")
        d.click(f".rec-menu a[href='/records/{ref}/tab']")
        d.until("document.querySelector('dialog[open] input[name=name]')")
        assert d.run("document.querySelector('dialog[open] input[name=name]').value") == "What is written"
        d.click("dialog[open] button.primary")
        d.chrome.event("Page.loadEventFired")
        assert d.run("location.pathname + location.search + location.hash") == f"/records/{tabs.website}?tab=view-what-is-written#tabs"   # it opens at its tabs
        assert "Write the pages" in d.run("document.querySelector('main .picture').textContent") and widget() == [{"kind": "picture", "picture": ref}]
        d.click(".view-acts a[href$='/edit']")
        d.chrome.event("Page.loadEventFired")
        d.until("(document.querySelector('.dz-body .picture') || {}).textContent")
        d.click("#dz-canvas .dz-w")
        d.until("document.querySelector('#dz-follow')")
        assert d.run("document.querySelector('#dz-follow').textContent") == "Keep version 1"
        d.click("#dz-follow")
        d.until("document.querySelector('#dz-follow').textContent === 'Follow the picture'")
        d.click("dialog.sp [data-primary]")
        d.click("#dz-propose button.primary")
        d.chrome.event("Page.loadEventFired")
    assert widget() == [{"kind": "picture", "picture": ref, "version": 1}]


def test_on_a_phone_a_picture_becomes_a_tab_of_the_space_that_is_chosen(tabs):  # noqa: F811
    ref = tabs.picture()
    tabs.hub.add_to_space(M(tabs.hub, "amara"), ref, tabs.fair)
    with opened(tabs.hub, f"/records/{ref}", (390, 844), who="amara") as d:
        d.click(".rec-menu > summary")
        d.click(f".rec-menu a[href='/records/{ref}/tab']")
        d.until("document.querySelector('dialog[open] select[name=space]')")
        assert d.run("[...document.querySelectorAll('dialog[open] option')].map(o => o.textContent)") == ["", "Website", "Spring fair"]
        assert d.run("(() => { const r = document.querySelector('dialog[open]').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()")
        d.run(f"document.querySelector('dialog[open] select[name=space]').value = '{tabs.fair}'")
        d.click("dialog[open] button.primary")
        d.chrome.event("Page.loadEventFired")
        assert d.run("location.pathname + location.search") == f"/records/{tabs.fair}?tab=view-what-is-written"
        assert "Write the pages" in d.run("document.querySelector('main .picture').textContent")
