"""The left panel in a browser (tests/test_panel.py): a space opens where it stands, by the mouse and by the keyboard; what is in it is fetched then; what is
open stays open on the next page; the collapsed panel and a phone. Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json

import pytest

import panel_yard as py
from conftest import M
from nova import schema
from test_change_in_place_in_browser import sideways
from test_space_views_in_browser import opened
from test_workflow_editor_in_browser import _KEYS

pytestmark = pytest.mark.integration   # it needs a browser

_KEYS.update({"ArrowRight": (39, "ArrowRight", ""), "ArrowLeft": (37, "ArrowLeft", ""), "m": (77, "KeyM", "m")})
PANEL = "document.querySelector('.ot-panel')"
SAID = """((id) => Array.from(document.querySelectorAll(`.ot-panel details[data-id="${id}"] > ul a.ot-name`)).filter((a) => !a.closest('details:not([open]) > ul')).map((a) => a.querySelector('.ot-title').textContent))"""
FOCUSED = "document.activeElement.querySelector('.ot-title')?.textContent"


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def y(hub):
    return py.yard(hub)


def chevron(node: str) -> str:
    return f'.ot-panel details[data-id="{node}"] > summary .ot-chev'


def link(node: str) -> str:
    return f'.ot-panel details[data-id="{node}"] > summary a.ot-name'


def is_open(d, node: str) -> bool:
    return d.run(f"document.querySelector('.ot-panel details[data-id=\"{node}\"]').open")


def under(d, node: str) -> list[str]:
    return d.run(f"{SAID}({json.dumps(node)})")


def kept(d) -> None:
    """What was opened and folded has reached the server."""
    d.run(f"{PANEL}.settled()")


@pytest.mark.parametrize("window", [(1440, 900), (390, 844)])
def test_a_space_opens_where_it_stands_and_the_next_page_has_it_open(hub, y, window):
    with opened(hub, f"/records/{y['Office manual']}", window, who="una") as d:
        d.until("window.PH")
        if window[0] < 600:   # on a phone it is behind its button
            assert not d.run(f"{PANEL}.getBoundingClientRect().right > 1 && !!{PANEL}.offsetParent && getComputedStyle({PANEL}.closest('.side')).visibility !== 'hidden' && !document.querySelector('.menu-toggle').offsetParent")
            d.click(".menu-toggle")
        assert not is_open(d, y["Harbour project"])
        was = d.run("location.href")
        d.click(chevron(y["Harbour project"]))
        d.until(f"{SAID}({json.dumps(y['Harbour project'])}).includes('Contracts')")
        assert under(d, y["Harbour project"]) == ["List", "Board", "Calendar", "Due this month", "Contracts", "Reports", "Notes", "Tasks"]
        assert d.run("location.href") == was and is_open(d, y["Office manual"]) and sideways(d) <= 0
        d.click(chevron(y["Contracts"]))
        d.until(f"{SAID}({json.dumps(y['Contracts'])}).includes('Lease')")
        d.click(chevron(y["Office manual"]))   # folded by hand, on its own page
        kept(d)
        d.run(f"location.href = '/records/{y['Handbook']}'")
        d.chrome.event("Page.loadEventFired")
        d.until("window.PH")
        assert under(d, y["Contracts"]) == ["Older", "Lease"]      # drawn so by the server
        assert is_open(d, y["Office manual"])                      # the page is of what is in it
        assert d.run("document.querySelectorAll('.ot-panel a[aria-current=page]').length") == 1
        kept(d)
    assert hub.panel_kept(M(hub, "una"))["open"][-1] == y["Office manual"]


def test_the_keyboard_opens_reads_and_folds_it_as_a_tree(hub, y):
    with opened(hub, "/", (1440, 900), who="una") as d:
        d.until("window.PH")
        d.run(f"document.querySelector({json.dumps(link(y['Harbour project']))}).focus()")
        d.key("ArrowRight")
        d.until(f"{SAID}({json.dumps(y['Harbour project'])}).length === 8")
        assert d.run(FOCUSED) == "Harbour project"
        d.key("ArrowRight")
        assert d.run(FOCUSED) == "List"
        for _ in range(4):
            d.key("ArrowDown")
        assert d.run(FOCUSED) == "Contracts"
        assert d.run("document.querySelectorAll('.ot-panel [tabindex=\"0\"]').length") <= 4   # one stop, and the buttons of its row
        d.key("ArrowLeft")
        assert d.run(FOCUSED) == "Harbour project"
        d.key("ArrowLeft")
        assert not is_open(d, y["Harbour project"])
        kept(d)
    assert hub.panel_kept(M(hub, "una")) == {"open": [], "shut": [y["Harbour project"]], "pins": []}


def test_what_could_not_be_read_is_said_and_may_be_asked_again(hub, y):
    with opened(hub, "/", (1440, 900), who="una") as d:
        d.until("window.PH")
        d.run("(() => { const was = window.fetch; window.fetch = (u, o) => String(u).startsWith('/panel/in') ? Promise.reject(new Error('gone')) : was(u, o); window.back = () => { window.fetch = was; }; })()")
        d.click(chevron(y["Harbour project"]))
        d.until("document.querySelector('.ot-panel .ot-again')")
        d.run("window.back()")
        d.click(".ot-panel .ot-again")
        d.until(f"{SAID}({json.dumps(y['Harbour project'])}).includes('Reports')")
        assert not d.run("!!document.querySelector('.ot-panel .ot-again')")


def test_collapsed_it_is_a_tile_for_each_space(hub, y):
    hub.panel_fold(M(hub, "una"), [y["Harbour project"]])
    with opened(hub, "/", (1440, 900), who="una") as d:
        d.until("window.PH")
        assert "Contracts" in under(d, y["Harbour project"])
        d.click(".pane-toggle[data-col=side]")
        d.until("document.documentElement.classList.contains('side-icons')")
        tiles = d.run("Array.from(document.querySelectorAll('.ot-panel a.ot-name')).filter((a) => a.offsetParent).map((a) => a.querySelector('.ot-title').textContent)")
        assert [t for t in tiles if t in ("Setup", "Empty shelf", "Harbour project", "Office manual", "List", "Contracts", "Tasks")] == ["Setup", "Empty shelf", "Harbour project", "Office manual"]
        wide = d.run("Array.from(document.querySelectorAll('.ot-panel a.ot-name')).filter((a) => a.offsetParent).map((a) => a.getBoundingClientRect()).every((r) => r.height >= 32 && r.right <= 60)")
        assert wide and sideways(d) <= 0


def test_the_panel_stays_as_far_down_as_it_was(hub, y):
    for n in range(20):
        py.space(hub, f"Slip {n:02}")
    with opened(hub, "/", (1440, 500), who="una") as d:
        d.until("window.PH")
        d.run("document.getElementById('side').scrollTop = 300")
        d.run("location.href = '/board'")
        d.chrome.event("Page.loadEventFired")
        assert d.run("document.getElementById('side').scrollTop") == 300


def test_a_record_is_moved_from_the_panel_to_a_place_that_is_not_drawn(hub, y):
    hub.panel_fold(M(hub, "una"), [y["Harbour project"]])
    with opened(hub, "/", (1440, 900), who="una") as d:
        d.until("window.PH")
        d.run(f"document.querySelector('.ot-panel a[href=\"/records/{y['Notes']}\"]').focus()")
        d.key("m")
        d.until("Array.from(document.querySelectorAll('.ot-picker select option')).some((o) => o.textContent.includes('Older'))")
        d.run(f"document.querySelector('.ot-picker select').value = {json.dumps(y['Older'])}")
        d.click(".ot-picker .ot-actions button.primary, .ot-picker .ot-actions button:last-child")
        d.until("document.querySelector('.ot-note')")
    assert schema.ref_of(hub.read_record(M(hub, "una"), y["Notes"])["owned_by"]) == y["Older"]
