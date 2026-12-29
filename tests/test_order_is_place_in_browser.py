"""A row of a list in manual order put in its place as a person puts it there (``assets.py``, ``ranked``), in headless Chrome over the
running app, at a computer's width and at a phone's: with the mouse, and with Alt and the arrows. Nothing of it makes a version of the
record, and what a second person did to the same list meanwhile is kept.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from test_change_in_place_in_browser import sideways
from test_workflow_editor_in_browser import ALT, Driven
from yardspace import basins, make

pytestmark = pytest.mark.integration   # a browser

SIZES = [(1280, 900), (390, 844)]
CRATE = {"id": "Pallet", "label": "Pallet", "key": "PLT", "scheme": "yardwork", "title": "{name}", "field": [{"name": "name", "required": True}]}
PARCEL = {"id": "Parcel", "label": "Parcel", "key": "PCL", "scheme": "yardwork", "title": "{name}", "owner": ["Basin"],
          "field": [{"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in"}, {"name": "rank", "rank": True, "show": False},
                    {"name": "pallet", "type": "reference", "target": ["Pallet"], "section": True}]}


@pytest.fixture
def quay(monkeypatch, tmp_path):
    """``(hub, {name: ref})``: four parcels on two pallets in Harbour, and a view of a basin that lists them by pallet."""
    hub, ids = basins(monkeypatch, tmp_path)
    una, finn = hub.member("una"), hub.member("finn")
    view = {"id": "quay", "title": "On the quay", "of": "Basin", "widget": [
        {"kind": "list", "type": "Parcel", "title": "Parcels", "where": "record.owned_by under of", "order": "rank", "sections": "pallet"}]}
    for doc in (CRATE, PARCEL):
        hub.approve(finn, "type", doc["id"], hub.propose("type", una, json.dumps(doc), "for the quay")["version"])
    hub.save_view(una, json.dumps(view), "for the quay")
    for name in ("North", "South"):
        ids[name] = f"Pallet/{hub.create_record(una, 'Pallet', {'name': name})['id']}"
    for name, pallet in (("Rope", "North"), ("Paint", "North"), ("Shackles", "North"), ("Lamp", "South")):
        ids[name] = make(hub, "Parcel", name, ids["Harbour"], pallet=ids[pallet])
    return hub, ids


@contextlib.contextmanager
def opened(hub, ids, window):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        chrome, tab, _ = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/views/quay?of={ids['Harbour']}",
                                                        cookie=("nova_as", "una"), window=window))
        d = Driven(chrome, tab)
        d.until("document.readyState === 'complete' && document.querySelectorAll('[data-place][draggable=true]').length === 4")
        yield d


def row(ids, name: str) -> str:
    return f'[data-place="{ids[name]}"]'


def dragged(d, start: str, onto: str, part: float) -> None:
    """The row ``start`` dragged with the mouse to ``part`` of the height of ``onto``, and let go."""
    x, y = d.at(start, 0.9)
    d.call("Input.setInterceptDrags", enabled=True)
    d.mouse("mouseMoved", x, y)
    d.mouse("mousePressed", x, y)
    for i in range(1, 5):   # far enough for the browser to start a drag of its own
        d.mouse("mouseMoved", x - 4 * i, y + 3 * i, held=True)
    data = d.chrome.event("Input.dragIntercepted")["data"]
    x, y = d.at(onto, 0.5, part)
    for kind in ("dragEnter", "dragOver", "drop"):
        d.call("Input.dispatchDragEvent", type=kind, x=x, y=y, data=data)
    d.mouse("mouseReleased", x, y)
    d.call("Input.setInterceptDrags", enabled=False)
    d.settle()


def listed(d, **want: str) -> None:
    """Waits until the page lists the parcels so: the names under each section's title, whatever the order of the sections."""
    says = ("Object.fromEntries([...document.querySelectorAll('.rank-sec')].map((s) => [s.getAttribute('aria-label'), "
            "[...s.querySelectorAll('[data-place]:not(.pending)')].map((r) => [...r.querySelectorAll('a[href]')].map((a) => a.textContent.trim()).join('')).join(' ')]))")
    d.until(f"((is, want) => Object.keys(want).every((k) => is[k] === want[k]))({says}, {json.dumps(want)})")


def versions(hub, ids) -> dict:
    return {n: hub.db.record_versions.count({"type": "Parcel", "id": ids[n].split("/")[1]}) for n in ("Rope", "Paint", "Shackles", "Lamp")}


@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_a_row_is_dragged_to_a_place_and_into_another_section_with_no_version(quay, window):
    hub, ids = quay
    with opened(hub, ids, window) as d:
        dragged(d, row(ids, "Shackles"), row(ids, "Rope"), 0.2)
        listed(d, North="Shackles Rope Paint", South="Lamp")
        dragged(d, row(ids, "Rope"), row(ids, "Lamp"), 0.2)
        listed(d, North="Shackles Paint", South="Rope Lamp")
        assert not sideways(d)
    assert set(versions(hub, ids).values()) == {1}
    put = hub.db.events.find({"action": "record.placed"}, sort=[("seq", 1)])
    assert [(e["subject"], e["actor"], sorted(e["data"]["listed"])) for e in put] == \
        [(ids["Shackles"], "una", ["rank"]), (ids["Rope"], "una", ["pallet", "rank"])]


@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_alt_and_an_arrow_puts_a_row_one_place_on_and_keeps_the_focus(quay, window):
    hub, ids = quay
    with opened(hub, ids, window) as d:
        d.run(f"document.querySelector({json.dumps(row(ids, 'Rope') + ' a')}).focus()")
        d.key("ArrowDown", ALT)
        listed(d, North="Paint Rope Shackles")
        d.until(f"document.activeElement.closest({json.dumps(row(ids, 'Rope'))})")
        d.key("ArrowDown", ALT)
        listed(d, North="Paint Shackles Rope")
    assert set(versions(hub, ids).values()) == {1}


def test_a_row_dropped_on_a_page_drawn_before_someone_else_dropped_one_there_goes_beside_it(quay):
    """The page still shows Rope above Paint when it is dropped between them, where Finn has put Lamp meanwhile."""
    hub, ids = quay
    with opened(hub, ids, SIZES[0]) as d:
        hub.place_record(hub.member("finn"), ids["Lamp"], after=ids["Rope"], before=ids["Paint"], sections="pallet", section=ids["North"])
        dragged(d, row(ids, "Shackles"), row(ids, "Paint"), 0.2)
        listed(d, North="Rope Shackles Lamp Paint")
    assert set(versions(hub, ids).values()) == {1}
