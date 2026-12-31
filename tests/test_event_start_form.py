"""A workflow that starts by itself (on a record's event, or by the clock) asks nobody its start form: a required start
field that such a start cannot give is a problem of the workflow, said where it is written (the editor's live check), proposed
and loaded, and not at every start that fails (#568)."""
import json

import pytest
from conftest import M
from test_exit_takers import a_yard
from test_instead_of import BYLAW, BYLAW_CHANGED, NOTICE_CHANGED, POSTED, problems_of, started, town, with_bylaws, write  # noqa: F401
from test_module_workflows import install
from test_workflow_editor_in_browser import READY, done, editing, model, pick
from test_workflow_problem_places import at, check, placed, start_from

from nova.hub import Invalid
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

WHY = {"name": "why", "label": "Why we look", "type": "text", "required": True}


def asking(*fields, trigger=None, **more):
    """The workflow of a changed notice, with a start form."""
    return {**NOTICE_CHANGED, "id": "notice-asked", "input": list(fields), "trigger": trigger or {"event": "record.updated:Notice"}, **more}


def said(hub, doc) -> list[str]:
    return check(hub, "rana", source=json.dumps(doc))["problems"]


# --------------------------------------------------------------------------------------------------------- what is checked
def test_a_required_start_field_the_record_does_not_hold_is_a_problem_that_names_both(town):  # noqa: F811
    (problem,) = said(town, asking(WHY))
    assert problem.startswith("input why: a start by this event (record.updated:Notice) cannot give 'why': it takes the Notice record's")
    assert placed(check(town, "rana", source=json.dumps(asking(WHY))), "cannot give") == at(field="input")
    with pytest.raises(Invalid) as refused:   # a proposal is refused as the live check says
        town.propose_workflow(M(town, "rana"), json.dumps(asking(WHY)), "x")
    assert refused.value.problems == [problem]


@pytest.mark.parametrize("field", [
    {**WHY, "required": False}, {**WHY, "default": "It changed"}, {**WHY, "name": "text"},
    {"name": "sure", "type": "boolean", "required": True}], ids=["not required", "a default", "the record's own", "a yes or no"])
def test_a_start_field_the_event_can_give_or_need_not_is_accepted_and_the_workflow_starts(town, field):  # noqa: F811
    town.approve_workflow(M(town, "amara"), "notice-asked", town.propose_workflow(M(town, "rana"), json.dumps(asking(field)), "x")["version"])
    rec = town.create_record(M(town, "sam"), "Notice", {"title": "Parking", "text": "As posted.", "keeper": "sam"})
    town.update_record(M(town, "sam"), f"Notice/{rec['id']}", {"text": "As amended."})
    assert "notice-asked" in started(town, f"Notice/{rec['id']}")
    assert not town.db.events.find({"action": "trigger.failed"})


def test_a_type_s_inherited_fields_count_and_one_only_a_kind_of_it_has_does_not(town):  # noqa: F811
    with_bylaws(town)
    on = lambda tid, name: asking({**WHY, "name": name}, trigger={"event": f"record.updated:{tid}"}, record=tid)  # noqa: E731
    assert said(town, on("Bylaw", "text")) == [] and said(town, on("Bylaw", "stage")) == []
    (problem,) = said(town, on("Notice", "stage"))
    assert "cannot give 'stage'" in problem and "the Notice record's" in problem


def test_only_a_start_that_asks_nobody_is_held_to_it(town):  # noqa: F811
    assert said(town, asking(WHY, trigger={"one_open_per": "record"})) == []           # by hand: the form is asked
    assert said(town, asking(WHY, trigger={"event": "notice.posted"})) == []           # what is sent from outside is not known
    (problem,) = said(town, asking(WHY, trigger={"schedule": "daily 07:00", "for_each": "Notice"}))
    assert problem.startswith("input why: a start by this schedule (daily 07:00) cannot give 'why'")
    assert said(town, asking({**WHY, "default": "{{record.text}}"}, trigger={"schedule": "daily 07:00", "for_each": "Notice"})) == []


# ------------------------------------------------------------------------------------------------- where it is loaded from
def test_a_module_that_brings_such_a_workflow_is_refused(town):  # noqa: F811
    write(town.root, "bylaw", [BYLAW], [{**BYLAW_CHANGED, "input": [WHY]}], requires=["notice"])
    assert "a start by this event (record.updated:Bylaw) cannot give 'why'" in problems_of(lambda: install(town, "bylaw"))


def test_an_organization_whose_own_workflow_is_such_a_one_is_not_set_up(tmp_path, monkeypatch):
    def asked(path):
        doc = {"id": "vessel-look", "title": "Look at a vessel", "record": "Vessel", "trigger": {"event": "record.updated:Vessel"},
               "input": [WHY], "start": {"to": "look"}, "state": [
                   {"id": "look", "work": [{"id": "look", "title": "Look", "fields": [{"name": "seen", "type": "text"}]}]}, {"id": "seen", "terminal": True}],
               "edge": [{"id": "done", "from": "look", "to": "seen"}]}
        (path / "workflows" / "vessel-look.json").write_text(json.dumps(doc))
    words = problems_of(lambda: a_yard(tmp_path, monkeypatch, lambda doc: None, asked))
    assert words.startswith("the workflow vessel-look in") and "(record.updated:Vessel) cannot give 'why'" in words


# ----------------------------------------------------------------------------------------------------------- the starter
@pytest.mark.parametrize("trigger", [{"event": "record.created:Customer"}, {"schedule": "daily 07:00"}], ids=["event", "schedule"])
def test_the_starter_can_start_by_itself(hub, trigger):
    doc = {**start_from(hub), "trigger": trigger}
    if "schedule" in trigger:
        trigger["for_each"] = "Customer"
    assert check(hub, "jo", model=doc)["problems"] == []


def test_the_starter_starts_on_a_new_record(hub):
    doc = {**start_from(hub), "trigger": {"event": "record.created:Customer"}}
    hub.approve_workflow(M(hub, "rana"), doc["id"], hub.propose_workflow(M(hub, "jo"), json.dumps(doc), "x")["version"])
    rec = hub.create_record(M(hub, "jo"), "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1980-02-03"})
    assert started(hub, f"Customer/{rec['id']}") == [doc["id"]]


# ------------------------------------------------------------------------------------------------- the editor's event box
EVENT = "#wf-panel [data-k=event] input"
OFFERED = f"[...document.querySelector({json.dumps(EVENT)}).list.options].map((o) => o.value)"


@pytest.mark.integration   # a browser
def test_the_event_box_offers_the_events_of_the_record_it_is_about_and_takes_any_other(hub):
    with editing(hub) as page:
        page.until(READY)
        page.click(pick("start"))
        page.click("#wf-panel [data-key='schedule event:event'] + span")
        page.click(EVENT)
        assert page.run(OFFERED) == [f"record.{k}:Customer" for k in ("created", "updated", "transitioned", "signed")]
        assert page.run(OFFERED.replace("o.value", "o.textContent"))[0] == "a customer is made"
        done(page)
        page.click("[data-settings]")
        page.run("(() => { const s = document.querySelector('#wf-panel [data-k=record] select'); s.focus(); s.value = 'Visit'; "
                 "s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        done(page)
        page.click(pick("start"))
        page.click("#wf-panel [data-key='schedule event:event'] + span")
        page.click(EVENT)                                                          # another type: its own events
        assert page.run(OFFERED)[1] == "record.updated:Visit"
        page.call("Input.insertText", text="order.received")                       # and one from outside is typed as before
        assert model(page)["trigger"]["event"] == "order.received"
