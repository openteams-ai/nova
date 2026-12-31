"""The workflow editor keeps ``through`` (``nova/through.py``) as it was: a popup says in words what goes through what, and a change of the
automation's or the work's title leaves it alone, on an edge and on a task's ``save``. In headless Chrome against the running app."""
import json

import pytest

from builders import agent_writes as world
from conftest import M
from nova.hub import Invalid
from test_dms_required_fields import dms  # noqa: F401 - a fixture
from test_dms_templates import fake  # noqa: F401 - a fixture
from test_internet_isolation import internet_on  # noqa: F401 - a fixture
from test_through_unread import drafting, made_, writing  # noqa: F401 - made_ is a fixture
from test_workflow_editor_in_browser import CTRL, editing, model, pick

pytestmark = pytest.mark.integration   # a browser

OPEN = "!!document.querySelector('dialog.sp[open]')"
NAME = "dialog.sp input.sp-name"
NOTE = "dialog.sp [data-k=through]"


@pytest.mark.parametrize("save", [False, True])
def test_a_title_is_changed_and_through_is_as_it_was(made_, save):
    h, refs, letter = made_
    doc = json.loads(drafting(writing(letter)))
    if save:
        doc["state"][0]["work"][0]["save"] = doc["edge"][0].pop("do")[0]
    try:
        world.in_force(h, json.dumps(doc))
    except Invalid as e:
        raise AssertionError(e.problems) from None

    def through(got):
        return got["state"][0]["work"][0]["save"]["through"] if save else got["edge"][0]["do"][0]["through"]
    with editing(h, "/workflows/covering/edit") as page:
        page.run(f"document.querySelector({json.dumps(pick('work:writing:write' if save else 'do:to-check:keep'))}).focus()")
        page.key("Enter")
        page.until(OPEN)
        assert page.run(f"!!document.querySelector('{NOTE}')"), page.run("document.querySelector('dialog.sp').innerText")
        said = page.run(f"document.querySelector('{NOTE}').textContent")
        assert "goes through Work out the cover, which changes nothing" in said
        page.click(NAME)
        page.key("a", CTRL)
        page.type("Renamed")
        page.click("dialog.sp [data-primary]")
        page.until(f"!{OPEN}")
        got = model(page)
    assert through(got) == through(doc)
    changed = got["state"][0]["work"][0] if save else got["edge"][0]["do"][0]
    assert changed["title"] == "Renamed"
    h.check_workflow(json.dumps(got), approving=True)
