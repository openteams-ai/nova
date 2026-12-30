"""A workflow that a record's event should start and that does not start on it: the record is written all the same, the track
says what was wrong, and the organization's escalation group gets one urgent notice, as for an event from outside that no
workflow took."""
import json

import pytest
from conftest import M, notices_told
from test_own_action_withheld import get, post
from test_own_actions import in_force
from test_start_form_withheld import NEEDS, with_fault

from nova.hub import Invalid
from nova.visibility import Viewer

OPEN = {"$in": ["open", "claimed"]}


def listening(event="record.created:Customer", wid="greet-new", title="Greet the new", fields=None, **more):
    """A workflow that starts on a record's event, whose start form must have two things a customer may leave blank (a field
    no customer has at all is refused by the check: ``tests/test_event_start_form.py``)."""
    return json.dumps({
        "id": wid, "title": title, "record": event.partition(":")[2], "trigger": {"event": event},
        "input": fields or [{"name": "gender", "label": "Why we greet", "type": "text", "required": True},
                            {"name": "contact", "label": "How we greet", "type": "text", "required": True}],
        "start": {"to": "greeting"},
        "state": [{"id": "greeting", "work": [{"id": "greet", "title": "Greet", "kind": "task",
                                               "fields": [{"name": "said", "type": "text"}]}]}, {"id": "done", "terminal": True}],
        "edge": [{"id": "greeted", "from": "greeting", "to": "done"}], **more})


def a_customer(hub):
    body = {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1980-02-03"}
    return f"Customer/{hub.create_record(M(hub, 'jo'), 'Customer', body)['id']}"


def failed(hub, ref):
    return hub.db.events.find({"action": "trigger.failed", "subject": ref})


def told(hub, ref, status=OPEN):
    return notices_told(hub, {"kind": "notice", "output.about": ref, "status": status}, sort="n")


@pytest.fixture
def greeting(hub):
    in_force(hub, listening())
    return hub


def test_a_workflow_that_cannot_start_on_a_new_record_is_told_to_the_escalation_group(greeting):
    hub = greeting
    ref = a_customer(hub)
    assert hub.records.read(*ref.split("/", 1))                                    # the record is written all the same
    assert not hub.db.runs.find({"workflow_id": "greet-new"})
    (ev,) = failed(hub, ref)
    assert ev["data"]["workflow"] == "greet-new" and ev["data"]["event"] == "record.created:Customer"
    assert ev["data"]["error"] == "the start form has problems"
    assert ev["data"]["problems"] == ["Why we greet is required", "How we greet is required"]
    (notice,) = told(hub, ref)
    assert notice["role"] == hub.organization["escalation_role"] and notice["priority"] == "urgent"
    said = notice["title"]
    assert "“Greet the new” did not start" in said and f"the customer {hub.key_of(ref)} was made" in said
    assert "2 problems" in said and "Why we greet" not in said                     # which ones: on the track
    run = hub.db.runs.get(notice["run_id"])
    assert run["status"] == "completed" and run["record"] == ref and run["root_event"] == ev["seq"]
    assert hub.verify()["ok"]


def test_the_notice_can_be_opened_and_read(greeting):
    hub = greeting
    (notice,) = told(hub, a_customer(hub))
    assert "did not start" in get(hub, "rana", f"/items/{notice['id']}")
    hub.engine.acknowledge(M(hub, "rana"), notice["id"])
    assert hub.db.items.get(notice["id"])["status"] == "done"


def test_one_notice_for_a_workflow_and_a_record_while_it_is_open(hub):
    in_force(hub, listening("record.updated:Customer"))
    in_force(hub, listening("record.updated:Customer", wid="thank", title="Thank them"))
    ref, other = a_customer(hub), a_customer(hub)
    change = lambda r, year: hub.update_record(M(hub, "jo"), r, {"birthDate": f"{year}-02-03"})  # noqa: E731
    for year in (1981, 1982, 1983):
        change(ref, year)
    assert len(failed(hub, ref)) == 6                                              # the track has each of them
    first = told(hub, ref)
    assert sorted(n["title"].split("”")[0] for n in first) == ["Urgent: “Greet the new", "Urgent: “Thank them"]
    change(other, 1981)
    assert len(told(hub, other)) == 2 and len(told(hub, ref)) == 2                 # another record has its own
    greet = next(n for n in first if "Greet" in n["title"])
    hub.engine.acknowledge(M(hub, "rana"), greet["id"])
    change(ref, 1984)                                                              # read, and it fails again: told again
    again = told(hub, ref)
    assert len(again) == 2 and greet["id"] not in {n["id"] for n in again}


def test_what_was_wrong_is_told_only_to_who_may_read_what_it_quotes(hub):
    """The start form's words quote the record's value (what was at fault is no number): the notice does not, and on the
    track they are for those who read the field's scheme."""
    in_force(hub, listening("record.updated:Visit", fields=[{"name": "fault", "type": "number"}]))
    ref = with_fault(hub, "arrived")
    post(hub, "jo", f"/records/{ref}/move", {"to": "triaged"})
    (ev,) = failed(hub, ref)
    (problem,) = ev["data"]["problems"]
    assert problem.startswith("Fault: ") and "condition" in problem                # the value, as far as it is quoted
    (jo,), (amara,) = (Viewer(hub, M(hub, who)).events([ev]) for who in ("jo", "amara"))
    assert "problems" not in jo["data"] and jo["data"]["hidden"] == NEEDS
    assert jo["data"]["workflow"] == "greet-new" and jo["data"]["error"] == "the start form has problems"
    assert amara["data"]["problems"] == [problem] and "hidden" not in amara["data"]
    (notice,) = told(hub, ref)
    assert "moved (1 problem;" in notice["title"] and "condition" not in json.dumps(notice, default=str)
    in_force(hub, listening("record.updated:Visit", title="Greet as before", fields=[{"name": "why", "type": "text"}]))
    (jo,) = Viewer(hub, M(hub, "jo")).events([ev])                                 # the version that failed is the one asked
    assert "problems" not in jo["data"]


def test_a_failure_to_tell_of_it_leaves_the_record_written(greeting, monkeypatch):
    hub = greeting

    def broken(*_a, **_k):
        raise RuntimeError("nobody can be told")
    monkeypatch.setattr(hub.engine, "alert", broken)
    ref = a_customer(hub)
    assert hub.records.read(*ref.split("/", 1)) and len(failed(hub, ref)) == 1 and not told(hub, ref)
    assert not hub.db.runs.find({"workflow_id": "event-not-taken", "record": ref})   # and nothing half made


def test_a_type_s_own_workflow_that_walks_the_record_already_is_no_failure_to_tell_of(greeting, monkeypatch):
    hub = greeting
    ref = a_customer(hub)
    (notice,) = told(hub, ref)
    hub.engine.acknowledge(M(hub, "rana"), notice["id"])
    w = next(w for w in hub.workflows() if w["workflow"].id == "greet-new")
    rt = hub.record_type("Customer")
    monkeypatch.setattr(rt, "workflow", {"id": "greet-new"})
    hub.engine.start(M(hub, "rana"), "greet-new", record=ref, inputs={"gender": "x", "contact": "y"}, via_automation=True)
    hub.engine._trigger_failed(w, rt, ref, "updated", Invalid("already under way"), None)
    assert len(failed(hub, ref)) == 2 and "problems" not in failed(hub, ref)[-1]["data"] and not told(hub, ref)
