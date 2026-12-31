"""A value changed where a list shows it (tests/test_change_in_place.py), as a person does it: in headless Chrome over the
running app with the browser's own keys, mouse and finger, at a desktop's width and at a phone's.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

from chrome_helper import chrome_tab
from conftest import M
from nova.web.server import App, make_handler
from test_change_in_place import COLUMNS, _chore, _read, chores  # noqa: F401 - chores is a fixture
from test_manual_order import _versions
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser

DUE_LATE = "record.due == null or record.due < '2026-06-01'"
VIEW = {"id": "chores", "title": "Chores", "widget": [
    {"kind": "table", "title": "Chores to do", "type": "Chore", "columns": COLUMNS, "sort": "due", "where": DUE_LATE, "edit": True},
    {"kind": "count", "title": "Large ones", "type": "Chore", "where": "record.size == 'large'"},
    {"kind": "list", "title": "In order", "type": "Chore", "columns": ["name", "lead", "size"], "order": "rank", "edit": True}]}


@contextlib.contextmanager
def opened(hub, window=(1280, 900), who="amara", path="/views/chores"):
    hub.save_view(M(hub, "rana"), json.dumps(VIEW))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window) as (chrome, tab, _):
            yield Driven(chrome, tab)
    finally:
        httpd.shutdown()
        httpd.server_close()


def cell(ref: str, name: str, within: str = "table") -> str:
    return f'{within} a[data-ip="{ref}"][data-ip-field="{name}"]'


def focused(d) -> list:
    return d.run("[document.activeElement.dataset.ip || '', document.activeElement.dataset.ipField || '', document.activeElement.name || '']")


def shows(d, ref: str, name: str, within: str = "table") -> str:
    return d.run(f"document.querySelector({json.dumps(cell(ref, name, within))}).firstChild.textContent")


def sideways(d) -> int:
    return d.run("document.documentElement.scrollWidth - document.documentElement.clientWidth")


OPEN = "document.querySelector('.ip-open form')"
SHUT = "!document.querySelector('.ip-open')"


def test_a_value_is_changed_with_the_keyboard_alone(chores):
    hub, ref = chores, _chore(chores)
    with opened(hub) as d:
        d.run(f"document.querySelector({json.dumps(cell(ref, 'cost'))}).focus()")
        d.key("Enter")
        d.until(OPEN)
        assert focused(d)[2] == "cost"
        d.type("12.5")
        d.key("Escape")  # left as it was, and back where the person was
        d.until(SHUT)
        assert focused(d)[:2] == [ref, "cost"] and "cost" not in _read(hub, ref)
        d.key("Enter")
        d.until(OPEN)
        d.type("12.5")
        d.key("Enter")
        d.until(SHUT)
        d.until("document.activeElement.dataset.ipField === 'cost'")
        assert focused(d)[:2] == [ref, "cost"] and shows(d, ref, "cost") == "12.50"
        assert _versions(hub, ref) == 2
        # a choice, by its keys: it is saved with Enter as a box is
        d.run(f"document.querySelector({json.dumps(cell(ref, 'size'))}).focus()")
        d.key("Enter")
        d.until(OPEN)
        d.run("document.activeElement.value = 'large'")
        d.key("Enter")
        d.until(SHUT)
        d.until("document.activeElement.dataset.ipField === 'size'")
        assert _read(hub, ref)["size"] == "large"
        # what else the page says of it is drawn again too
        assert "1" in d.run("[...document.querySelectorAll('main .section, main .dash-num')].map((n) => n.textContent).find((t) => t.includes('Large ones'))")


def test_someone_else_changed_it_first_so_nothing_is_overwritten_until_you_say_so(chores):
    hub, ref = chores, _chore(chores)
    with opened(hub) as d:
        d.click(cell(ref, "due"))
        d.until(OPEN)
        hub.update_record(M(hub, "jo"), ref, {"due": "2026-05-05"})
        d.run("document.activeElement.value = '2026-04-01'")
        d.key("Enter")
        d.until("document.querySelector('.ip-open [role=alert]')")
        said = d.run("document.querySelector('.ip-open [role=alert]').textContent")
        assert f"{hub.member('jo')['name']} changed this record first" in said and "2026-05-05" in said
        assert _read(hub, ref)["due"] == "2026-05-05" and d.run("document.querySelector('.ip-open [name=due]').value") == "2026-04-01"
        d.click(cell(ref, "size"))  # another value is not opened over it, and nothing is saved by trying
        assert d.run("document.querySelectorAll('.ip-open').length") == 1 and _read(hub, ref)["due"] == "2026-05-05"
        d.key("Escape")
        d.until(SHUT)
        d.until("document.activeElement.dataset.ipField === 'due'")
        assert shows(d, ref, "due") == "2026-05-05"  # the list shows what it is now


def test_opening_another_value_saves_the_one_that_was_changed(chores):
    hub, ref = chores, _chore(chores)
    with opened(hub) as d:
        d.click(cell(ref, "cost"))
        d.until(OPEN)
        d.click(cell(ref, "size"))  # nothing was typed: nothing is saved
        d.until("document.querySelector('.ip-open [name=size]')")
        assert _versions(hub, ref) == 1
        d.run("document.activeElement.value = 'small'")
        d.click(cell(ref, "cost"))
        d.until("document.querySelector('.ip-open [name=cost]')")
        assert _read(hub, ref)["size"] == "small" and shows(d, ref, "size") == "Small"
        assert d.run("document.querySelectorAll('.ip-open').length") == 1


def test_a_record_the_list_no_longer_shows_is_said_with_a_way_to_it(chores):
    hub, ref = chores, _chore(chores)
    with opened(hub) as d:
        d.click(cell(ref, "due"))
        d.until(OPEN)
        d.run("document.activeElement.value = '2026-09-01'")
        d.key("Enter")
        d.until(SHUT)
        d.until("document.querySelector('[data-ip-area] .flash')")   # by the list it left; the other list still has it
        assert d.run("document.querySelector('[data-ip-area] .flash').closest('.section').querySelector('h2').textContent").startswith("Chores to do")
        assert "This list no longer shows it" in d.run("document.querySelector('[data-ip-area] .flash').textContent")
        assert d.run("document.activeElement.getAttribute('href')") == f"/records/{ref}" and _read(hub, ref)["due"] == "2026-09-01"


def test_a_row_people_drag_is_not_dragged_while_its_value_is_typed(chores):
    hub, ref = chores, _chore(chores)
    row = f'[data-ranked] [data-place="{ref}"]'
    with opened(hub) as d:
        assert d.run(f"document.querySelector({json.dumps(row)}).draggable") is True
        d.click(cell(ref, "size", "[data-ranked]"))  # it has none yet: the list offers to give it one
        d.until(OPEN)
        assert d.run(f"document.querySelector({json.dumps(row)}).draggable") is False
        d.key("Escape")
        d.until(SHUT)
        assert d.run(f"document.querySelector({json.dumps(row)}).draggable") is True


def test_it_is_changed_with_a_finger_at_a_phone_s_width(chores):
    hub, ref = chores, _chore(chores, size="small")
    with opened(hub, window=(390, 844)) as d:
        for within, name, value in (("table", "due", "2026-04-01"), ("[data-ranked]", "size", "large")):
            x, y = d.at(cell(ref, name, within))
            tall = d.run(f"document.querySelector({json.dumps(cell(ref, name, within))}).getBoundingClientRect().height")
            assert tall >= 32
            d.swipe((x, y))
            d.until(OPEN)
            d.settle()
            left, right, top, bottom = d.run("(() => { const r = document.querySelector('.ip-open').getBoundingClientRect(); "
                                             "return [r.left, r.right, r.top, r.bottom]; })()")
            assert d.run("Math.max(0, ...[...document.querySelectorAll('.tablewrap')].map((n) => n.scrollLeft))") == 0
            assert left >= 0 and right <= 390 and top >= 0 and bottom <= 844 and sideways(d) <= 0, (left, right, top, bottom)
            d.run(f"document.activeElement.value = {json.dumps(value)}")
            d.click(".ip-open form button")
            d.until(SHUT)
            d.until(f"document.activeElement === document.querySelector({json.dumps(cell(ref, name, within))})")
            assert _read(hub, ref)[name] == value and sideways(d) <= 0


def _stands(d, selector: str) -> tuple[int, int]:
    """How far down the window it is, and how far down the page the window is."""
    d.settle()
    return tuple(d.run(f"[document.querySelector({json.dumps(selector)}).getBoundingClientRect().top, scrollY].map(Math.round)"))


def test_far_down_the_lists_on_a_phone_the_page_stays_where_it_is_when_they_are_drawn_again(chores):
    """On a phone each row of a list is a card, so the page is several times as long as the list's table is before that is done."""
    hub = chores
    refs = [_chore(hub, name=f"Look at pulley {n}", due=f"2026-03-{n:02d}", size="small", cost="3") for n in range(1, 13)]
    with opened(hub, window=(390, 844)) as d:
        cost = cell(refs[7], "cost")   # the list is by due: the row keeps its place in it
        d.run(f"document.querySelector({json.dumps(cost)}).scrollIntoView({{block: 'center'}})")
        was = _stands(d, cost)
        assert was[1] > 1000
        d.swipe(d.at(cost))
        d.until(OPEN)
        d.run("document.activeElement.value = '7'")
        d.click(".ip-open form button")
        d.until(SHUT)
        d.until(f"document.activeElement === document.querySelector({json.dumps(cost)})")
        assert _stands(d, cost) == was and str(_read(hub, refs[7])["cost"]) == "7.00"


