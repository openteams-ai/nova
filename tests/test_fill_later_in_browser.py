"""The editor's popup, walked: the tick and the missing values, a person and a state picked, and the fields of the template the
run's record was made from."""
import json

import pytest

from conftest import tree_org
from gates_yard import a_task
from nova.web.server import App
from test_dms_templates import docx, fake, para, release, sdt, sdt_block  # noqa: F401
from test_workflow_editor_in_browser import READY, card, editing, model, pick
from test_workflow_popup_in_browser import NAME, PRIMARY, shut, write

pytestmark = pytest.mark.integration
TICK = "dialog.sp [data-param=rest_later] input[type=checkbox]"


def options(page, selector):
    return page.run(f"[...document.querySelectorAll({json.dumps(selector + ' option')})].map((o) => o.textContent)")


def choose(page, selector, value):
    page.run(f"(() => {{ const s = document.querySelector({json.dumps(selector)}); s.value = {json.dumps(value)}; "
             "s.dispatchEvent(new Event('change', { bubbles: true })); })()")


@pytest.fixture
def making(hub, fake, monkeypatch):
    """A workflow whose start makes a document from a fixed template, fills it and moves it on; one value is typed by hand."""
    tree_org(hub)
    fake()
    template = release(hub, "Proposal cover", docx(para("Due: ", sdt(1, "due", "Due day", "date")), sdt_block(2, "approach", "Our approach")))
    wf = {"id": "my-workflow", "title": "My workflow", "record": "Document",
          "start": {"to": "doing", "makes": "make", "do": [
              {"id": "make", "title": "Make the cover", "action": "dms.fill-template",
               "params": {"title": "Cover", "template": template, "keeper": "someone-gone", "values": {"due": "{{run.today}}"}}},
              {"id": "fill", "title": "Fill it", "action": "dms.fill-document", "params": {}},
              {"id": "on", "title": "Move it on", "action": "record.advance", "params": {"ref": "{{run.record}}"}}]},
          "state": [{"id": "doing", "label": "Being done", "terminal": True}]}
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: json.dumps(wf))
    return hub


def automation(page, n):
    page.click(pick("start"))
    page.click(f"dialog.sp .sp-chips span.chip:nth-child({n}) .sp-chip-open")
    page.until("document.querySelector('dialog.sp [data-action-form]')")


def params(page, n):
    return model(page)["start"]["do"][n]["params"]


@pytest.mark.parametrize("width", [1440, 390])
def test_the_tick_a_person_a_state_and_the_made_templates_fields_are_picked(making, width):
    size = (width, 1000 if width > 500 else 844)
    with editing(making, who="rana", window=size, touch=width < 500) as page:
        page.until(READY + " || document.querySelector('#wf-status .ed-problems')")
        page.until("document.querySelector('#wf-status').textContent.includes('No value for: Our approach')")
        automation(page, 1)
        keeper = "dialog.sp [data-param=keeper] select[aria-label=Owner]"
        assert page.run(f"document.querySelector('{keeper}').value") == "someone-gone"   # kept and shown as it is
        assert any(o.startswith(making.member("jo")["name"]) for o in options(page, keeper))
        choose(page, keeper, "jo")
        assert page.run("document.querySelector('dialog.sp [data-param=rest_later]').textContent").startswith("Leave the other fields for later")
        page.click(TICK)
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        assert params(page, 0)["keeper"] == "jo" and params(page, 0)["rest_later"] is True
        page.until("!document.querySelector('#wf-status').textContent.includes('No value for')")
        automation(page, 2)
        field = 'dialog.sp [aria-label="Field, Value 1"]'
        page.click("dialog.sp [data-param=values] [data-add]")
        page.until(f"document.querySelector({json.dumps(field)})?.tagName === 'SELECT'")
        assert options(page, field)[1:] == ["Due day", "Our approach"]
        choose(page, field, "approach")
        page.click("dialog.sp [data-param=figures] [data-add]")
        assert "Our approach" in options(page, 'dialog.sp [aria-label="Put after the field, Figure 1"]')
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        assert "approach" in params(page, 1)["values"]
        automation(page, 3)
        to = 'dialog.sp [data-param=to] select[aria-label="Move to"]'
        assert "Draft" in options(page, to)
        choose(page, to, "review")
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        assert params(page, 2)["to"] == "review"
        assert page.run("document.documentElement.scrollWidth") <= width


def test_move_to_offers_the_states_being_edited_as_they_are_now(hub, monkeypatch):
    tree_org(hub)
    wf = {"id": "my-workflow", "title": "My workflow", "record": "Task",
          "start": {"to": "asked", "do": [{"id": "on", "title": "Move it on", "action": "record.advance", "params": {"ref": "{{run.record}}"}}]},
          "state": [{"id": "asked", "label": "Asked", "work": [a_task("look")]}, {"id": "answered", "label": "Answered", "terminal": True}],
          "edge": [{"id": "finish", "label": "Finish", "from": "asked", "to": "answered"}]}
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: json.dumps(wf))
    to = 'dialog.sp [data-param=to] select[aria-label="Move to"]'

    def offered(page):
        page.click(pick("start"))
        page.click("dialog.sp .sp-chips span.chip:nth-child(1) .sp-chip-open")
        page.until(f"document.querySelector({json.dumps(to)})")
        got = options(page, to)
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        return got
    with editing(hub, who="rana") as page:
        assert offered(page)[:3] == ["not set", "Asked", "Answered"]
        page.click(card("s:answered"))
        write(page, NAME, "Settled")
        page.click(PRIMARY)
        shut(page)
        got = offered(page)
        assert got[:3] == ["not set", "Asked", "Settled"] and "Answered" not in got
