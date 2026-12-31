"""A person in headless Chrome chooses an action's two files, reads the form they filled, proposes it, another approves it, and a
workflow's step runs it."""
import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from nova.web.server import App, make_handler
from test_own_actions import RUN_CODE, customer_action, live
from test_type_form_in_browser import Page

pytestmark = pytest.mark.integration   # a browser


@contextmanager
def opened(hub, path, who="jo"):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(f"{at}{path}", cookie=("nova_as", M(hub, who)["id"]), window=(1440, 1000)) as (chrome, tab, _):
            yield Page(chrome, tab, at)
    finally:
        httpd.shutdown()
        httpd.server_close()


def choose(page, selector: str, paths: list[str]) -> None:
    """The files picked in the file box, as its dialog gives them; the page that answers is waited for."""
    box = page.call("Runtime.evaluate", expression=f"document.querySelector({json.dumps(selector)})")["result"]["objectId"]
    page.chrome.events.clear()
    page.call("DOM.setFileInputFiles", files=paths, objectId=box)
    page.chrome.event("Page.loadEventFired")


def test_two_files_are_chosen_read_proposed_approved_and_run_by_a_workflow(hub, tmp_path):
    doc = json.loads(customer_action())
    del doc["code"]
    (tmp_path / "tidy.json").write_text(json.dumps(doc, indent=2))
    (tmp_path / "tidy.py").write_text(RUN_CODE)
    with opened(hub, "/actions/new") as page:
        choose(page, "#ac-from-file input[type=file]", [str(tmp_path / "tidy.json"), str(tmp_path / "tidy.py")])
        assert page.run("document.querySelector('#ac-form [name=title]').value") == "Tidy a customer"
        assert page.run("document.getElementById('ac-code').value") == RUN_CODE
        assert page.run("!!document.querySelector('.flash.info')") and hub.action_versions("tidy") == []
        page.run("document.querySelector('#ac-form [name=note]').value = 'from its files'")
        page.press("#ac-form button:not([type=button])")
        [v] = hub.action_versions("tidy")
        assert v["status"] == "proposed"
        page.go("/actions/tidy", who=M(hub, "rana")["id"])
        page.press('form[action="/actions/tidy/1/approve"] button')
        assert hub.action_versions("tidy")[0]["status"] == "active"
    ref, run = live(hub)
    assert run["status"] == "completed" and hub.records.read(*ref.split("/", 1))["active"] is False
