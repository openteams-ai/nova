"""Beside the screen a way out asks, in the workflow editor: Edit and New screen, for who may propose screens; a new one goes into
Standard under the name, which the editor then offers (#766). The browser half is at the end."""
import json
import urllib.parse

import pytest

import specs
from conftest import M
from nova.hub import Invalid
from nova.web.server import App
from specs import SCREENS, approve, draft, space
from test_module_added_pages import _at, _get
from test_screen_canvas import BERTH, NAMED, SCREEN, saves
from test_screens import put

STANDARD = f"{SCREENS}/standard"
KEPT = {**BERTH, "owner": ["Space"]}   # a type a space may hold, so a specification may give it a screen


FORM = {**SCREEN, "tab": [{"label": "Main", "fields": ["name", "depth", "owned_by"]}]}


def yard_of(hub):
    put(hub, "type", KEPT)
    put(hub, "screen", FORM)
    put(hub, "type", {**NAMED, **KEPT, "screens": NAMED["screens"]})


def asked(hub, who="amara", tid="Berth") -> dict:
    return json.loads(_get(hub, who, f"/api/define/workflow-screens?for={tid}"))[tid]


def test_each_name_offers_its_screen_and_a_new_one_into_standard(hub):
    yard_of(hub)
    got = asked(hub)
    assert got["names"] == ["create"] and got["edit"] == {"create": "/define/screens/berth-create/edit?for=Berth"}
    assert got["new"] == "/define/screens/new?for=Berth&in=" + urllib.parse.quote(STANDARD, safe="")
    assert got["own"] == {} and got["hidden"] is False


def test_a_space_with_its_own_screen_is_named(hub):
    specs.lending(hub)
    yard_of(hub)
    other = {**FORM, "id": "berth-short", "title": "Short"}
    put(hub, "screen", other)
    ref = approve(hub, draft(hub, SCREENS, name="Shed", screens=[{"type": "Berth", "action": "create", "screen": "berth-short"}]))
    space(hub, "Back shed", screen_specification=ref)
    assert asked(hub)["own"] == {"create": ["Back shed"]}
    app = App(hub, dev=False)
    app._record_closed = lambda me, ref: ref.startswith("Space/")   # a space this person may not read: nothing is said of it
    got = app.workflow_screens(M(hub, "amara"), [{"id": "Berth"}])["Berth"]
    assert got["own"] == {} and got["hidden"] is True


def test_a_new_name_is_offered_once_proposed_and_standard_takes_it_when_approved(hub):
    specs.lending(hub)
    put(hub, "type", KEPT)
    doc = {"id": "berth-sign-off", "title": "Sign off", "for": "Berth", "tab": [{"label": "Main", "fields": ["depth"]}]}
    assert "sign-off" not in asked(hub)["names"]
    code, _, said = saves(hub, who="amara", screen="", **{"for": "Berth", "use": "sign-off", "in": STANDARD,
                                                          "source": json.dumps(doc), "note": "for the way out"})
    assert code == 303, said[:600]
    assert "sign-off" in asked(hub)["names"]   # (waiting for its approval still, and no workflow asks it yet)
    hub.approve(M(hub, "rana"), "screen", "berth-sign-off", 1)
    record = hub.records.read(*STANDARD.split("/"))
    assert {"type": "Berth", "action": "sign-off", "screen": "berth-sign-off"} in record["screens"], record
    assert record["status"] != "in-force"   # Standard's own approval is still asked


def test_a_name_no_screen_was_made_for_is_still_refused_in_a_specification(hub):
    specs.lending(hub)
    yard_of(hub)
    with pytest.raises(Invalid) as no:
        draft(hub, SCREENS, name="Shed", screens=[{"type": "Berth", "action": "sign-off", "screen": "berth-create"}])
    assert "sign-off" in " ".join(no.value.problems), no.value.problems


