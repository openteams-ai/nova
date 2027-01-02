"""The popup's forms for a parameter that is a record, driven as a person drives them: a template is found by its title and
saved, and opened again it says the same. In headless Chrome against the running app.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json

import pytest

from conftest import M, tree_org
from nova import named_keys
from nova.web.server import App
from gates_yard import a_task
from test_dms_templates import docx, fake, para, release, sdt, sdt_block, worksheet  # noqa: F401 - ``fake`` is a Collabora on 127.0.0.1
from test_workflow_editor_in_browser import CTRL, READY, card, editing, model, pick
from test_workflow_popup_in_browser import PRIMARY, SUMS, adding, organization_action, press, shut, write

pytestmark = pytest.mark.integration   # a browser

BOX = "dialog.sp [data-param=template] .picker input[role=combobox]"
CHOICE = "[role=listbox] [role=option][aria-selected=true] b"
WORKFLOW = r'''{
  "id": "my-workflow",
  "title": "My workflow",
  "record": "Customer",
  "start": {"to": "doing", "do": [{"id": "fill", "title": "Fill the cover", "action": "dms.fill-template",
                                   "params": {"title": "Cover"}}]},
  "state": [{"id": "doing", "label": "Being done", "terminal": true}]
}
'''


@pytest.fixture
def org(hub, fake, monkeypatch):
    tree_org(hub)
    fake()
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: WORKFLOW)
    return hub


def automation(page):
    page.click(pick("start"))
    page.click("dialog.sp .sp-chip-open")
    page.until(f"document.querySelector({BOX!r})")


def test_a_template_is_chosen_by_its_title_and_opened_again_it_is_the_same(org):
    ref = release(org, "Proposal cover", worksheet())
    with editing(org, who="rana") as page:
        page.until(READY)
        automation(page)
        write(page, BOX, "cover")
        page.until(f"document.querySelector({CHOICE!r})?.textContent.includes('Proposal cover')")
        page.key("Enter")
        page.until(f"document.querySelector({BOX!r}).value.includes('Proposal cover')")
        page.click(PRIMARY)                                                       # back to the start
        page.click(PRIMARY)
        shut(page)
        assert model(page)["start"]["do"][0]["params"] == {"title": "Cover", "template": ref}
        automation(page)
        page.until(f"document.querySelector({BOX!r}).value.includes('Proposal cover')")
        assert "Proposal cover" in page.run(f"document.querySelector({BOX!r}).value") and ref not in page.run(
            "document.querySelector('dialog.sp').textContent")
        write(page, BOX, "no such thing")                                        # words are no choice: the box goes back
        page.key("Tab")
        page.until(f"document.querySelector({BOX!r}).value.includes('Proposal cover')")


CONTEXT = "dialog.sp [data-k~=context] input"
WORDS = "[...document.querySelectorAll('.link-menu li[role=option] b')].map((n) => n.textContent)"


@pytest.fixture
def sums(hub, monkeypatch):
    """A task with an automation before it that gives values back, one after it, and an entry nothing offers."""
    organization_action(hub, "add-up", "Add up the deals", output=SUMS)
    wf = {"id": "deals", "title": "Deals", "record": "Customer", "start": {"to": "asked", "do": [adding("opening", "Opening sums")]},
          "state": [{"id": "asked", "label": "Asked", "work": [a_task("look", context=["opening.unheard"])]},
                    {"id": "done", "label": "Done", "terminal": True}],
          "edge": [{"id": "finish", "label": "Finish", "from": "asked", "to": "done", "do": [adding("late", "Late sums")]}]}
    # a name nothing has is refused in a new text (#792); the page is to keep one all the same, so it is not asked here
    monkeypatch.setattr(named_keys, "unread", lambda *a: [])
    out = hub.propose_workflow(M(hub, "jo"), json.dumps(wf), "count")
    hub.approve_workflow(M(hub, "rana"), "deals", out["version"])
    return hub


def test_a_task_is_offered_what_came_before_it_and_the_providers_each_in_words_and_keeps_what_nothing_offers(sums):
    with editing(sums, "/workflows/deals/edit") as page:
        page.until(READY)
        page.click(card("s:asked"))
        page.click("dialog.sp .sp-body .sp-row")
        page.click(CONTEXT)
        page.until("document.querySelector('.link-menu li.pick-group')")
        groups = page.run("[...document.querySelectorAll('.link-menu li.pick-group')].map((n) => n.textContent)")
        words = page.run(WORDS)
        assert "From earlier automations" in groups and "Shown by Nova and its modules" in groups
        assert "Won, from Opening sums" in words and "Won, from Late sums" not in words and "The groups" in words
        assert "opening.unheard" in page.run("document.querySelector('dialog.sp [data-k~=context] .pick-chips').textContent")
        page.type("Won, from")
        page.until(WORDS + ".join() === 'Won, from Opening sums'")
        page.key("Enter")
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        assert model(page)["state"][0]["work"][0]["context"] == ["opening.won", "opening.unheard"]


FIGURES = "dialog.sp [data-param=figures]"


def cell(name):
    return f'dialog.sp [aria-label="{name}"]'


def pick_value(page, selector, value):
    page.run(f"(() => {{ const s = document.querySelector({json.dumps(selector)}); s.value = {json.dumps(value)}; "
             "s.dispatchEvent(new Event('change', { bubbles: true })); })()")


@pytest.fixture
def drawing(hub, fake, monkeypatch):
    """A workflow whose first automation gives a figure's source back, and whose second fills a fixed template."""
    tree_org(hub)
    fake()
    organization_action(hub, "add-up", "Add up the deals", output=[{"name": "picture", "label": "Picture source", "type": "text"}])
    template = release(hub, "Proposal cover", docx(para("Due: ", sdt(1, "due", "Due", "date")), sdt_block(2, "approach", "Approach")))
    wf = {"id": "my-workflow", "title": "My workflow", "record": "Customer",
          "start": {"to": "doing", "do": [adding("opening", "Opening sums"),
                                           {"id": "fill", "title": "Fill the cover", "action": "dms.fill-template",
                                            "params": {"title": "Cover", "template": template, "rest_later": True}}]},
          "state": [{"id": "doing", "label": "Being done", "terminal": True}]}
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: json.dumps(wf))
    return hub


