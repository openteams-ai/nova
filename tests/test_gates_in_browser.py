"""Gates in the workflow editor (#603), in headless Chrome against the running app, driven by the browser's own mouse and keys: a gate
is picked from the library, set and said in words; two ways out are given to two people with nothing typed but why; a gate of the
organization's own is written in its form, approved and used; and what a piece of work said in the older words is said as gates.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json

import pytest
from conftest import M
from gates_yard import a_task, a_yard, job_flow
from test_gates_asked import a_job, do, stored, the_item, use
from test_pick_box import opened, rows
from test_workflow_editor_in_browser import FOCUS, READY, Driven, done, editing, go, model, pick

pytestmark = pytest.mark.integration   # a browser

BOX = "#wf-panel [data-k~=gates]"
ADD = BOX + " > .sp-gate-add > .pick"
EDIT = "/workflows/yard-job/edit"


def the_yard(doc):
    doc["groups"].append({"id": "director", "name": "Director", "description": "Answers for the yard."})
    doc["access"]["schemes"]["yardwork"]["move"].append("director")


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "browser", monkeypatch, key="gates-browser", edit=the_yard,
                  members=[{"id": "ada", "name": "Ada Boutilier", "groups": ["director"]}])


def take(page: Driven, *words, box=ADD):
    """Picks by clicking alone: the box, then the row that starts with each of ``words`` in turn."""
    page.click(f"{box} input[role=combobox]")
    for w in words:
        page.until(f"[...document.querySelectorAll({json.dumps(box + ' [role=option]')})].some((r) => r.querySelector('b').textContent.startsWith({json.dumps(w)}))")
        at = page.run(f"[...document.querySelectorAll({json.dumps(box + ' [role=option]')})].findIndex((r) => r.querySelector('b').textContent.startsWith({json.dumps(w)}))")
        page.run(f"[...document.querySelectorAll({json.dumps(box + ' [role=option]')})][{at}].setAttribute('data-here', '1')")
        page.click(f"{box} [role=option][data-here]")


def said(page):
    return page.run(f"[...document.querySelectorAll({json.dumps(BOX + ' > .ed-gates > li > details > summary')})].map((n) => n.textContent)")


def gates_of(page, edge):
    return next(e for e in model(page)["edge"] if e["id"] == edge).get("gates")


def choose(page, label, value, box=BOX):
    """A choice in a list beside ``label``, as picking it there makes it."""
    got = page.run(f"(() => {{ const l = [...document.querySelectorAll({json.dumps(box + ' label')})].find((n) => n.firstChild.textContent === {json.dumps(label)}), "
                   f"s = l.querySelector('select'); s.focus(); s.value = {json.dumps(value)}; s.dispatchEvent(new Event('change', {{ bubbles: true }})); return s.value; }})()")
    assert got == value


def propose(page, why):
    done(page)
    page.until(READY)
    page.click("#wf-propose [name=note]")
    page.type(why)
    page.click("#wf-propose button:not([name])")
    page.until("location.pathname === '/workflows/yard-job'")


# ------------------------------------------------------------------------------------------------ the owner's two examples
def test_one_move_is_for_the_assignee_and_another_for_a_director_by_picking_alone(hub):
    with editing(hub, EDIT, who="una", window=(1600, 900)) as page:   # wide enough for the whole diagram beside the left panel: nothing to pan to
        typed = []
        page.type, keys = (lambda text, had=page.type: (typed.append(text), had(text))[1]), page.key
        page.key = lambda key, modifiers=0: (typed.append(key), keys(key, modifiers))[1]
        go(page, pick("edge:pass"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        assert "Who may take it: whoever may move yard jobs in the space." in page.run(f"document.querySelector('{BOX} [data-access]').textContent")
        take(page, "The person is named in a field", "Only the assignee")
        page.until(f"document.querySelector('{BOX} > .ed-gates')")
        assert said(page) == ["Only the assignee"] and page.run(f"{FOCUS}.textContent") == "Only the assignee"
        go(page, pick("edge:back"))
        page.until(f"!document.querySelector('{BOX} > .ed-gates')")
        take(page, "The person is in a group", "Only the Director group")
        assert said(page) == ["Only the Director group"] and typed == []
        assert gates_of(page, "pass") == [{"gate": "named-in", "fields": ["assignee"]}] and gates_of(page, "back") == [{"gate": "in-group", "groups": ["director"]}]
        go(page, pick("edge:finish"))
        page.until(f"!document.querySelector('{BOX} > .ed-gates')")
        take(page, "Everything under it is finished")
        assert typed == []
        propose(page, "Who moves it on")
    version = hub.versions("yard-job")[0]
    assert version["status"] == "proposed" and version["note"] == "Who moves it on"
    hub.approve_workflow(M(hub, "finn"), "yard-job", version["version"])
    ref = a_job(hub)
    do(hub, "bo", ref)
    hub.records.assign(*ref.split("/"), "bo")   # who has the record: no field of its type
    run = next(iter(hub.db.runs.find({"record": ref, "status": "running"})))
    step, item = hub.workflow("yard-job")[0].step("check"), the_item(hub, ref)
    offered = {who: hub.engine.open_outcomes(run, step, M(hub, who), item) for who in ("bo", "ada", "mel")}
    assert offered == {"bo": ["pass"], "ada": ["back"], "mel": []}   # each is offered only theirs
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_the_page_stays_where_it_is_while_a_change_is_checked(hub):
    """The check is asked half a second after a change and answered when Nova gets to it, while the person goes on: the box they point at then
    is not to move from under the mouse."""
    with editing(hub, EDIT, who="una") as page:
        page.run("(() => { const asks = window.fetch; window.fetch = (at, how) => (String(at).endsWith('/api/workflows/check')"
                 " ? new Promise((go) => { window.answer = go; }).then(() => asks(at, how)) : asks(at, how)); })()")
        go(page, pick("edge:pass"))
        take(page, "The person is named in a field", "Only the assignee")
        page.run("scrollTo(0, document.documentElement.scrollHeight)")   # the foot of the page, where the box and the check's words are
        stands = f"[{json.dumps(ADD)}, '#wf-propose'].map((n) => document.querySelector(n).getBoundingClientRect().top)"
        page.until("window.answer && document.querySelector('#wf-status').textContent.endsWith('Checking…')")
        asked = page.run(stands)
        page.run("window.answer()")
        page.until(READY)
        assert page.run(stands) == asked


# ------------------------------------------------------------------------------------------------------------- setting one
def test_a_gate_is_set_with_controls_that_offer_only_what_goes_with_the_field(hub):
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("edge:pass"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        take(page, "A field has a value")
        page.until(f"document.querySelector('{BOX} .ed-gates details[open] select')")   # it has still to be set: it opens
        page.until("document.querySelector('#wf-status .loz.removed')")
        choose(page, "Field", "paint")
        options = "[...[...document.querySelectorAll('%s label')].find((n) => n.firstChild.textContent === '%s').querySelectorAll('option')].map((o) => o.textContent)"
        assert page.run(options % (BOX, "Is")) == ["choose", "is filled in", "is empty", "is", "is not", "has changed since it came here"]
        choose(page, "Is", "equals")
        assert page.run(options % (BOX, "Value")) == ["choose", "red", "blue"]
        choose(page, "Value", "blue")
        page.until(f"document.querySelector('{BOX} .ed-gates summary').textContent === 'Paint is blue'")
        choose(page, "Is", "filled")   # compared with nothing: no value is asked for
        assert "Value" not in page.run(f"[...document.querySelectorAll('{BOX} .ed-gates label')].map((n) => n.firstChild.textContent)")
        choose(page, "Field", "insured")
        choose(page, "Is", "equals")
        choose(page, "Value", "false")
        assert gates_of(page, "pass") == [{"gate": "field-value", "field": "insured", "is": "equals", "value": False}]
        page.until(f"document.querySelector('{BOX} .ed-gates summary').textContent === 'Insured is no'")
        go(page, pick("edge:pass"))                                        # set in one popup, taken off in another: two steps
        page.click(f"{BOX} .ed-gates > li > button")
        page.until(f"!document.querySelector('{BOX} .ed-gates')")
        assert gates_of(page, "pass") is None
        go(page, "[data-undo]")
        page.click(pick("edge:pass"))
        page.until(f"document.querySelector('{BOX} .ed-gates')")
        assert said(page) == ["Insured is no"]


def test_a_person_reached_through_the_record_is_offered_where_a_gate_takes_one(hub):
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("edge:pass"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        take(page, "The person is named in a field", "Only the reporter's manager")
        assert said(page) == ["Only the reporter's manager"]
        take(page, "The person did not do earlier work on it")
        page.until(f"document.querySelectorAll('{BOX} .ed-gates > li').length === 2")
        assert gates_of(page, "pass")[0] == {"gate": "named-in", "fields": ["reporter.manager"]}
        offers = lambda label: page.run(f"[...[...document.querySelectorAll('{BOX} .ed-gates label')].find((n) => n.firstChild.textContent === '{label}')"  # noqa: E731
                                        ".querySelectorAll('.checks label')].map((n) => n.textContent)")
        assert offers("Fields") == ["Keeper", "Helpers", "Assignee", "Reporter", "Assignee's manager", "Reporter's manager"]
        assert offers("Is not named in") == ["Keeper", "Helpers"]   # this one reads the record's own fields


def test_any_one_of_several_holds_gates_of_its_own(hub):
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("edge:pass"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        page.click(f"{BOX} > .sp-gate-add > button")
        inner = BOX + " .ed-gates details > .sp-gate-add > .pick"
        take(page, "The person is named in a field", "Only the assignee", box=inner)
        take(page, "The person is in a group", "Only the Director group", box=inner)
        assert gates_of(page, "pass") == [{"any": [{"gate": "named-in", "fields": ["assignee"]}, {"gate": "in-group", "groups": ["director"]}]}]
        page.until(f"document.querySelector('{BOX} .ed-gates summary').textContent === 'Any one of these: Only the assignee; Only the Director group'")


def test_a_problem_opens_the_gate_it_is_about(hub):
    use(hub, job_flow([{"gate": "a-person"}, {"gate": "in-group", "groups": ["yard-lead"]}]))
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("edge:pass"))
        page.until(f"document.querySelectorAll('{BOX} .ed-gates > li').length === 2")
        page.click(f"{BOX} [data-gate=in-group] summary")
        page.click(f"{BOX} [data-gate=in-group] .checks input:checked")
        page.until("document.querySelector('#wf-status .ed-go')")
        page.click(f"{BOX} [data-gate=in-group] summary")   # closed again
        page.until(f"!document.querySelector('{BOX} [data-gate=in-group] details').open")
        go(page, pick("edge:back"))
        page.until(f"!document.querySelector('{BOX} .ed-gates')")
        done(page)
        page.click("#wf-status .ed-go")
        page.until(f"document.querySelector('{BOX} [data-gate=in-group] details').open")
        assert page.run(f"{FOCUS}.closest('[data-gate]').dataset.gate") == "in-group"


def test_a_way_out_nova_takes_is_offered_gates_about_the_record_only(hub):
    flow = job_flow()
    flow["state"][2]["work"] = [{"id": "work", "title": "Wait a day", "kind": "wait", "for": "1d"}]
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    with editing(hub, EDIT, who="una") as page:
        page.run(f"document.querySelector({json.dumps(pick('edge:finish'))}).focus()")   # by the keyboard: its label is out of the canvas's sight
        page.key("Enter")
        page.until(f"document.querySelector({json.dumps(ADD)})")
        assert "Nova takes it by itself" in page.run(f"document.querySelector('{BOX} [data-access]').textContent")
        page.click(f"{ADD} input[role=combobox]")
        page.until(f"document.querySelector({json.dumps(ADD + ' [role=option]')})")
        titles = rows(page, ADD)
        assert "A field has a value" in titles and "The person is in a group" not in titles
        assert "What it is under is in a state" not in titles and len(titles) >= 4   # (a job is under nothing that goes through states)


# ------------------------------------------------------------------------------------------- who may take a piece of work
def test_the_older_words_for_who_may_take_work_are_shown_as_gates_and_written_so_once_changed(hub):
    flow = job_flow()
    flow["state"][2]["work"] = [a_task("work", persons_only=True, not_by=["check", "run"])]
    use(hub, flow)
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("work:working:work"))
        page.until(f"document.querySelector('{BOX} .ed-gates')")
        assert said(page) == ["Only a person, never an agent", "Nobody who did “Check it” or started this"]
        work = lambda: model(page)["state"][2]["work"][0]  # noqa: E731
        page.click(f"{ADD} input[role=combobox]")
        page.type("person")   # looking for one changes nothing
        page.key("Escape")
        assert page.run(f"!document.querySelector('{BOX} > .sp-gate-add > button')")   # work lists gates that all hold
        assert work()["persons_only"] is True and work()["not_by"] == ["check", "run"] and "gates" not in work()
        page.click(f"{BOX} [data-gate=a-person] > button")
        page.until(f"document.querySelectorAll('{BOX} .ed-gates > li').length === 1")
        assert work()["gates"] == [{"gate": "not-earlier", "work": ["check"], "started": True}] and "persons_only" not in work() and "not_by" not in work()
        page.click(f"{ADD} input[role=combobox]")
        page.until(f"document.querySelector({json.dumps(ADD + ' [role=option]')})")
        assert rows(page, ADD) == ["A person makes it, not an agent", "The person did not do earlier work on it"]


def test_a_renamed_or_removed_piece_of_work_is_followed_by_the_gates_that_name_it(hub):
    use(hub, job_flow([{"gate": "not-earlier", "work": ["check"]}, {"gate": "been-in", "states": ["checking"]}], on="finish"))
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("state:checking"))
        page.until("document.querySelector('#wf-panel [data-k=id] input')")
        page.run("(() => { const i = document.querySelector('#wf-panel [data-k=id] input'); i.value = 'looking'; i.dispatchEvent(new Event('change', { bubbles: true })); })()")
        assert gates_of(page, "finish")[1] == {"gate": "been-in", "states": ["looking"]}
        go(page, pick("work:looking:check"))
        page.until("document.querySelector('dialog.sp').getAttribute('aria-label').startsWith('Work ')")
        page.run("(() => { const i = document.querySelector('#wf-panel [data-k=id] input'); i.value = 'look'; i.dispatchEvent(new Event('change', { bubbles: true })); })()")
        assert gates_of(page, "finish")[0] == {"gate": "not-earlier", "work": ["look"]}


# -------------------------------------------------------------------------------------------------- a gate of one's own
def test_an_own_gate_is_written_in_its_form_approved_and_picked(hub):
    with opened(hub, "/define/gates/new", who="una", shows='[data-pick-list] + .pick') as page:
        page.click("[name=title]")
        page.type("It is insured")
        take(page, "Yard job", box='[data-pick-list] + .pick')
        page.click("[name=about][value=record]")
        page.click("[name=must]")
        page.type("record.insured")
        page.click("[name=message]")
        page.type("Wait for the papers.")
        page.click("[name=note]")
        page.type("No boat leaves without")
        page.click("form.card button.primary")
        page.until("location.pathname === '/define/gates/it-is-insured'")
    version = hub.definition_versions("gate", "it-is-insured")[0]
    assert version["status"] == "proposed" and json.loads(version["source"])["types"] == ["Job"]
    hub.approve(M(hub, "finn"), "gate", "it-is-insured", version["version"])
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("edge:pass"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        take(page, "It is insured")
        assert gates_of(page, "pass") == [{"gate": "it-is-insured"}] and said(page) == ["It is insured"]
        propose(page, "Papers first")
    hub.approve_workflow(M(hub, "finn"), "yard-job", hub.versions("yard-job")[0]["version"])
    ref = a_job(hub)
    do(hub, "bo", ref)
    with pytest.raises(Exception, match="Wait for the papers"):
        do(hub, "bo", ref, "pass")
    hub.update_record(M(hub, "una"), ref, {"insured": True})
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_the_start_is_given_a_gate_beside_how_a_record_enters(hub):
    with editing(hub, EDIT, who="una") as page:
        go(page, pick("start"))
        page.until(f"document.querySelector({json.dumps(ADD)})")
        take(page, "A field has a value")
        page.until(f"document.querySelector('{BOX} > .ed-gates')")
        assert [g["gate"] for g in model(page)["start"]["gates"]] == ["field-value"]
