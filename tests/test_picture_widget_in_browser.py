"""A view with a picture, in headless Chrome (issue #511): its drawing runs there, it is drawn again after a value beside it is changed, and
the editor puts a picture on a view by picking it. Goes through tests/chrome_helper.py."""
import json

import pytest

from conftest import M
from test_picture_widget import Boards
from test_pictures_in_browser import DRAWN, UNTIL, opened
from yard_world import at

pytestmark = pytest.mark.integration   # a browser


@pytest.fixture
def boards(hub):
    return Boards(hub)


def test_a_drawing_runs_on_a_view_and_again_after_a_value_beside_it_is_changed(boards):
    boards.view("morning", {"kind": "table", "title": "Jobs", "type": "Job", "columns": ["title", "points"], "where": "record.title == 'Door'", "edit": True},
                boards.widget(boards.plan(drawing=at(boards.drawing()))))
    with opened(boards.hub, "amara", "/views/morning") as (chrome, tab, run):
        assert run(DRAWN + ".then(() => 1)") == 1
        assert run("document.querySelectorAll('.pic-tabs:not([hidden])').length") == 1
        chrome.call("Page.enable", {}, tab)
        run("document.querySelector('a[data-ip-field=points]').click()")
        run("until(() => document.querySelector('.ip-open form')).then((f) => { f.querySelector('[name=points]').value = '8'; f.requestSubmit(); })")
        chrome.event("Page.loadEventFired", lambda p: True)
        run(UNTIL + " 1")
        assert run(DRAWN + ".then(() => document.querySelector('a[data-ip-field=points]').firstChild.textContent)") == "8"


def test_the_editor_puts_a_picture_on_a_view_by_picking_it(boards):
    hub = boards.hub
    first, last = boards.plan(chart="bars", data=[{"query": "type = Job", "by": "status", "totals": "count as n"}]), boards.plan()
    boards.view("morning", boards.widget(first))
    hub.update_record(M(hub, "liam"), first, {"title": "Load in March"})
    text = "JSON.parse(document.getElementById('dz-toml').value || '{}').widget"   # empty until the page has written it
    with opened(hub, "rana", "/define/views/morning/edit") as (_, _, run):
        shown = "until(() => (document.querySelector('.dz-body .picture') || {}).textContent)"
        assert "To do" in run(shown)
        run("document.querySelector('#dz-canvas .dz-w').click()")
        assert run("until(() => document.getElementById('dz-newest')).then((b) => b.textContent)") == "Show version 2, the newest"
        run("document.getElementById('dz-newest').click()")
        run("document.querySelector('#dz-palette [data-kind=picture]').click()")
        run(f"until(() => [...document.querySelectorAll('#dz-panel select')].find((s) => [...s.options].some((o) => o.value === '{last}')))"
            f".then((s) => {{ s.value = '{last}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); }})")
        run("document.querySelector('.dz-mode [data-mode=code]').click()")
        got = run("until(() => { const w = " + text + "; return w && w.length === 2 && w[1].picture === " + json.dumps(last) + " && w; })")
    assert [{k: v for k, v in w.items() if k != "grid"} for w in got] == [
        {"kind": "picture", "picture": first, "version": 2}, {"kind": "picture", "picture": last, "version": 1}]