def test_a_figure_from_an_earlier_automation_and_a_value_are_added_as_rows_saved_and_read_again(drawing):
    def fill(page):
        page.click(pick("start"))
        page.click("dialog.sp .sp-chips span.chip:nth-child(2) .sp-chip-open")
        page.until(f"document.querySelector('{FIGURES} [data-add]')")
    with editing(drawing, who="rana") as page:
        page.until(READY)
        fill(page)
        page.click(f"{FIGURES} [data-add]")
        page.until("[...document.querySelectorAll('dialog.sp select[aria-label=\"Put after the field, Figure 1\"] option')]"
                   ".some((o) => o.value === 'approach')")                            # the chosen template's fields, by label
        pick_value(page, cell("Put after the field, Figure 1"), "approach")
        pick_value(page, cell("Kind, Figure 1"), "dot")
        pick_value(page, cell("Insert from the run into What it is drawn from, Figure 1"), "opening.picture")
        page.until(f"document.querySelector('{FIGURES} .run-chip')")
        write(page, cell("Caption, Figure 1"), "The theme")
        assert page.run("(d => { d.querySelector('.rows-box').scrollIntoView(); d.scrollTop = 40; return d.scrollTop })"
                        "(document.querySelector('dialog.sp'))") == 0   # its title and its buttons stay where they are
        page.click("dialog.sp [data-param=values] [data-add]")
        pick_value(page, cell("Field, Value 1"), "due")
        page.until(f"document.querySelector('{cell('Words, Value 1')}')?.type === 'date'")   # the template's field takes a date
        pick_value(page, cell("Insert from the run into Words, Value 1"), "run.today")
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        want = {"title": "Cover", "rest_later": True, "template": model(page)["start"]["do"][1]["params"]["template"],
                "figures": {"approach": {"kind": "dot", "source": "{{opening.picture}}", "caption": "The theme"}},
                "values": {"due": "{{run.today}}"}}
        assert model(page)["start"]["do"][1]["params"] == want
        fill(page)
        page.until(f"document.querySelector('{cell('Kind, Figure 1')}')")
        assert page.run(f"document.querySelector('{cell('Kind, Figure 1')}').value") == "dot"
        assert page.run(f"document.querySelector('{FIGURES} .run-chip').textContent").startswith("Picture source, from Opening sums")
        page.click(PRIMARY)
        page.click(PRIMARY)
        shut(page)
        assert model(page)["start"]["do"][1]["params"] == want