def test_an_agent_is_told_the_names_and_given_nothing_to_press(hub):
    yard_of(hub)
    agent = next(m for m in hub.members("agent"))
    got = App(hub, dev=False).workflow_screens(agent, [{"id": "Berth"}])["Berth"]
    assert got["names"] == ["create"] and "new" not in got and "edit" not in got


FLOW = {"id": "berth-flow", "title": "Berth flow", "record": "Berth", "start": {"to": "open"}, "state": [{"id": "open", "label": "Open"}, {"id": "shut", "label": "Shut", "terminal": True}],
        "edge": [{"id": "way-1", "from": "open", "to": "shut", "label": "Finish"}]}
NEW = {"id": "berth-finish", "title": "Finish", "for": "Berth", "tab": [{"label": "Main", "fields": ["depth"]}]}
BOX = "#wf-panel, dialog[open]"


@pytest.mark.integration
def test_the_editor_keeps_what_isnt_saved_and_offers_a_name_made_meanwhile(hub):
    from test_workflow_editor_in_browser import MODEL, editing, pick
    specs.lending(hub)
    yard_of(hub)
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))["version"]
    hub.approve_workflow(M(hub, "amara"), FLOW["id"], version)
    with editing(hub, "/workflows/berth-flow/edit", who="amara") as page:
        page.click(pick("edge:way-1"))
        page.until("document.querySelector('dialog[open] .wf-screen-acts a')")
        said = page.run("document.querySelector('dialog[open] .wf-screen-acts').textContent")
        assert "\u201cfinish\u201d" in said and not said.startswith("Edit"), said
        assert page.run("document.querySelector('dialog[open] .wf-screen-acts a').target") == "_blank"
        # something typed and not yet Done; meanwhile a screen is proposed in the other tab, and this window is come back to
        page.run("(() => { const i = document.querySelector('dialog[open] [data-k=label] input'); i.value = 'Finish up'; "
                 "i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        code, _, answer = saves(hub, who="amara", screen="", **{"for": "Berth", "use": "finish", "in": STANDARD,
                                                               "source": json.dumps(NEW), "note": "for the way out"})
        assert code == 303, answer[:600]
        page.run("window.dispatchEvent(new Event('focus'))")
        page.until("document.querySelector('dialog[open] select[data-screens] option[value=finish]')")
        assert page.run("document.querySelector('dialog[open] [data-k=label] input').value") == "Finish up"
        page.run("(() => { const s = document.querySelector('dialog[open] select[data-screens]'); s.value = 'finish'; "
                 "s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        assert "\u201cfinish\u201d" in page.run("document.querySelector('dialog[open] .wf-screen-acts').textContent")
        done = "[...document.querySelectorAll('dialog[open] button')].find((b) => b.textContent === 'Done').click()"
        page.run(done)
        edge = lambda: next(x for x in json.loads(page.run(MODEL))["edge"] if x["id"] == "way-1")
        assert (edge()["label"], edge()["screen"]) == ("Finish up", "finish")
        page.run("document.querySelector('#wf-undo, [aria-keyshortcuts^=\"Control+Z\"]').click()")
        assert (edge()["label"], edge().get("screen")) == ("Finish", None)


def reach(page, selector):
    """Tab until the focus is on ``selector``: the keyboard alone gets there."""
    for _ in range(600):
        page.key("Tab")
        if page.run(f"!!document.activeElement && document.activeElement.matches({json.dumps(selector)})"):
            return
    pytest.fail(f"Tab never reaches {selector}")


CANVAS = "!!document.querySelector('#dz-status') && !!document.querySelector('.dz-palette [data-kind]')"


@pytest.mark.integration
def test_the_keyboard_alone_gets_to_the_canvas_from_every_page_that_leads_there(hub):
    from test_workflow_editor_in_browser import editing, pick
    specs.lending(hub)
    yard_of(hub)
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))["version"]
    hub.approve_workflow(M(hub, "amara"), FLOW["id"], version)
    edit, new = 'a[href^="/define/screens/berth-create/edit"]', 'a[href^="/define/screens/new?"]'
    ways = [("/records/ScreenDefinition", 'a[href="/define/screens/new"]', "/define/screens/new"),
            ("/define/screens/berth-create", edit, "/define/screens/berth-create/edit"),
            ("/define/types/Berth", edit, "/define/screens/berth-create/edit"),
            ("/define/types/Berth", 'a[href*="use=create"]', "/define/screens/new"),
            ("/define/types/Berth", 'a.btn[href="/define/screens/new?for=Berth"]', "/define/screens/new"),
            (f"/records/{STANDARD}", edit, "/define/screens/berth-create/edit"),
            (f"/records/{STANDARD}", 'a[href*="for=Berth&use=create"]', "/define/screens/new")]
    with editing(hub, "/workflows/berth-flow/edit", who="amara") as page:
        origin = page.run("location.origin")
        page.run("document.querySelector('[data-pick=\"edge:way-1\"]').focus()")
        page.key("Enter")
        page.until("document.querySelector('dialog[open] .wf-screen-acts a')")
        reach(page, ".wf-screen-acts a")
        href = page.run("document.activeElement.getAttribute('href')")
        assert href.startswith("/define/screens/new?for=Berth&in=") and href.endswith("&use=finish"), href
        for at, link, there in [*ways, (None, None, "/define/screens/new")]:
            if at is None:   # where the editor's link leads
                page.call("Page.navigate", url=origin + href)
            else:
                page.call("Page.navigate", url=origin + at)
                page.until(f"location.pathname === {json.dumps(at)} && document.readyState === 'complete' && !!document.querySelector({json.dumps(link)})")
                reach(page, link)
                page.key("Enter")
            page.until(f"location.pathname === {json.dumps(there)} && document.readyState === 'complete'")
        page.until(CANVAS)
        reach(page, ".dz-palette [data-kind]")


