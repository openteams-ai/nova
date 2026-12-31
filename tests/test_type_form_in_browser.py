"""The record type form as a person fills it in, in headless Chrome over the running app: a type of two fields is made with the mouse,
and with the keyboard alone, proposed and approved (#783); and the records of a type kept in a space or under its own kind are dragged
from place to place (#549).

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

from chrome_helper import chrome_tab
from conftest import M, tree_org
from dmstree import target
from nova import remarks
from nova.places import moves_by_place
from nova.web.server import App, make_handler
from specs import approve
from test_permission_spec_link import written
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


def test_a_type_of_two_fields_is_made_with_the_mouse_and_approved(hub):
    with opened(hub) as page:
        page.fill("t.label", "Site note")
        page.fill("t.plural", "Site notes")
        page.press('button[value="add-field"]')
        page.fill("f.0.name", "title")
        page.click('[name="f.0.unique"]')
        page.press('button[value="add-field"]')
        page.fill("f.1.name", "crew")
        assert not page.seen('[name="f.1.holds"]')
        page.pick("f.1.type", "list")
        assert page.seen('[name="f.1.holds"]')
        page.pick("f.1.holds", "people")
        page.fill("note", "notes from a site")
        page.press('button[value="propose"]')
        assert page.run("location.pathname") == "/define/types/SiteNote", page.run("document.querySelector('main').innerText.slice(0, 600)")
        page.go("/define/types/SiteNote", who="amara")
        assert page.run("document.querySelectorAll('.fb-still').length") >= 2
        page.press('form[action$="/approve"] button')
    rt = hub.record_type("SiteNote")
    assert rt.unique == [["title"]] and rt.field("crew")["people"]


def test_a_type_of_two_fields_is_made_and_approved_with_the_keyboard_alone(hub):
    with opened(hub) as page:
        def to(selector: str) -> None:
            for _ in range(120):
                if page.run(f"document.activeElement.matches({json.dumps(selector)})"):
                    return
                page.key("Tab")
            raise AssertionError(f"Tab never reaches {selector}")

        def enter(selector: str) -> None:
            to(selector)
            page.chrome.events.clear()
            page.call("Input.dispatchKeyEvent", type="keyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r", unmodifiedText="\r")
            page.call("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13)
            page.chrome.event("Page.loadEventFired")

        def write(name: str, text: str) -> None:
            to(f'[name="{name}"]')
            page.type(text)

        write("t.label", "Site note")
        enter('button[value="add-field"]')
        page.type("title")   # the keyboard is left in the new field's name
        to('[name="f.0.unique"]')
        page.key(" ")
        enter('button[value="add-field"]')
        page.type("seen")
        write("note", "notes from a site")
        enter('button[value="propose"]')
        assert page.run("location.pathname") == "/define/types/SiteNote", page.run("document.querySelector('main').innerText.slice(0, 600)")
        page.go("/define/types/SiteNote", who="amara")
        enter('form[action$="/approve"] button')
    rt = hub.record_type("SiteNote")
    assert rt.unique == [["title"]] and rt.field("seen")


def test_a_job_kept_in_a_space_or_under_another_job_is_dragged_back_to_the_space(hub):
    tree_org(hub)
    space = hub.create_record(M(hub, "rana"), "Space", {**hub.space_defaults("Space"), "name": "Yard"})
    job = {"id": "Job", "label": "Job", "plural": "Jobs", "scheme": "documents", "extends": "Page", "owner": ["Space", "Job"],
           "field": [{"name": "parent", "target": ["Job"]}, {"name": "crew", "type": "list", "people": True}]}
    version = hub.propose("type", M(hub, "rana"), remarks.dumps(job), "jobs in the yard")["version"]
    hub.approve(M(hub, "amara"), "type", "Job", version)
    assert moves_by_place(hub, hub.record_type("Job"))
    with opened(hub) as page:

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


def test_a_type_says_where_it_is_kept_and_what_names_it_and_a_record_is_made_in_a_space(hub):
    tree_org(hub)

    with opened(hub) as page:
        def take(words: str) -> None:
            """A field picked in "Named by", by the box's own list."""
            page.click('.picker:has(select[name="t.title"]) > input')
            page.type(words)
            page.until(f"[...document.querySelectorAll('[role=listbox] [role=option]')].some((x) => x.textContent.startsWith({json.dumps(words)}))")
            page.key("Enter")

        page.fill("t.label", "Deal")
        for name in ("customer", "site"):
            page.press('button[value="add-field"]')
            page.fill(f"f.{('customer', 'site').index(name)}.name", name)
        assert page.seen('input[name="t.kept"][value="space"]') and not page.seen(".fb-kept-types")
        page.click('input[name="t.kept"][value="record"]')
        assert page.seen(".fb-kept-types")
        page.click('input[name="t.kept"][value="space"]')
        take("Site")   # typed just now, and offered
        take("Customer")
        said = page.run("document.querySelector('[data-fb-called]').textContent")
        assert said == "A deal is called by its site and its customer.", said
        page.fill("note", "what we are selling")
        page.press('button[value="propose"]')
        assert page.run("location.pathname") == "/define/types/Deal", page.run("document.querySelector('main').innerText.slice(0, 600)")
        page.go("/define/types/Deal", who="amara")
        page.press('form[action$="/approve"] button')
        assert hub.record_type("Deal").title == "{site}, {customer}"
        everyone = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
        spec = written(hub, rows=[{"types": ["Deal"], "comment": "view", **everyone}])
        approve(hub, spec, by="rana")
        room = hub.create_record(M(hub, "rana"), "Space", {"name": "Sales", "permission_specification": {"reference": spec}})
        page.go(f"/records/Deal/new?owned_by=Space/{room['id']}", who="rana")
        page.fill("customer", "Sarah Martin")
        page.fill("site", "Elm Road")
        page.press('main form button.primary')
        assert page.run("document.querySelector('h1').textContent").count("Elm Road, Sarah Martin") == 1
