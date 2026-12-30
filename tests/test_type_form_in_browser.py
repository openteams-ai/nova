"""The record type form as a person fills it in, in headless Chrome over the running app: a type kept in a space or under its own
kind, with a list of people, is made without its text, approved, and its records are dragged from place to place (#549).

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

from chrome_helper import chrome_tab
from conftest import M, tree_org
from dmstree import target
from nova.places import moves_by_place
from nova.web.server import App, make_handler
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser


class Page(Driven):
    """A tab on the running app: what is pressed there sends the page's own forms."""

    def __init__(self, chrome, tab, at: str):
        super().__init__(chrome, tab)
        self.at_ = at

    def go(self, path: str, who: str | None = None) -> None:
        if who:
            self.call("Network.setCookie", name="nova_as", value=who, url=self.at_)
        self.chrome.events.clear()
        self.call("Page.navigate", url=self.at_ + path)
        self.chrome.event("Page.loadEventFired")

    def press(self, selector: str) -> None:
        """A button that sends a form: the page it answers with is waited for."""
        x, y = self.at(selector)
        self.chrome.events.clear()
        self.mouse("mousePressed", x, y)
        self.mouse("mouseReleased", x, y)
        self.chrome.event("Page.loadEventFired")

    def fill(self, name: str, text: str) -> None:
        self.click(f'[name="{name}"]')
        self.type(text)

    def pick(self, name: str, value: str) -> None:
        self.run(f"""(() => {{ const s = document.querySelector('select[name="{name}"]'); s.value = {json.dumps(value)};
            s.dispatchEvent(new Event("change", {{ bubbles: true }})); }})()""")
        self.until(f"document.querySelector('select[name=\"{name}\"]').value === {json.dumps(value)}")

    def seen(self, selector: str) -> bool:
        return self.run(f"document.querySelector({json.dumps(selector)}).checkVisibility()")

    def drop(self, source: str, target: str) -> None:
        """One row dragged onto another with the browser's own drag and drop."""
        start, end = self.at(source), self.at(target)
        self.call("Input.setInterceptDrags", enabled=True)
        self.mouse("mouseMoved", *start)
        self.mouse("mousePressed", *start)
        self.mouse("mouseMoved", start[0] + 8, start[1] + 8, held=True)
        data = self.chrome.event("Input.dragIntercepted")["data"]
        for kind in ("dragEnter", "dragOver", "drop"):
            self.call("Input.dispatchDragEvent", type=kind, x=end[0], y=end[1], data=data)
        self.mouse("mouseReleased", *end)


@contextlib.contextmanager
def opened(hub, window=(1440, 1000)):   # wide enough that the tree beside the spaces is open
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(f"{at}/define/types/new", cookie=("nova_as", "rana"), window=window) as (chrome, tab, _):
            yield Page(chrome, tab, at)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_job_kept_in_a_space_or_under_another_job_is_made_in_the_form_and_dragged_back_to_the_space(hub):
    tree_org(hub)
    space = hub.create_record(M(hub, "rana"), "Space", {**hub.space_defaults("Space"), "name": "Yard"})
    with opened(hub) as page:
        page.fill("t.id", "Job")
        page.fill("t.label", "Job")
        page.fill("t.plural", "Jobs")
        page.pick("t.scheme", "documents")
        page.pick("t.extends", "Page")   # its records then stand in a space's tree, where they can be dragged
        assert not page.seen('[name="t.in"]') and not page.seen('[name="t.owner"]'), "each answer's own questions come with it"
        page.click('input[name="t.kept"][value="in"]')
        assert page.seen('[name="t.in_own"]') and not page.seen('[name="t.owner"]')
        page.click('label:has(> [name="t.in"][value="Space"])')
        page.click('[name="t.in_own"]')
        page.press('button[value="add-field"]')
        page.fill("f.1.name", "crew")
        assert not page.seen('[name="f.1.holds"]')
        page.pick("f.1.type", "list")
        assert page.seen('[name="f.1.holds"]')
        page.pick("f.1.holds", "people")
        page.fill("note", "jobs in the yard")
        page.press('button[value="propose"]')
        assert page.run("location.pathname") == "/define/types/Job", page.run("document.querySelector('main').innerText.slice(0, 600)")
        page.go("/define/types/Job", who="amara")
        page.press('form[action$="/approve"] button')
        assert moves_by_place(hub, hub.record_type("Job"))

        def make(title: str, under: str) -> str:
            page.go("/records/Job/new", who="rana")
            page.fill("title", title)
            page.pick("owned_by", under)
            if page.run('!!document.querySelector("input[name=crew][value=sam]")'):
                page.click('label:has(> [name="crew"][value="sam"])')
            else:
                page.click('.picker:has(select[name="crew"]) > input')
                page.type("sam")   # searched, and the one found is taken
                page.key("Enter")
            page.press('form[action="/records/Job"] > .filters > button.primary')
            rec = next(r for r in hub.records.search("Job") if r["title"] == title)
            assert rec["crew"] == ["sam"] and target(rec["owned_by"]) == under
            return f"Job/{rec['id']}"
        yard = f"Space/{space['id']}"
        paint = make("Paint the shed", yard)
        sand = make("Sand the door", paint)
        page.go("/records/Space")
        page.click('[data-ot="expand"]')
        assert page.seen(f'main .otree a.ot-name[href$="{sand}"][draggable="true"]')
        page.drop(f'main .otree a.ot-name[href$="{sand}"]', f'main .otree [data-place="{yard}"]')
        page.until('document.querySelector(".ot-note .ot-undo")')
        assert target(hub.records.read(*sand.split("/"))["owned_by"]) == yard
