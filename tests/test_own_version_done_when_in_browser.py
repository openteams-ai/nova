"""#769 as its "Done when" says it, in the browser only: somebody opens an action a module brought, reads what it does and where it
is used, changes one thing in it, tries it on a record and proposes it; another person approves; a workflow's step runs it. The
module is upgraded: their version is still in force, and what the module changed is shown beside it; one button puts the module's
own back. At computer width and at a phone's.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import set_access
from nova.web.server import App, make_handler
from specs import approve, change
from test_module_actions import CODE, greeted, hub, write  # noqa: F401
from test_module_kept import AUTOMATION, _pump, mods  # noqa: F401
from test_type_form_in_browser import Page

pytestmark = pytest.mark.integration

STANDARD = "PermissionSpecification/standard"
PROPOSE = "#ac-form button:not([type=button]):not([formaction]):not(.secondary)"


def pumps_are_the_leads(hub):
    """The organization lets its leads open pumps (a module's new type is nobody's until the organization says) and start the
    module's workflow."""
    lines = [x for x in hub.records.read(*STANDARD.split("/"))["lines"] if x["types"] != ["Pump"]]
    lines.append({"types": ["Pump"], "view": ["kit-lead"], "create": ["kit-lead"], "edit": ["kit-lead"], "delete": [], "move": [],
                  "comment": "view", "limit": []})
    change(hub, STANDARD, by="lee", lines=lines)
    approve(hub, STANDARD, who="kai", by="lee")
    set_access(hub, "pump-greet", start=["kit-lead"], by="lee", approved_by="kai")


@contextlib.contextmanager
def browser(hub, width):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(at + "/", cookie=("nova_as", "lee"), window=(width, 900)) as (chrome, tab, _):
            yield Page(chrome, tab, at)
    finally:
        httpd.shutdown()
        httpd.server_close()


def read(page) -> str:
    """What the page says, as it is drawn; and it is no wider than the window."""
    assert page.run("document.documentElement.scrollWidth <= window.innerWidth"), page.run("location.pathname")
    return page.run("document.querySelector('main').innerText")


def compared(page) -> dict:
    """The three texts of what the module changed, opened as a person opens them: heading -> text."""
    page.run("""(() => { document.querySelectorAll('summary').forEach((s) => {
        if (s.textContent.startsWith('The module changed')) s.id = 'compare'; }); })()""")
    page.click("#compare")
    return page.run("""Object.fromEntries([...document.getElementById('compare').parentElement.querySelectorAll('h4')]
        .map((h) => [h.textContent, h.nextElementSibling.innerText]))""")


def three_are_told_apart(texts: dict) -> None:
    """Each shows its own greeting in its code, as the text is written, and neither of the other two."""
    said = ['\\"hello ', '\\"good day ', '\\"hi ']
    assert list(texts) == ["The module’s before", "The module’s now", "Yours"]
    for text, own in zip(texts.values(), said):
        assert [w for w in said if w in text] == [own], text


def readable(page) -> None:
    """What is read before approving is all within the window, not off to the side of a table."""
    assert page.run("""[...document.querySelectorAll('main .card h3, main .card h4, main .card button')].every((x) =>
        x.getBoundingClientRect().left >= 0 && x.getBoundingClientRect().right <= window.innerWidth)""")


def confirmed(page, selector: str) -> None:
    """A button that asks "Are you sure?" first, and is answered yes."""
    page.click(selector)
    page.press("dialog[open] button.primary")


@pytest.mark.parametrize("width", [1440, 390])
def test_an_organization_changes_a_module_s_action_keeps_it_through_an_upgrade_and_goes_back(hub, mods, width):  # noqa: F811
    pumps_are_the_leads(hub)
    rid, _ = greeted(hub)
    with browser(hub, width) as page:
        # reads what it does and where it is used
        page.go("/records/ActionDefinition")
        page.press('main a[href$="pump.hello"]')
        said = read(page)
        for words in ("From the Pump module", "Says hello to it.", "Reads: name. Works on Pump records.", "Sets name.",
                      "Where it is used", "Workflow: Greet a pump"):
            assert words in said, words

        # changes one thing, tries it on a record, proposes it
        page.press('main a[href="/actions/pump.hello/edit"]')
        page.until("window.NovaCodeEditor")
        page.run("""(() => { const v = window.NovaCodeEditor.view, i = v.state.doc.toString().indexOf('hello ');
            v.focus(); v.dispatch({selection: {anchor: i, head: i + 5}, scrollIntoView: true}); })()""")
        page.call("Input.insertText", text="hi")
        page.until("window.NovaCodeEditor.get().includes('hi ')")
        page.fill("try_ref", f"Pump/{rid}")
        page.press('button[formaction="/actions/try#try"]')
        page.until("window.NovaCodeEditor")
        tried = page.run("document.querySelector('#try').innerText")
        assert "Nothing was changed." in tried and '"said": "hi Bilge!"' in tried, tried
        page.fill("note", "a shorter hello")
        page.press(PROPOSE)
        assert "Version 2 waits" in read(page)

        # a second person approves
        page.go("/actions/pump.hello", who="kai")
        assert "Once approved it runs in place of the module’s here" in read(page)
        readable(page)
        page.press('form[action="/actions/pump.hello/2/approve"] button')
        assert "In force (v2)" in read(page)

        # the workflow's step runs theirs
        ada = hub.create_record(AUTOMATION, "Pump", {"name": "Ada"})["id"]
        page.go(f"/records/Pump/{ada}", who="lee")
        page.click('main a[href^="/start/pump-greet"]')   # its own form, over the record
        page.press('dialog[open] form button.primary')
        run = hub.db.runs.find_one({"record": f"Pump/{ada}"})
        assert run["ctx"]["greet"]["said"] == "hi Ada", run

        # the module is upgraded: what it changed is shown before anything is put in force
        write(_pump(mods, "3"), code=CODE.replace('"hello "', '"good day "'))
        page.go("/modules/pump", who="kai")
        texts = compared(page)
        three_are_told_apart(texts)
        confirmed(page, 'form[action="/modules/pump/review-code"] button')
        page.go("/modules/pump", who="lee")
        confirmed(page, 'form[action="/modules/pump/upgrade"] button')
        assert hub.module_status("pump")["state"] == "running"

        # theirs is still in force, and the action's page shows what the module changed
        page.go("/actions/pump.hello", who="kai")
        said = read(page)
        assert "In force (v2)" in said and "This is the module’s own: approving it puts it back in place of yours" in said, said
        texts = compared(page)
        three_are_told_apart(texts)
        changes = page.run("document.querySelector('pre.diff').textContent")
        assert "good day" in changes and "create" not in changes and "params" not in changes, changes   # only what differs
        assert greeted(hub, "Bert")[1]["ctx"]["greet"]["said"] == "hi Bert"

        # one button puts the module's own back
        page.press('form[action="/actions/pump.hello/3/approve"] button')
        assert "In force (v3)" in read(page)
        assert greeted(hub, "Cleo")[1]["ctx"]["greet"]["said"] == "good day Cleo"
