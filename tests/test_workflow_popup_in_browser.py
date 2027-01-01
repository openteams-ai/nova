"""The popup a workflow's settings open in (``settingsPopup`` and ``editor`` in nova/web/assets.py): nothing is changed until Done,
Done is one step, Cancel leaves the definition as it was, a definition that only is read opens with Close. In headless Chrome
against the running app, driven as in tests/test_workflow_editor_in_browser.py.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from chrome_helper import chrome_tab
from conftest import M, tree_org
from nova import remarks
from nova.hub import Invalid
from nova.web.server import App, make_handler
from gates_yard import a_task
from test_own_actions import approved
from test_workflow_from_lifecycle import about
from test_workflow_editor_in_browser import CTRL, FOCUS, MODEL, READY, Driven, card, draw, editing, fit, model, node, pick, tab_to, ways
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

pytestmark = pytest.mark.integration   # a browser

SHIPPED = sorted(Path(__file__).parent.parent.glob("modules/*/workflows/*.json"))
OPEN = "!!document.querySelector('dialog.sp[open]')"
NAME = "dialog.sp input.sp-name"
PRIMARY = "dialog.sp [data-primary]"


@contextlib.contextmanager
def chrome_on(hub, path, who="jo"):
    """A page of the running app that is not the editor."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=(1440, 900), timeout=90) as (chrome, tab, _):
            yield Driven(chrome, tab)
    finally:
        httpd.shutdown()
        httpd.server_close()


def shut(page):
    page.until(f"!{OPEN}")


def test_a_state_is_added_by_the_keyboard_alone_and_is_in_the_diagram_only_after_add_state(hub):
    with editing(hub) as page:
        page.until(READY)
        tab_to(page, "[data-add-state]")
        page.key("Enter")
        page.until(f"{FOCUS}.matches('{NAME}')")
        assert page.run("document.querySelector('dialog.sp').getAttribute('aria-label')") == "New state"
        assert page.run("document.querySelectorAll('#wf-canvas .react-flow__node-card[data-id^=\"s:\"]').length") == 3
        page.key("Enter")                                                        # no name: it says so and stays
        page.until("document.querySelector('dialog.sp [role=alert]')")
        assert page.run(OPEN)
        page.type("Parked")
        page.key("Enter")
        shut(page)
        page.until(f"document.querySelector({json.dumps(node('s:parked'))})")
        assert [s["id"] for s in model(page)["state"]] == ["doing", "approving", "parked", "closed"]
        assert [w[2:] for w in ways(page) if w[3] == "parked"] == [("approving", "parked")]
        assert page.run(f"{FOCUS}.dataset.pick") == "state:parked"


def test_cancel_and_escape_leave_the_definition_byte_for_byte_and_what_was_left_out_can_be_brought_back(hub):
    with editing(hub) as page:
        page.until(READY)
        before = page.run(MODEL)
        page.click(card("s:doing"))
        page.click(NAME)
        page.key("a", CTRL)
        page.type("Under way")
        page.click("dialog.sp [data-k=locked] input")
        page.click("dialog.sp .sp-adds button:first-child")                       # a task, one level in
        page.until("document.querySelector('dialog.sp [data-back]')")
        page.key("Escape")                                                        # back to the state
        page.until("!document.querySelector('dialog.sp [data-back]')")
        assert page.run(OPEN)
        page.key("Escape")                                                        # and out
        shut(page)
        assert page.run(MODEL) == before and page.run("document.querySelector('[data-undo]').disabled")
        assert "Your changes were left out." in page.run("document.querySelector('.sp-toast').textContent")
        page.click(".sp-toast button")
        page.until(OPEN)
        assert page.run(f"document.querySelector('{NAME}').value") == "Under way"
        page.click("dialog.sp .sp-foot button.secondary")                         # Cancel, the button
        shut(page)
        assert page.run(MODEL) == before


def test_text_selected_from_a_box_and_let_go_beside_the_popup_leaves_it_open(hub):
    with editing(hub) as page:
        page.until(READY)
        page.click(card("s:doing"))
        write(page, NAME, "Under way")
        page.drag(page.at(NAME), (5, 450))
        assert page.run(OPEN) and page.run(f"document.querySelector('{NAME}').value") == "Under way"
        page.click((5, 450))                                                      # pressed and let go there: it is left
        shut(page)


def test_one_done_is_one_step_for_undo(hub):
    with editing(hub) as page:
        page.until(READY)
        before = page.run(MODEL)
        page.click(card("s:doing"))
        page.click(NAME)
        page.key("a", CTRL)
        page.type("Under way")
        page.click("dialog.sp [data-k=locked] input")
        page.click("dialog.sp .sp-adds button:first-child")
        page.until("document.querySelector('dialog.sp [data-back]')")
        page.click(PRIMARY)                                                       # back to the state
        page.click(PRIMARY)                                                       # Done
        shut(page)
        after = page.run(MODEL)
        assert after != before
        page.click("[data-undo]")
        assert page.run(MODEL) == before and page.run("document.querySelector('[data-undo]').disabled")
        page.click("[data-redo]")
        assert page.run(MODEL) == after


