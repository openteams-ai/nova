"""The popup's forms for a parameter that is a record, driven as a person drives them: a template is found by its title and
saved, and opened again it says the same. In headless Chrome against the running app.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import pytest

from conftest import M, tree_org
from nova.web.server import App
from test_dms_templates import fake, release, worksheet  # noqa: F401 - ``fake`` is a Collabora on 127.0.0.1
from test_workflow_editor_in_browser import CTRL, READY, editing, model, pick
from test_workflow_popup_in_browser import PRIMARY, press, shut, write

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