def test_a_value_opened_while_the_lists_are_drawn_again_is_opened_once_they_are(chores):
    hub, ref = chores, _chore(chores)
    with opened(hub) as d:
        # the page asked for after the save is held until the test lets it go
        d.run("window.held = null; window.real = window.fetch; window.fetch = (u, o) => (o && o.headers ? real(u, o) "
              ": new Promise((go) => { held = () => go(real(u, o)); }))")
        d.click(cell(ref, "cost"))
        d.until(OPEN)
        d.type("3")
        d.key("Enter")
        d.until("window.held")
        d.click(cell(ref, "size", "[data-ranked]"))
        assert d.run(SHUT)
        d.run("held()")
        d.until("document.querySelector('[data-ranked] .ip-open [name=size]')")
        assert shows(d, ref, "cost") == "3.00"


def test_the_switch_is_a_box_in_the_view_s_editor_and_goes_with_its_kind(chores):
    hub = chores
    with opened(hub, path="/define/views/chores/edit", window=(1400, 1000)) as d:
        head = "document.querySelector('dialog.sp[open] .sp-where')?.textContent"
        done = "dialog.sp [data-primary]"
        d.until("document.querySelectorAll('.dz-w').length === 3")
        d.click(".dz-w[data-kind=count]")   # a number has nothing to change
        d.until(f"{head} === 'Number'")
        assert d.run("document.querySelector('#dz-edit')") is None
        d.click(done)
        d.click(".dz-w[data-kind=list]")
        d.until(f"{head} === 'List'")
        assert d.run("document.querySelector('#dz-edit').checked") is True
        d.run("(() => { const s = [...document.querySelectorAll('#dz-panel select')].find((x) => x.value === 'list'); "
              "s.value = 'count'; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        d.until(f"{head} === 'Number'")
        d.click(done)
        d.click(".dz-w[data-kind=table]")
        d.until(f"{head} === 'Table'")
        assert d.run("document.querySelector('#dz-edit').checked") is True
        d.click("#dz-edit")
        d.click(done)
        d.click(".dz-mode [data-mode=code]")
        d.until("document.querySelector('#dz-toml').value")
        # the box unticked, and the one that went with its kind: neither is left in what is proposed
        d.until("!document.querySelector('#dz-toml').value.includes('\"edit\"')")