def test_cancel_on_a_way_just_drawn_removes_it_and_done_keeps_it_as_one_step(hub):
    undo = "document.querySelector('[data-undo]').disabled"
    with editing(hub) as page:
        page.until(READY)
        fit(page)
        before, was = page.run(MODEL), ways(page)
        for leave in (lambda: page.key("Escape"), lambda: page.click("dialog.sp .sp-foot button.secondary")):
            draw(page, "s:doing", card("s:closed"))
            page.until(OPEN)
            assert len(ways(page)) == len(was) + 1
            leave()
            shut(page)
            assert page.run(MODEL) == before and page.run(undo)
        draw(page, "s:doing", card("s:closed"))                                   # its name typed, left, and brought back
        page.until(f"{FOCUS}.matches('{NAME}')")
        page.type("Skip")
        page.key("Escape")
        shut(page)
        assert page.run(MODEL) == before
        page.click(".sp-toast button")
        page.until(OPEN)
        assert page.run(f"document.querySelector('{NAME}').value") == "Skip"
        page.click("dialog.sp .sp-foot button.secondary")
        shut(page)
        assert page.run(MODEL) == before and page.run(undo)
        draw(page, "s:doing", card("s:closed"))                                   # Done, nothing changed in it: it stays
        page.until(OPEN)
        page.click(PRIMARY)
        shut(page)
        assert [w[2:] for w in ways(page) if w not in was] == [("doing", "closed")]
        page.click("[data-undo]")
        assert page.run(MODEL) == before and page.run(undo)


def test_who_edits_a_state_is_picked_by_name_and_nothing_picked_says_nothing(hub):
    box = "dialog.sp [data-k=roles] input"
    with editing(hub) as page:
        page.until(READY)
        for ticked in (True, False):
            page.click(card("s:doing"))
            page.until(f"document.querySelector('{box}')")
            page.click(box)
            page.click(PRIMARY)
            shut(page)
            said = next(x for x in model(page)["state"] if x["id"] == "doing").get("edit_by")
            assert (len(said["roles"]) == 1 and set(said) == {"roles"}) if ticked else said is None


def test_a_way_nova_takes_when_work_is_cancelled_is_picked_in_its_popup(hub):
    box = "dialog.sp [data-k=on] select"
    with editing(hub) as page:
        page.until(READY)
        page.click(pick("edge:rejected"))
        page.until(f"document.querySelector('{box}')")
        page.run(f"(()=>{{const s=document.querySelector('{box}');s.value='cancelled';s.dispatchEvent(new Event('change',{{bubbles:true}}));}})()")
        page.until("!document.querySelector('dialog.sp [data-k=by_hand]') && !document.querySelector('dialog.sp [data-k=when]')")   # asked nothing more
        page.click(PRIMARY)
        shut(page)
        assert next(x for x in model(page)["edge"] if x["id"] == "rejected")["on"] == "cancelled"


def switch(page, key):
    """The switch of ``key`` pressed, its section opened first where it is under More."""
    page.until(f"document.querySelector('dialog.sp [data-k={key}]')")
    page.run(f"(() => {{ const d = document.querySelector('dialog.sp [data-k={key}]').closest('details'); if (d) d.open = true; }})()")
    page.click(f"dialog.sp [data-k={key}] input")


