"""What a specification says, changed in a browser with its script (#774): the types a space offers added, moved and taken out by the keyboard, a
workflow chosen on its line. What is saved is what a person sees when they save."""
import re
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

import pytest

import specs
from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from specs import RECORDS, WORKFLOWS, draft, follows, held, offers
from test_carried_workflow import POST
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


@contextmanager
def opened(hub, path: str, who: str = "liam", window=(1280, 900)):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window, timeout=90) as (chrome, tab, _):
            yield Driven(chrome, tab)
    finally:
        httpd.shutdown()
        httpd.server_close()


def save(d: Driven) -> None:
    d.call("Page.enable")
    d.run("setTimeout(() => document.querySelector('form#edit').requestSubmit())")
    d.chrome.event("Page.loadEventFired")
    assert d.run("!document.querySelector('form#edit')")


SHOWN = "[...document.querySelectorAll('.spec-ticks > li:not([hidden]) .spec-what b')].map((x) => x.textContent)"
ROWS = "[...document.querySelectorAll('.spec-types [role=option]')].map((x) => [...x.children].map((y) => y.textContent).join(': '))"
FOCUS = "document.activeElement.getAttribute('aria-label') || document.activeElement.id"


def test_types_are_added_moved_and_taken_out_by_the_keyboard(yard):
    ref = draft(yard, RECORDS, types=offers("EquipmentLoan"))
    with opened(yard, f"/records/{ref}?edit=1") as d:
        d.until("document.querySelector('.spec-ordered')")
        assert d.run(SHOWN) == ["Equipment loan"]
        d.run("document.querySelector('.spec-add input').focus()")
        d.type("loan")
        d.until(f"{ROWS}.length === 2")
        assert "Equipment loan: in already" in d.run(ROWS)      # there, and marked
        d.type(" note")
        d.until(f"{ROWS}.length === 1")
        d.key("Enter")
        d.until(SHOWN + ".length === 2")
        d.type("sketch")
        d.until(f"{ROWS}[0] === 'Sketch'")
        d.key("Enter")
        d.until(SHOWN + ".length === 3")
        assert d.run(SHOWN) == ["Equipment loan", "Loan note", "Sketch"] and d.run("document.querySelector('form#edit') !== null")   # Enter took the row, and sent nothing
        d.run("document.querySelector('[aria-label=\"Move up: Sketch\"]').focus()")
        d.key("Enter")
        assert d.run(FOCUS) == "Move up: Sketch"
        d.key("Enter")
        assert d.run(SHOWN) == ["Sketch", "Equipment loan", "Loan note"] and d.run(FOCUS) == "Move down: Sketch"   # at the top there is only down
        d.run("document.querySelector('[aria-label=\"Remove: Loan note\"]').focus()")
        d.key("Enter")
        assert d.run(SHOWN) == ["Sketch", "Equipment loan"] and d.run(FOCUS) == "Remove: Equipment loan"
        save(d)
    assert held(yard, ref)["types"] == offers("Sketch", "EquipmentLoan")


def test_a_workflow_is_chosen_on_its_line_which_says_it_at_once(yard):
    ref = draft(yard, WORKFLOWS)
    now = "document.querySelector('.spec-pick .spec-now').textContent"
    with opened(yard, f"/records/{ref}?edit=1") as d:
        d.run("document.querySelector('.spec-pick > summary').focus()")
        d.key("Enter")
        d.until("document.querySelector('.spec-pick').open")
        assert d.run("document.querySelector('.spec-pick summary .spec-mark').hidden")
        d.click(f".spec-opt:has(input[value='{POST}'])")
        d.until("!document.querySelector('.spec-pick').open")
        assert re.search(r"Lend by post.*In the post", d.run(now)) and d.run("document.activeElement.tagName") == "SUMMARY"
        assert d.run("!document.querySelector('.spec-pick summary .spec-mark').hidden")   # Standard leaves it to the usual one
        save(d)
    assert held(yard, ref)["workflows"] == follows(EquipmentLoan=POST)
