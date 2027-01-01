"""What the workflow editor lets a person pick instead of typing (#792): who a notice tells, a person or a record for a
field, the fields to increase and add to. Each writes the JSON that was typed before; what a picker does not know is kept
as it is and shown as text.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import copy
import json

import pytest

from conftest import M, tree_org
from gates_yard import a_task, a_yard, job_flow
from nova.web.server import App
from nova.web.workflow_editor import editor_text
from test_gates_asked import a_job
from test_workflow_editor_in_browser import READY, editing, model
from test_workflow_popup_in_browser import PRIMARY, organization_action, press, shut, write

pytestmark = pytest.mark.integration   # a browser

DRAWN = "document.querySelector('#wf-status .loz')"   # some hold what a proposal would refuse, so that it is seen to be kept

# what no picker offers: a template inside words, names nothing has, a mixed list
ODD_TO = ["role:yard-lead", "bo", "role:gone-long-ago", "{{record.owner}}", "crew of {{record.what}}"]
ODD_SET = {"keeper": "{{record.owner}}", "holder": {"reference": "Holder/no-such"}, "paint": "red", "no_such_field": "{{run.today}}"}


def automation(aid, title, action, params):
    return {"id": aid, "title": title, "action": action, "params": params}


def flow(*do, **over):
    doc = job_flow(**over)
    next(e for e in doc["edge"] if e["id"] == "finish")["do"] = list(do)
    return doc


def awkward():
    return flow(automation("tell", "Tell", "notice.send", {"to": ODD_TO, "text": "Done"}),
                automation("tell-one", "Tell one", "notice.send", {"to": "member:mel", "text": "Done"}),
                automation("keep", "Keep", "record.update", {"set": ODD_SET, "increment": {"hours": 2, "gone": "{{record.hours}}"}}),
                automation("count", "Count", "record.update", {"increment": ["hours"], "decrement": {"hours": 1.5},
                                                              "append": {"helpers": "bo", "odd": "{{run.today}}"}}))


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "pick", monkeypatch, key="pick-workflow")


def opened(monkeypatch, yard, doc, who="una"):
    monkeypatch.setattr(App, "_new_workflow", lambda app, me: json.dumps(doc))
    return editing(yard, who=who)


def do(written, aid):
    return next(a for e in written["edge"] for a in e.get("do") or [] if a["id"] == aid)["params"]


def sent(page):
    return json.loads(editor_text(model(page)))


def open_automation(page, aid):
    page.run(f"document.querySelector('#wf-canvas [data-pick=\"do:finish:{aid}\"]').focus()")
    page.key("Enter")
    page.until("document.querySelector('dialog.sp[open] [data-action-form]')")


def leave(page):
    page.click(PRIMARY)
    page.run("document.querySelector('dialog.sp[open] [data-primary]')?.click()")
    shut(page)


def choose(page, selector, value):
    page.run(f"(() => {{ const s = document.querySelector({json.dumps(selector)}); s.value = {json.dumps(value)}; "
             "s.dispatchEvent(new Event('change', { bubbles: true })); })()")


def param(name):
    return f"dialog.sp [data-param={name}]"


def chips(page, name="to"):
    return page.run(f"[...document.querySelectorAll('{param(name)} .pick-chips .chip > span:first-child')].map((n) => n.textContent)")


def add_told(page, words):
    page.click(f"{param('to')} .pick-in input")
    page.type(words)
    page.until("document.querySelector('.link-menu li[role=option] b')")
    page.key("Enter")


def test_a_definition_opened_and_saved_after_another_change_is_the_same(yard, monkeypatch):
    doc = awkward()
    want = json.loads(editor_text(copy.deepcopy(doc)))
    with opened(monkeypatch, yard, doc) as page:
        page.until(DRAWN)
        for aid in ("tell", "tell-one", "keep", "count"):
            open_automation(page, aid)
            write(page, "dialog.sp input.sp-name", "Again " + aid)   # something else of the same form is changed, and kept
            leave(page)
        page.run("document.querySelector('#wf-canvas [data-pick=\"state:working\"]').focus()")
        page.key("Enter")
        write(page, "dialog.sp input.sp-name", "Under way")
        leave(page)
        got = sent(page)
    next(s for s in want["state"] if s["id"] == "working")["label"] = "Under way"
    for a in next(e for e in want["edge"] if e["id"] == "finish")["do"]:
        a["title"] = "Again " + a["id"]
    assert got == want


def test_who_is_told_is_picked_and_what_the_picker_does_not_know_is_kept_as_text(yard, monkeypatch):
    with opened(monkeypatch, yard, awkward()) as page:
        page.until(DRAWN)
        open_automation(page, "tell")
        assert chips(page) == ["Everyone in Yard lead", "Bo Zwicker", "role:gone-long-ago", "{{record.owner}}", "crew of {{record.what}}"]
        assert not page.run(f"!!document.querySelector('{param('to')} textarea')")
        add_told(page, "Finn Corkum")
        add_told(page, "Everyone in Shipwright")
        page.click(f"{param('to')} [aria-label='Take off Bo Zwicker']")
        offered = page.run("(() => { document.querySelector('dialog.sp [data-param=to] .pick-in input').click(); "
                           "return new Promise((go) => setTimeout(() => go([...document.querySelectorAll("
                           "'.link-menu li[role=option] b')].map((n) => n.textContent)), 100)); })()")
        assert "Estimating agent" not in offered and "Berth holders' portal" not in offered and "Una Falk" in offered
        page.key("Escape")
        leave(page)
        open_automation(page, "tell-one")
        assert chips(page) == ["Mel Tanner"]
        page.click(f"{param('to')} [aria-label='Take off Mel Tanner']")
        add_told(page, "whoever started")
        leave(page)
        got = sent(page)
    assert do(got, "tell")["to"] == ["role:yard-lead", "role:gone-long-ago", "{{record.owner}}", "crew of {{record.what}}",
                                     "member:finn", "role:shipwright"]
    assert do(got, "tell-one")["to"] == "{{run.started_by}}"   # one stays text, not a list


def value(field):
    return f"dialog.sp [data-param=set] [aria-label='value of {field}']"


def test_a_person_and_a_record_are_picked_for_a_field_that_is_set(yard, monkeypatch):
    ref = a_job(yard)
    holder = yard.records.read(*ref.split("/"))["holder"]["reference"]
    doc = flow(automation("keep", "Keep", "record.update", {"set": {"keeper": "", "holder": holder}}))
    with opened(monkeypatch, yard, doc) as page:
        page.until(DRAWN)
        open_automation(page, "keep")
        shown = page.run("document.querySelector('dialog.sp [data-param=set] .picker input')?.value")
        page.until("document.querySelector('dialog.sp [data-param=set] .picker input').value.includes('Ida Rafuse')")
        assert shown != "" and page.run(f"document.querySelector({json.dumps(value('keeper'))}).tagName") == "SELECT"
        choose(page, value("keeper"), "bo")
        leave(page)
        assert do(sent(page), "keep")["set"] == {"keeper": "bo", "holder": holder}
        open_automation(page, "keep")
        choose(page, "dialog.sp [data-param=set] [aria-label='value of keeper']", "")
        page.run("(() => { const s = document.querySelectorAll('dialog.sp [data-param=set] select.run-ref')[0]; "
                 "s.value = 'ask-for.by'; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        page.until(f"document.querySelector({json.dumps(value('keeper'))}).value === '{{{{ask-for.by}}}}'")
        assert page.run(f"document.querySelector({json.dumps(value('keeper'))}).selectedOptions[0].textContent") == "Ask-for: who did it"
        leave(page)
        assert do(sent(page), "keep")["set"]["keeper"] == "{{ask-for.by}}"


def test_the_fields_to_increase_and_to_add_to_are_picked_from_the_types(yard, monkeypatch):
    doc = flow(automation("keep", "Keep", "record.update", {"decrement": {"hours": 1}, "append": {"helpers": ""}}))
    with opened(monkeypatch, yard, doc) as page:
        page.until(DRAWN)
        open_automation(page, "keep")
        inc = param("increment")
        press(page, "Add a field", within=inc)
        assert page.run(f"[...document.querySelector(\"{inc} [aria-label='field to increase']\").options].map((o) => o.value)") == ["hours"]
        assert page.run("[...document.querySelector('dialog.sp [data-param=decrement] select[aria-label=name]').options]"
                        ".map((o) => o.value)") == ["hours"]
        assert page.run("[...document.querySelector('dialog.sp [data-param=append] select[aria-label=name]').options]"
                        ".map((o) => o.value)") == ["helpers", "parts"]
        choose(page, "dialog.sp [data-param=append] [aria-label='value of helpers']", "mel")
        leave(page)
        assert do(sent(page), "keep") == {"decrement": {"hours": 1}, "append": {"helpers": "mel"}, "increment": ["hours"]}
        open_automation(page, "keep")
        write(page, f"{inc} [aria-label='amount for hours']", "2.5")
        leave(page)
        assert do(sent(page), "keep")["increment"] == {"hours": 2.5}
        yard.check_workflow(json.dumps(sent(page)))
        open_automation(page, "keep")
        page.click(f"{inc} [aria-label='Remove hours']")
        leave(page)
        assert "increment" not in do(sent(page), "keep")


def test_a_record_already_named_is_told_only_to_who_may_open_it(yard, monkeypatch):
    ref = a_job(yard)
    holder = yard.records.read(*ref.split("/"))["holder"]["reference"]
    app = App(yard)
    req = lambda who, held: app.api_choices({"me": M(yard, who), "query": {"held": held}})["held"]   # noqa: E731
    assert "Ida Rafuse" in req("una", holder)["words"]
    assert req("una", "Holder/nobody") == {"target": "Holder/nobody", "state": "gone"}
    real = yard.may_read
    monkeypatch.setattr(yard, "may_read", lambda m, t, *a, **k: m["id"] != "bo" and real(m, t, *a, **k))
    assert req("bo", holder) == {"target": holder, "state": "closed"}


ASKED = "dialog.sp [data-k=fields_from] select"


def sent_now(page):   # the work as the popup's draft has it
    return sent(page)["state"][0]["work"][0]


def test_the_form_a_task_asks_is_picked_from_what_the_run_holds_by_then(hub, monkeypatch):
    tree_org(hub)
    organization_action(hub, "show-form", "Show a form")
    reading = lambda aid, title: {"id": aid, "title": title, "action": "dms.template-fields", "params": {"template": "{{run.record}}"}}  # noqa: E731
    doc = {"id": "my-workflow", "title": "My workflow", "record": "Customer",
           "start": {"to": "asked", "do": [reading("read", "Read it")]},
           "state": [{"id": "asked", "label": "Asked", "work": [
               a_task("look", context=["action:own.show-form"], fields_from="gone.form")]},
               {"id": "done", "label": "Done", "terminal": True}],
           "edge": [{"id": "finish", "label": "Finish", "from": "asked", "to": "done",
                     "do": [reading("late", "Read it late")]}]}
    with opened(monkeypatch, hub, doc, who="rana") as page:
        page.until(DRAWN)
        page.run("document.querySelector('#wf-canvas [data-pick=\"work:asked:look\"]').focus()")
        page.key("Enter")
        page.until(f"document.querySelector('{ASKED}')")
        offered = page.run(f"[...document.querySelector('{ASKED}').options].map((o) => o.value)")
        assert offered == ["", "read.form", "action:own.show-form.form", "gone.form"]   # not what runs afterwards
        assert page.run(f"document.querySelector('{ASKED}').value") == "gone.form"
        write(page, "dialog.sp input.sp-name", "Look it over")
        leave(page)
        assert sent(page)["state"][0]["work"][0]["fields_from"] == "gone.form"
        page.run("document.querySelector('#wf-canvas [data-pick=\"work:asked:look\"]').focus()")
        page.key("Enter")
        page.until(f"document.querySelector('{ASKED}')")
        for picked in offered[1:-1]:
            choose(page, ASKED, picked)
            assert sent_now(page)["fields_from"] == picked
            hub.check_workflow(json.dumps({**doc, "state": [
                {**doc["state"][0], "work": [{**doc["state"][0]["work"][0], "fields_from": picked}]}, doc["state"][1]]}))
        choose(page, ASKED, "")
        leave(page)
        assert "fields_from" not in sent(page)["state"][0]["work"][0]


def test_a_task_of_an_agent_with_nothing_to_fill_in_says_that_taking_the_way_is_its_answer(yard, monkeypatch):
    from test_agent_takes_the_way import SKILL
    said = {k: v for k, v in SKILL.items() if k != "check"}
    yard.approve(M(yard, "finn"), "skill", "job-estimate", yard.propose("skill", M(yard, "una"), json.dumps(said))["version"])
    doc = flow()
    doc["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "skill": "job-estimate"}]
    doc["edge"] = [e for e in doc["edge"] if e["id"] != "drop"]
    with opened(monkeypatch, yard, doc) as page:
        page.until(READY)
        page.run("document.querySelector('#wf-canvas [data-pick=\"work:working:work\"]').focus()")
        page.key("Enter")
        page.until("document.querySelector('dialog.sp[open] .ed-fields')")
        assert "taking the way out is its whole answer" in page.run("document.querySelector('dialog.sp[open]').textContent")