def test_what_a_state_and_a_way_say_beyond_the_common_is_set_and_taken_off_in_their_popups(hub):
    with editing(hub) as page:
        page.until(READY)
        page.click(card("s:closed"))
        switch(page, "uncounted")
        page.click(PRIMARY)
        shut(page)
        page.click(card("s:doing"))
        page.run("(() => { const s = document.querySelector('dialog.sp [data-k=contents] select'); s.value = 'open';"
                 " s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        switch(page, "contents_go_on")
        page.click(PRIMARY)
        shut(page)
        states = {x["id"]: x for x in model(page)["state"]}
        assert states["closed"]["uncounted"] is True
        assert states["doing"]["contents"] == "open" and states["doing"]["contents_go_on"] is True
        page.click(pick("edge:rejected"))                             # its state has work: nothing of a move by hand yet
        page.until("document.querySelector('dialog.sp [data-k=by_hand]')")
        assert not page.run("!!document.querySelector('dialog.sp [data-k=comment]')")
        for key in ("by_hand", "comment", "escalation", "main"):
            switch(page, key)
        page.click(PRIMARY)
        shut(page)
        edge = next(x for x in model(page)["edge"] if x["id"] == "rejected")
        assert edge["by_hand"] and edge["comment"] and edge["escalation"] and edge["main"]
        page.click(pick("edge:rejected"))
        for key in ("comment", "escalation", "main", "by_hand"):      # switched off, the key is taken off
            switch(page, key)
        page.click(PRIMARY)
        shut(page)
        assert not {"by_hand", "comment", "escalation", "main"} & set(next(x for x in model(page)["edge"] if x["id"] == "rejected"))


def test_what_has_no_control_is_said_in_words_and_stays_as_it_was_written(hub):
    with editing(hub) as page:
        page.until(READY)
        doc = model(page)
        next(x for x in doc["state"] if x["id"] == "doing")["signatures"] = []
        next(x for x in doc["edge"] if x["id"] == "rejected").update(out_of_use={}, writes="stamp-it")
        page.click("[data-tab=toml]")
        page.until("!document.querySelector('#wf-text').hidden")   # Nova's own text has come: it would be written over this one
        page.run(f"document.querySelector('#wf-toml').value = {json.dumps(json.dumps(doc))}")
        page.click("[data-tab=visual]")
        page.until("!document.querySelector('#wf-visual').hidden && document.querySelector('#wf-canvas .ng-node')")
        page.settle()
        for opener, words in ((card("s:doing"), ["Signatures given here: None. Changed in its text."]),
                              (pick("edge:rejected"), ["Nova fills in fields as the move is made. Changed in its text.",
                                                       "A record that takes this way is out of use. Changed in its text."])):
            page.click(opener)
            page.until("document.querySelector('dialog.sp[open] .sp-hint')")
            said = page.run("[...document.querySelectorAll('dialog.sp .sp-hint')].map((n) => n.textContent)")
            assert set(words) <= set(said), said
            page.click(PRIMARY)
            shut(page)
        page.click("[data-tab=toml]")
        page.until("!document.querySelector('#wf-text').hidden")
        back = remarks.raw(page.run("document.querySelector('#wf-toml').value"))
        assert next(x for x in back["state"] if x["id"] == "doing")["signatures"] == []
        edge = next(x for x in back["edge"] if x["id"] == "rejected")
        assert edge["out_of_use"] == {} and edge["writes"] == "stamp-it"


# every part the diagram has and the workflow's own settings, each with what opens one level in: opened, its name written again as it
# is (so Done takes what the popup holds, not the copy from before), and closed with Done
ALL = """(() => {
  const q = (s) => document.querySelector(s), d = () => q('dialog.sp'), primary = () => d().querySelector('[data-primary]').click();
  const touch = () => { const n = d().querySelector('input.sp-name, [data-k=label] input');
    if (n) n.dispatchEvent(new Event('input', { bubbles: true })); };
  let inside = 0;
  const deeper = () => { const rows = () => [...d().querySelectorAll('.sp-body .sp-row, .sp-body .sp-chip-open')];
    for (let i = 0; i < rows().length; i++) { rows()[i].click(); if (!d().querySelector('[data-back]')) throw new Error('not one level in');
      inside++; touch(); primary(); } };
  const keys = [...document.querySelectorAll('#wf-canvas [data-pick]')].map((n) => n.dataset.pick);
  const opens = [...keys.map((k) => () => q(`#wf-canvas [data-pick="${CSS.escape(k)}"]`).click()), () => q('[data-settings]').click()];
  for (const open of opens) { open(); if (!d() || !d().open) throw new Error('no popup'); touch(); deeper(); primary();
    if (d().open) throw new Error('not closed: ' + d().getAttribute('aria-label')); }
  return [keys.length, inside]; })()"""


def differ(a, b, at=""):
    """Where two definitions are not the same, each as ``(path, before, after)``."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted({*a, *b}) for d in differ(a.get(k, "-"), b.get(k, "-"), f"{at}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differ(x, y, f"{at}[{i}]")]
    return [] if a == b or {a if isinstance(a, str) else 0, b if isinstance(b, str) else 0} == {"-", ""} else [(at, a, b)]  # "" is not sent


def test_every_part_of_every_shipped_workflow_opened_and_closed_with_done_comes_out_the_same(hub):
    assert len(SHIPPED) > 10
    with editing(hub) as page:
        opened = inside = 0
        for path in SHIPPED:
            page.click("[data-tab=toml]")
            page.until("!document.querySelector('#wf-text').hidden")
            page.run(f"document.querySelector('#wf-toml').value = {json.dumps(path.read_text())}")
            page.click("[data-tab=visual]")
            page.until("!document.querySelector('#wf-visual').hidden && document.querySelector('#wf-canvas .ng-node')")
            page.settle()
            before = page.run(MODEL)
            parts, within = page.run(ALL)
            assert parts >= 2, path.stem
            assert differ(json.loads(before), model(page)) == [], path.stem
            opened, inside = opened + parts, inside + within
        assert opened > 100 and inside > 20


def test_a_definition_that_is_only_read_opens_in_the_same_popup_with_close_alone(hub):
    with chrome_on(hub, f"/workflows/{hub.workflows()[0]['row']['workflow_id']}") as page:
        page.until("document.querySelector('.wf-canvas [data-pick^=\"state:\"]')")
        first = page.run("document.querySelector('.wf-canvas [data-pick^=\"state:\"]').dataset.pick")
        page.run(f"document.querySelector('.wf-canvas [data-pick=\"{first}\"]').focus()")
        page.key("Enter")
        page.until(OPEN)
        assert page.run("document.querySelectorAll('dialog.sp input, dialog.sp select, dialog.sp textarea').length") == 0
        assert page.run("[...document.querySelectorAll('dialog.sp .sp-foot button')].map((b) => b.textContent)") == ["Close"]
        page.key("Escape")
        shut(page)
        assert page.run(f"{FOCUS}.dataset.pick") == first


# ------------------------------------------------------------------------------------------------ a whole workflow
def option(page, selector, text):
    """``text`` picked in the list ``selector`` as a person at the keyboard picks it: with the arrow keys, or, in a list that says which module
    a choice came from (#787), by typing its name."""
    sel = f"document.querySelector({json.dumps(selector)})"
    page.run(f"window.saysIt = (o) => o.textContent.replace(/ \\(from .*\\)$/, '') === {json.dumps(text)}")
    page.until(f"[...({sel} || {{ options: [] }}).options].some(saysIt)")
    if page.run(f"!!{sel}.closest('.picker')"):
        page.run(f"document.querySelectorAll('[data-typed]').forEach((n) => n.removeAttribute('data-typed')); "
                 f"{sel}.closest('.picker').querySelector('input[role=combobox]').dataset.typed = '1'")
        write(page, "[data-typed]", text)
        page.until("[...document.querySelectorAll('.live-menu:not([hidden]) li[aria-selected=true] b')].some((b) => b.textContent === " + json.dumps(text) + ")")
        page.key("Enter")
    else:
        want, now = (page.run(f"(() => {{ const s = {sel}; return [[...s.options].findIndex(saysIt), s.selectedIndex]; }})()"))
        page.run(f"{sel}.focus()")
        for _ in range(abs(want - now)):
            page.key("ArrowDown" if want > now else "ArrowUp")
    page.until(f"saysIt({sel}.selectedOptions[0])")


def write(page, selector, text):
    """What the box holds is replaced, by a click in it and typing."""
    page.click(selector)
    page.key("a", CTRL)
    page.type(text)


def press(page, words, within="dialog.sp .sp-body"):
    """The button that says ``words``, clicked."""
    page.run(f"(() => {{ document.querySelectorAll('[data-press]').forEach((n) => n.removeAttribute('data-press'));"
             f" [...document.querySelectorAll({json.dumps(within + ' button')})].find((b) => b.textContent === {json.dumps(words)}).dataset.press = '1'; }})()")
    page.click("[data-press]")


def test_a_workflow_that_starts_on_mondays_makes_a_record_and_a_package_is_built_in_the_popup_and_proposed(hub):
    tree_org(hub)
    with editing(hub, window=(1440, 900)) as page:
        page.until(READY)
        page.click("[data-settings]")
        write(page, NAME, "Monday quality pack")
        write(page, "dialog.sp [data-k=summary] textarea", "Puts the week's quality pack together every Monday.")
        write(page, "dialog.sp [data-k=due] input, dialog.sp [data-k=within] input[type=number]", "5")
        page.click(PRIMARY)
        shut(page)

        page.click(pick("start"))
        page.click("dialog.sp [data-key='schedule event:schedule'] + span")
        page.until("document.querySelector(\"dialog.sp [data-key='schedule:mon']\").checked")
        option(page, "dialog.sp [data-k=type] select", "Customer")
        # a Customer requires these: each is given here, or the proposal is refused
        for row, (label, path, value) in enumerate((("Family name", "name.0.family", "Monday pack"), ("Given name", "name.0.given.0", "Weekly"),
                                                    ("Date of birth", "birthDate", "2000-01-03"))):
            # the button is there once the choice before it has drawn the popup again
            page.until("[...document.querySelectorAll('dialog.sp .sp-body button')].some((b) => b.textContent === '+ Add')")
            press(page, "+ Add")
            option(page, f"dialog.sp [data-k=data] .obj-row:nth-child({row + 1}) select[aria-label=name]", label)
            box = f"dialog.sp [data-k=data] input[aria-label='value of {path}']"
            if path == "birthDate":   # a date box: its value set as its picker sets it (what is typed in it follows the machine's locale)
                page.until(f"document.querySelector(\"{box}\")")
                page.run(f"(() => {{ const d = document.querySelector(\"{box}\"); d.value = '{value}'; d.dispatchEvent(new Event('input', {{ bubbles: true }})); }})()")
            else:
                write(page, box, value)
        press(page, "Add an automation")
        page.until("document.querySelector('dialog.sp [data-back]')")
        write(page, NAME, "Make the quality package")
        option(page, "dialog.sp [data-k=action] select", "Make package")
        write(page, "dialog.sp [data-param=template] input", "Quality pack")
        write(page, "dialog.sp [data-param=into] input", "Station documents/Quality")
        option(page, "dialog.sp [data-param=make_folders] select", "yes")
        write(page, "dialog.sp [data-param=title] input", "Weekly quality pack")
        page.click(PRIMARY)                                                       # back to the start
        page.click(PRIMARY)
        shut(page)

        page.click(card("s:doing"))
        write(page, NAME, "Preparing the pack")
        page.click("dialog.sp .sp-body .sp-row")                                  # its work
        write(page, NAME, "Fill in the pack")
        page.click("dialog.sp [data-k=skill] input[role=combobox]")
        page.type("dms")
        page.key("ArrowDown")
        page.key("Enter")
        page.until("document.querySelector('dialog.sp [data-k=skill] .chip, dialog.sp [data-k=skill] [data-value]')")
        page.click(PRIMARY)                                                       # back to the state
        press(page, "Add a way out")
        write(page, NAME, "Send it for approval")
        option(page, "dialog.sp [data-k=to] select", "Waiting for approval")
        press(page, "Add an automation")
        write(page, NAME, "Say it is ready")
        write(page, "dialog.sp [data-param=to] input", "jo")
        write(page, "dialog.sp [data-param=subject] input", "The quality pack is ready")
        page.click(PRIMARY)                                                       # back to the way out
        page.click(PRIMARY)                                                       # back to the state
        page.click(PRIMARY)
        shut(page)

        page.until(READY + " || document.querySelector('#wf-status .ed-problems')")
        assert page.run(f"!!({READY})"), page.run("document.querySelector('#wf-status').textContent")
        write(page, "#wf-propose input[name=note]", "the Monday pack")
        # the load waited for is the one this sends: none that was heard before it
        page.chrome.events[:] = [e for e in page.chrome.events if e.get("method") != "Page.loadEventFired"]
        page.key("Enter")
        page.chrome.event("Page.loadEventFired")
        assert hub.versions("monday-quality-pack"), page.run("location.pathname + ': ' + document.body.innerText.slice(0, 2000)")
    proposed = hub.versions("monday-quality-pack")[0]
    doc = remarks.raw(proposed["source"])
    assert proposed["status"] == "proposed" and doc["title"] == "Monday quality pack" and doc["deadline"] == {"within": "5d"}
    assert doc["trigger"] == {"schedule": "weekly mon 08:00"} and doc["record"] == "Customer"
    first, second = doc["start"]["do"]
    assert doc["start"]["makes"] == first["id"] and first["params"] == {"type": "Customer", "data": {
        "name.0.family": "Monday pack", "name.0.given.0": "Weekly", "birthDate": "2000-01-03"}}
    assert second["action"] == "dms.make-package" and second["params"] == {
        "template": "Quality pack", "into": "Station documents/Quality", "make_folders": True, "title": "Weekly quality pack"}
    task = doc["state"][0]["work"][0]
    assert task["title"] == "Fill in the pack" and task["skill"].startswith("dms")
    way = next(e for e in doc["edge"] if e["label"] == "Send it for approval")
    assert way["to"] == "approving" and way["do"][0]["params"]["subject"] == "The quality pack is ready"


def test_a_new_workflow_with_a_schedule_and_a_record_has_in_each_space_ticked_and_names_a_place_when_unticked(hub):
    tree_org(hub)
    box, place = "dialog.sp [data-k=in_spaces] input", "dialog.sp [data-k=at] select"
    with editing(hub, window=(1440, 900)) as page:
        page.until(READY)
        page.click(pick("start"))
        page.click("dialog.sp [data-key='schedule event:schedule'] + span")
        page.until("document.querySelector('dialog.sp [data-k=type] select option[value=Document]')")
        option(page, "dialog.sp [data-k=type] select", "Controlled document")
        page.until(f"document.querySelector('{box}') && document.querySelector('{box}').checked")
        assert not page.run(f"!!document.querySelector('{place}')") and model(page)["trigger"]["in_spaces"] is True
        page.click(box)
        page.until(f"document.querySelector('{place}')")
        assert "in_spaces" not in model(page)["trigger"]


def test_it_has_the_tick_too_where_an_automation_of_its_own_makes_the_record(hub):
    tree_org(hub)
    with editing(hub, window=(1440, 900)) as page:
        page.until(READY)
        about(page, "DocumentPackage")
        page.click(PRIMARY)
        shut(page)
        page.click(pick("start"))
        page.click("dialog.sp [data-key='schedule event:schedule'] + span")
        press(page, "Add an automation")
        write(page, NAME, "Make the pack")
        option(page, "dialog.sp [data-k=action] select", "Make package")
        page.click(PRIMARY)                                                       # back to the start
        option(page, "dialog.sp [data-k=type] select", 'What "Make the pack" makes')
        page.until("document.querySelector('dialog.sp [data-k=in_spaces] input')?.checked")
        assert model(page)["trigger"]["in_spaces"] is True


def test_the_first_automation_on_the_way_in_is_set_as_what_makes_the_record(hub):
    tree_org(hub)
    with editing(hub) as page:
        page.until(READY)
        page.click(pick("start"))
        press(page, "Add an automation")
        write(page, NAME, "Make the pack")
        option(page, "dialog.sp [data-k=action] select", "Make package")
        write(page, "dialog.sp [data-param=template] input", "Quality pack")
        write(page, "dialog.sp [data-param=into] input", "Station documents/Quality")
        page.click(PRIMARY)                                                       # back to the start
        option(page, "dialog.sp [data-k=type] select", 'What "Make the pack" makes')
        assert page.run("!document.querySelector('dialog.sp [data-k=data]') && !!document.querySelector('dialog.sp .sp-row')")
        page.click(PRIMARY)
        shut(page)
        said = model(page)["start"]
        assert said["makes"] == said["do"][0]["id"]
        before = page.run(MODEL)
        page.click(pick("start"))
        page.click(PRIMARY)
        shut(page)
        assert page.run(MODEL) == before
        page.until(READY)
        write(page, "#wf-propose input[name=note]", "the pack")
        page.key("Enter")
        page.chrome.event("Page.loadEventFired")
    doc = remarks.raw(hub.versions("my-workflow")[0]["source"])
    assert doc["start"]["makes"] == doc["start"]["do"][0]["id"]
    with editing(hub) as page:                                                    # and taken off with its automation
        page.until(READY)
        page.click(pick("start"))
        press(page, "Add an automation")
        page.click(PRIMARY)
        option(page, "dialog.sp [data-k=type] select", 'What "Do it automatically" makes')
        page.click("dialog.sp .sp-chips button[aria-label^='Take off']")
        page.click(PRIMARY)
        shut(page)
        assert "makes" not in model(page)["start"] and not model(page)["start"].get("do")


# ------------------------------------------------------------------------------------ what an earlier automation gives back
SUMS = [{"name": "won", "label": "Won", "type": "decimal", "scale": 2}, {"name": "open_deals", "label": "Open deals", "type": "number"},
        {"name": "week", "label": "Week", "type": "date"}]
CODE = "def run(input):\n    return {}\n"


def organization_action(hub, aid, title, **over):
    source = json.dumps({"id": aid, "title": title, "record": "Customer", "params": [], "reads": ["given"], "writes": {}, "code": CODE, **over})
    try:
        approved(hub, source)
    except Invalid as exc:
        raise AssertionError(exc.problems) from None


def adding(aid, title):
    return {"id": aid, "title": title, "action": "own.add-up", "params": {}}


@pytest.fixture
def deals(hub):
    """A workflow with automations that give values back, before the one that takes them and on the branch beside it."""
    organization_action(hub, "add-up", "Add up the deals", output=SUMS)
    organization_action(hub, "mark", "Mark the deals", writes={"notice": True},
                        params=[{"name": "amount", "label": "Amount", "type": "decimal", "scale": 2}, {"name": "day", "label": "Day", "type": "date"},
                                {"name": "note", "label": "Note", "type": "string"}])
    mark = {"id": "mark", "title": "Mark", "action": "own.mark", "params": {}}
    wf = {"id": "deals", "title": "Deals", "record": "Customer", "trigger": {},
          "start": {"to": "asked", "do": [adding("opening", "Opening sums")]},
          "state": [{"id": "asked", "label": "Asked", "work": [a_task("ask")]}, {"id": "counted", "label": "Counted", "work": [a_task("look")]},
                    {"id": "done", "label": "Done", "terminal": True}, {"id": "parked", "label": "Parked", "terminal": True}],
          "edge": [{"id": "count", "from": "asked", "to": "counted", "do": [adding("tally", "Count them")]},
                   {"id": "finish", "label": "Finish", "from": "counted", "to": "done", "do": [adding("early", "Early sums"), mark]},
                   {"id": "aside", "label": "Set aside", "from": "counted", "to": "parked",
                    "do": [adding("beside", "Sums beside"), dict(mark, id="mark-aside")]}]}
    out = hub.propose_workflow(M(hub, "jo"), json.dumps(wf), "count")
    hub.approve_workflow(M(hub, "rana"), "deals", out["version"])
    return hub


def open_part(page, key):
    """By the keyboard: a box of a long diagram may be out of the canvas's sight."""
    page.run(f"document.querySelector({json.dumps(pick(key))}).focus()")
    page.key("Enter")
    page.until(OPEN)


def offered(page, name):
    """The list beside a parameter's box, as ``{group: [value]}``; "" for what no earlier automation gives."""
    return page.run(f"""(() => {{ const out = {{}}; for (const o of document.querySelector('#wf-panel [data-param={name}] select.run-ref').options)
        if (o.value) (out[o.parentElement.label || ''] = out[o.parentElement.label || ''] || []).push(o.value); return out; }})()""")


def insert(page, name, value):
    page.run(f"(() => {{ const s = document.querySelector('#wf-panel [data-param={name}] select.run-ref'); s.value = {json.dumps(value)}; "
             "s.dispatchEvent(new Event('change', { bubbles: true })); })()")


def sums(group):
    return [f"{group}.won", f"{group}.open_deals", f"{group}.week"]


def test_insert_offers_what_automations_that_have_run_give_back_and_none_of_another_branch(deals):
    with editing(deals, "/workflows/deals/edit") as page:
        open_part(page, "do:finish:mark")
        page.until("document.querySelector('#wf-panel [data-param=note] select.run-ref')")
        notes = offered(page, "note")
        assert {g: v for g, v in notes.items() if g} == {
            "Opening sums": sums("opening"), "Count them": sums("tally"), "Early sums": sums("early")}
        amounts, days = offered(page, "amount"), offered(page, "day")
        assert amounts["Count them"] == ["tally.won", "tally.open_deals"] and days["Count them"] == ["tally.week"]
        assert "run.today" in days[""] and "run.today" not in amounts.get("", [])
        page.click(PRIMARY)
        shut(page)
        open_part(page, "do:aside:mark-aside")                                   # the other branch: its own, not Early sums
        page.until("document.querySelector('#wf-panel [data-param=note] select.run-ref')")
        assert [g for g in offered(page, "note") if g] == ["Opening sums", "Count them", "Sums beside"]
    # the server takes every one that is offered
    source = json.loads(deals.workflow("deals")[1]["source"])
    for name, listed in (("note", notes), ("amount", amounts), ("day", days)):
        for value in [v for g, values in listed.items() if g for v in values]:
            source["edge"][1]["do"][1]["params"] = {name: "{{" + value + "}}"}
            deals.check_workflow(json.dumps(source), approving=True)


def test_a_value_of_the_run_in_a_number_box_is_a_chip_and_is_read_back_as_the_same_definition(deals):
    with editing(deals, "/workflows/deals/edit") as page:
        open_part(page, "do:finish:mark")
        page.until("document.querySelector('#wf-panel [data-param=amount] select.run-ref')")
        insert(page, "amount", "tally.won")
        chip = "#wf-panel [data-param=amount] .run-chip"
        page.until(f"document.querySelector('{chip}')")
        assert page.run(f"document.querySelector('{chip} > span').textContent") == "Won, from Count them"
        assert page.run("!document.querySelector('#wf-panel [data-param=amount] input')")
        page.click(PRIMARY)
        shut(page)
        written = page.run(MODEL)
        assert json.loads(written)["edge"][1]["do"][1]["params"] == {"amount": "{{tally.won}}"}
        open_part(page, "do:finish:mark")                                        # read back: the chip, and Done changes nothing
        page.until(f"document.querySelector('{chip}')")
        page.click(PRIMARY)
        shut(page)
        assert page.run(MODEL) == written
        open_part(page, "do:finish:mark")
        page.click(f"{chip} button")
        page.until("document.querySelector('#wf-panel [data-param=amount] input')")
        assert page.run("document.querySelector('#wf-panel [data-param=amount] input').value") == ""
        page.click(PRIMARY)
        shut(page)
        assert json.loads(page.run(MODEL))["edge"][1]["do"][1]["params"] == {}


def test_a_new_workflow_has_only_its_start_and_the_first_state_added_is_where_it_leads(hub, monkeypatch):
    monkeypatch.undo()                                                            # the product's own new workflow
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/workflows/new", cookie=("nova_as", "jo"), window=(1440, 900), timeout=90) as (chrome, tab, _):
            page = Driven(chrome, tab)
            page.until("document.querySelector('#wf-canvas .ng-node')")
            doc = model(page)
            assert not doc.get("state") and not doc.get("edge") and not doc["start"].get("to")
            assert page.run("(() => { const p = document.querySelector('.ed-first'); return !p.hidden && p.textContent; })()") == "Add the first state"
            page.settle()
            assert page.run("document.querySelector('#wf-status').textContent") == ""
            page.click("[data-add-state]")
            page.until(f"{FOCUS}.matches('{NAME}')")
            page.type("Lead")
            page.key("Enter")
            shut(page)
            page.until("document.querySelector('#wf-status li, #wf-status .loz')")
            assert model(page)["start"]["to"] == "lead" and page.run("document.querySelector('.ed-first').hidden")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_checks_of_a_start_are_chosen_under_more_in_its_popup(hub):
    approved(hub, json.dumps({"id": "may-start", "title": "May it start", "record": "Customer", "params": [], "reads": ["given"],
                              "writes": {}, "code": CODE}))
    with editing(hub) as page:
        page.until(READY)
        page.click(pick("start"))
        page.until("document.querySelector('dialog.sp details.sp-more')")
        page.click("dialog.sp details.sp-more summary")
        for label, key in (("Check a start with", "start_check"), ("Say above the start form", "start_note_check")):
            page.run(f"(() => {{ const s = [...document.querySelectorAll('dialog.sp label')].find((l) => l.firstChild.textContent === {json.dumps(label)})"
                     ".querySelector('select'); s.value = [...s.options].find((o) => o.textContent === 'May it start').value; "
                     "s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        page.click(PRIMARY)
        shut(page)
        said = model(page)["trigger"]
        assert said["start_check"] == said["start_note_check"] and "may-start" in said["start_check"]


def test_the_places_a_record_may_be_made_in_are_asked_for_when_the_start_is_opened(hub):
    tree_org(hub)
    with editing(hub, window=(1440, 900)) as page:
        page.until(READY)
        assert not page.run("'places' in JSON.parse(document.getElementById('wf-boot').textContent).catalog")
        asked = "performance.getEntriesByType('resource').filter((e) => e.name.endsWith('/api/workflows/places')).length"
        assert page.run(asked) == 0
        page.click(pick("start"))
        page.click("dialog.sp [data-key='schedule event:schedule'] + span")
        option(page, "dialog.sp [data-k=type] select", "Customer")
        page.until("!!document.querySelector('dialog.sp [data-k=data]')")
        assert page.run(asked) == 1


ID_BOX = "dialog.sp [data-k=id] input"
BACK = "dialog.sp [data-primary]"
ON_STATE = "document.querySelector('dialog.sp').getAttribute('aria-label').startsWith('State ')"


def under_more(page):
    page.until(f"document.querySelector('{ID_BOX}')")
    page.run(f"(() => {{ document.querySelector('{ID_BOX}').closest('details').open = true; }})()")


def ids(page):
    return [e["id"] for e in model(page)["edge"]]


def test_one_press_on_done_or_back_is_taken_while_the_box_just_typed_in_has_still_to_say_so(hub):
    """Leaving the Id box says ``change`` while the button is down, and the popup is drawn again for it: not before it is let go."""
    with editing(hub) as page:
        page.until(READY)
        before = page.run(MODEL)
        page.click(pick("edge:rejected"))                       # a way out, opened by itself: Done
        under_more(page)
        write(page, ID_BOX, "sent-back")
        page.click(PRIMARY)
        shut(page)
        assert "sent-back" in ids(page) and "rejected" not in ids(page)
        page.click("[data-undo]")                               # one Done, one step
        assert page.run(MODEL) == before and page.run("document.querySelector('[data-undo]').disabled")
        page.click(card("s:approving"))                         # a way out from inside its state: Back to the state
        page.click("dialog.sp .sp-row:has(.loz):last-of-type")
        under_more(page)
        was = page.run(f"document.querySelector('{ID_BOX}').value")
        write(page, ID_BOX, "on-again")
        page.click(BACK)
        page.until(f"{ON_STATE} && !document.querySelector('dialog.sp [data-back]')")
        assert "on-again" in ids(page) and was not in ids(page)
        page.click("dialog.sp .sp-foot button.secondary")       # Cancel: as it was
        shut(page)
        assert page.run(MODEL) == before


def test_one_press_on_another_control_is_taken_too_and_a_tap_is_as_good_as_a_click(hub):
    with editing(hub) as page:
        page.until(READY)
        page.click(pick("edge:rejected"))
        under_more(page)
        write(page, ID_BOX, "sent-back")
        main = "dialog.sp [data-k=main] input"
        page.click(main)                                        # a switch: flipped by the one press
        page.until(f"document.querySelector('{main}').checked")
        write(page, ID_BOX, "back-again")
        label = "dialog.sp input.sp-name"
        page.click(label)                                       # another box: it has the cursor
        assert page.run(f"{FOCUS}.matches('{label}')")
        write(page, ID_BOX, "once-more")
        page.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)
        page.swipe(page.at(PRIMARY))                            # one finger down and up
        shut(page)
        edge = next(x for x in model(page)["edge"] if x["id"] == "once-more")
        assert edge["main"]


@pytest.mark.parametrize("key", ["Enter", "Tab"])
def test_the_keyboard_leaves_the_id_box_as_the_mouse_does(hub, key):
    with editing(hub) as page:
        page.until(READY)
        before = page.run(MODEL)
        page.click(pick("edge:rejected"))
        under_more(page)
        write(page, ID_BOX, "sent-back")
        page.key(key)
        if key == "Tab":
            page.until("document.querySelector('dialog.sp').contains(document.activeElement)")
            page.click(PRIMARY)
        shut(page)
        assert "sent-back" in ids(page)
        page.click("[data-undo]")
        assert page.run(MODEL) == before and page.run("document.querySelector('[data-undo]').disabled")


def test_escape_and_cancel_from_the_id_box_leave_the_definition_as_it_was(hub):
    with editing(hub) as page:
        page.until(READY)
        before = page.run(MODEL)
        for leave in (lambda: page.key("Escape"), lambda: page.click("dialog.sp .sp-foot button.secondary")):
            page.click(pick("edge:rejected"))
            under_more(page)
            write(page, ID_BOX, "sent-back")
            leave()
            shut(page)
            assert page.run(MODEL) == before and page.run("document.querySelector('[data-undo]').disabled")