def working(screen) -> dict:
    """``FLOW`` with a piece of work in its first state that asks ``screen``."""
    work = {"id": "do-it", "title": "Sound it", "kind": "task", "fields": [{"name": "done", "type": "boolean", "label": "Done"}], "screen": screen}
    return {**FLOW, "state": [{**FLOW["state"][0], "work": [work]}, FLOW["state"][1]]}


@pytest.mark.integration
@pytest.mark.parametrize("screen", ["create", [{"when": "record.depth > 8", "screen": "create"}, {"screen": ""}]], ids=["one", "by-condition"])
def test_a_piece_of_work_and_each_row_of_a_choice_by_condition_have_the_two_buttons(hub, screen):
    from test_workflow_editor_in_browser import editing, pick
    specs.lending(hub)
    yard_of(hub)
    flow = working(screen if screen == "create" else [screen[0], {"screen": "create"}])
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(flow))["version"]
    hub.approve_workflow(M(hub, "amara"), flow["id"], version)
    rows = "[...document.querySelectorAll('dialog[open] .wf-screen-acts')].map((n) => [...n.querySelectorAll('a')].map((a) => a.getAttribute('href')))"
    with editing(hub, "/workflows/berth-flow/edit", who="amara") as page:
        page.click(pick("work:open:do-it"))
        page.until("document.querySelector('dialog[open] .wf-screen-acts a')")
        got = page.run(rows)
        assert len(got) == (1 if screen == "create" else 2), got
        for edit, new in got:
            assert edit == "/define/screens/berth-create/edit?for=Berth" and new.endswith("&use=create"), got
        if screen != "create":   # a row whose screen is taken back offers a new one alone, under a name after the work
            page.run("(() => { const s = [...document.querySelectorAll('dialog[open] select[data-screens]')].pop(); s.value = ''; "
                     "s.dispatchEvent(new Event('change', {bubbles: true})); })()")
            first, last = page.run(rows)
            assert len(first) == 2 and len(last) == 1 and last[0].endswith("&use=sound-it"), (first, last)
