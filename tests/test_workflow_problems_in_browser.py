"""A problem of the workflow editor's live check leads to the part it is about (``showProblems`` in nova/web/assets.py,
``workflow_editor.places``): by keyboard, at a desk and at a phone's width, in headless Chrome against the running app.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import json

import pytest

from nova import remarks
from nova.web.server import App
from test_subjectless_overlay import firm as no_subject  # noqa: F401 - an organization with no main record type
from test_workflow_editor_in_browser import FOCUS, READY, done, editing, model, pick, seen, tab_to
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

pytestmark = pytest.mark.integration   # a browser

BUTTON = "#wf-status .ed-go"


def starter(hub, who="jo"):
    return remarks.raw(App(hub, dev=True)._new_workflow(hub.member(who)))


def write(page, data):
    """The workflow written in the Text tab, and back to the diagram, where the problems it has are said."""
    page.click("#wf-editor [data-tab=toml]")
    page.until("!document.querySelector('#wf-text').hidden")
    page.run(f"(() => {{ const t = document.querySelector('#wf-toml'); t.value = {json.dumps(json.dumps(data))}; "
             "t.dispatchEvent(new Event('input', { bubbles: true })); })()")
    page.click("#wf-editor [data-tab=visual]")
    page.until(f"!document.querySelector('#wf-visual').hidden && document.querySelector('{BUTTON}')")


def says(words):
    return f"[...document.querySelectorAll('#wf-status li')].find((n) => n.textContent.includes({json.dumps(words)}))"


def press(page, words):
    """Tab to the problem that says ``words``, and Enter: the keyboard alone."""
    done(page)
    for _ in range(150):
        if page.run(f"{FOCUS}.matches('{BUTTON}') && {FOCUS}.textContent.includes({json.dumps(words)})"):
            page.key("Enter")
            return
        page.key("Tab")
    pytest.fail(f"Tab never reached the problem that says {words!r}")


def marked(page, key):
    return page.run(f"(() => {{ const n = document.querySelector({json.dumps(pick(key))}); return [!!n.querySelector('.k-problem'),"
                    " n.getAttribute('aria-label').includes('has a problem'), n.getAttribute('aria-pressed')]; })()")


def on_screen(page, expression):
    return page.run(f"(() => {{ const r = ({expression}).getBoundingClientRect(); return r.top >= 0 && r.left >= 0 && "
                    "r.bottom <= innerHeight && r.right <= innerWidth; })()")


@pytest.mark.parametrize("window,touch", [((1440, 900), False), ((390, 844), True)], ids=["desk", "phone"])
def test_a_problem_pressed_opens_the_form_at_its_field_with_the_card_marked_and_in_view(hub, window, touch):
    data = starter(hub)
    data["state"][0]["work"][0]["due"] = "soon"
    data["edge"][2]["when"] = "a ("
    data["cancel_by"] = "x"
    with editing(hub, window=window, touch=touch) as page:
        page.until(READY)
        write(page, data)
        page.until(f"document.querySelector({json.dumps(pick('work:doing:do-it'))} + ' .k-problem')")
        assert marked(page, "work:doing:do-it") == [True, True, "false"]
        assert page.run(f"!{says('cancel_by')}.querySelector('button')")  # no one place: words as they were
        # a way out's name is marked in words too, and its problem leads to its condition
        assert page.run(f"(() => {{ const n = document.querySelector({json.dumps(pick('edge:rejected'))}); return "
                        "n.textContent.startsWith('! ') && n.getAttribute('aria-label').includes('has a problem'); })()")
        press(page, "when:")
        assert page.run(f"!!{FOCUS}.closest('[data-k=when]') && {FOCUS}.value === 'a ('")
        assert page.run("document.querySelector('dialog.sp').getAttribute('aria-label')").startswith("Way out")
        assert seen(page, pick("edge:rejected")) and on_screen(page, FOCUS)

        press(page, "due is a duration")
        assert page.run(f"!!{FOCUS}.closest('[data-k=due]') && {FOCUS}.value === 'soon'")
        assert marked(page, "work:doing:do-it") == [True, True, "true"]
        assert seen(page, pick("work:doing:do-it")) and on_screen(page, FOCUS)
        if not touch:  # beside each other: both on the screen
            assert on_screen(page, f"document.querySelector({json.dumps(pick('work:doing:do-it'))})")

        page.key("a", 2)
        page.type("2d")
        done(page)                                                    # what is typed is the workflow's once Done
        page.until(f"!{says('due is a duration')} && !document.querySelector({json.dumps(pick('work:doing:do-it'))} "
                   "+ ' .k-problem')")
        assert marked(page, "work:doing:do-it")[:2] == [False, False]
        assert page.run(f"document.documentElement.scrollWidth <= {window[0]}")

        page.click("#wf-editor [data-tab=toml]")  # beside the text they are words, as they were
        page.until(f"!document.querySelector('#wf-text').hidden && !document.querySelector('{BUTTON}')")
        assert page.run(says("when:") + " !== undefined")


def test_back_from_the_text_the_problems_are_said_once_and_stay(hub):
    """The check that takes the text to the diagram covers what was typed: none follows it, which would take the list away again
    for as long as it runs."""
    data = starter(hub)
    data["edge"][2]["when"] = "a ("
    data["cancel_by"] = "x"
    with editing(hub) as page:
        page.until(READY)
        page.run("(() => { const f = window.fetch; window.sent = []; window.fetch = (url, ...more) => { "
                 "if (String(url).includes('/workflows/check')) sent.push(1); return f(url, ...more); }; })()")
        write(page, data)
        page.run("setTimeout(() => { window.later = true; }, 600)")   # after any timer the text left behind: those take 500
        page.until("window.later")
        assert page.run("sent.length") == 2   # to the text, and back
        assert page.run(f"!!{says('cancel_by')}")


def test_two_parts_with_one_id_each_lead_to_their_own(hub):
    data = starter(hub)
    data["state"][2]["id"] = "doing"
    data["state"][1]["work"][0]["risk"] = "huge"
    with editing(hub) as page:
        page.until(READY)
        write(page, data)
        press(page, "two states share an id")
        assert page.run(f"!!{FOCUS}.closest('[data-k=id]')")
        assert page.run("document.querySelector('#wf-panel [data-k=label] input').value") == "Closed"
        press(page, "risk is one of")
        assert page.run(f"!!{FOCUS}.closest('[data-k=risk]')")
        assert model(page)["state"][1]["work"][0]["risk"] == "huge" and "Approve" in page.run("document.querySelector('#wf-panel [data-k=title] input').value")


def test_with_no_main_record_type_a_new_workflow_opens_with_one_request_that_leads_to_about(no_subject):  # noqa: F811
    boat = no_subject[0]
    with editing(boat, who="sophie") as page:
        page.until(f"document.querySelector('{BUTTON}')")
        assert page.run("[...document.querySelectorAll('#wf-status button, #wf-status li')].map((n) => n.textContent)") == [
            "Choose what this workflow is about."]
        assert not page.run("document.querySelector('#wf-canvas .k-problem')")
        tab_to(page, BUTTON)
        page.key("Enter")
        # with this many types the list has a search box of its own, and the select it writes into is behind it
        assert page.run(f"!!{FOCUS}.closest('[data-k=record]') && {FOCUS}.matches('select, input[role=combobox]')")
        page.run("(() => { const s = document.querySelector('#wf-panel [data-k=record] select'); s.value = s.options[1].value; "
                 "s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        page.until(READY)
