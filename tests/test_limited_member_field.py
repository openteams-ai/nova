"""A field of a person that a permission specification limits is asked about through a person path as one with an access list
of its own is (``nova/person_paths.py``, ``nova/field_lines.py``)."""
import json
import re

import pytest
from conftest import M, say_line
from gates_yard import a_yard, job_flow
from test_gates_asked import a_job, stored, use
from test_person_paths import WATCH, reports_to, step

from nova import field_lines, gates, person_paths
from nova.people import member_type_source
from nova.workflows import DefinitionError

OWN = [{"name": "location", "label": "Location", "type": "choice", "choices": ["pier", "town"]},
       {"name": "salary", "label": "Salary", "type": "number"},
       {"name": "deputy", "label": "Deputy", "type": "member"}]
MEMBER = json.dumps({**json.loads(member_type_source()), "remark": ["The yard's."], "field": OWN})
ONLY = {"view": ["yard-lead"], "change": ["yard-lead"]}
PAINTED = {"event": "record.updated:Job", "where": "record.paint == 'red' and record.what == 'Antifoul the hull'"}
SAID = {**WATCH, "trigger": PAINTED, "start": {"label": "Go", "do": [{"id": "say", "title": "Say", "action": "record.update",
                                                  "params": {"set": {"what": "paid {{record.reporter.salary}}"}}}]}}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    h = a_yard(tmp_path_factory.getbasetemp() / "limited", monkeypatch, key="limited-member", edit=edit)
    out = h.propose("type", M(h, "una"), MEMBER, "")
    h.approve(M(h, "finn"), "type", "Member", out["version"])
    reports_to(h, "mel", "bo")
    return h


def words(value) -> str:
    """``value`` as text without its ids, which hold any digits."""
    return re.sub(r"[0-9a-f]{12,}", "#", json.dumps(value))


def limit(hub, *names):
    say_line(hub, "Member", fields={"Member": {n: ONLY for n in names}})


@pytest.mark.parametrize("doc, words", [
    (step(when="record.reporter.salary > 10"), "only some may see the reporter's salary"),
    ({**WATCH, "trigger": {**WATCH["trigger"], "where": "record.keeper.salary > 10"}}, "only some may see the keeper's salary"),
    (SAID, "only some may see the reporter's salary")])
def test_a_workflow_that_reads_a_limited_field_of_a_person_is_refused(hub, doc, words):
    hub.check_workflow(json.dumps(doc))
    limit(hub, "salary")
    with pytest.raises(DefinitionError) as e:
        hub.check_workflow(json.dumps(doc))
    assert any(words in p for p in e.value.problems), e.value.problems


def test_a_gate_that_reads_one_is_refused(hub):
    gate = json.dumps({"id": "own", "title": "x", "about": "record", "types": ["Record"], "must": "record.reporter.salary == 10",
                       "message": "x"})
    gates.parse(gate, hub)
    limit(hub, "salary")
    with pytest.raises(DefinitionError) as e:
        gates.parse(gate, hub)
    assert any("only some may see the reporter's salary" in p for p in e.value.problems), e.value.problems


def test_a_limited_field_that_names_a_person_is_not_offered(hub):
    assert ["record.reporter.deputy", "the reporter's deputy"] in person_paths.offered(hub)
    limit(hub, "deputy")
    assert not [p for p, _ in person_paths.offered(hub) if p.endswith(".deputy")]


def test_whoever_approves_the_limit_is_told_of_the_workflow_in_force(hub):
    use(hub, SAID)
    lines = [{"types": ["Member"], "fields": {"Member": {"salary": ONLY}}}]
    told = field_lines.copies(hub, [], lines)
    assert [who for _, who in told] == [[f"the workflow {hub.workflow('yard-watch')[0].title}"]], told


def test_a_workflow_in_force_writes_nothing_of_a_field_limited_since_and_says_which(hub):
    use(hub, SAID)
    hub.update_record(M(hub, "una"), "Member/mel", {"salary": 4321})
    limit(hub, "salary")
    ref = a_job(hub)
    hub.update_record(M(hub, "una"), ref, {"paint": "red"})
    assert stored(hub, ref)["what"] == "Antifoul the hull"
    said = words([ev["data"] for ev in hub.db.events.find({"action": "trigger.failed", "subject": ref})])
    assert "only some may see the reporter's salary" in said and "4321" not in said


def test_a_workflow_in_force_writes_nothing_of_the_records_own_field_limited_since(hub):
    flow = {**SAID, "start": {"label": "Go", "do": [{"id": "say", "title": "Say", "action": "record.update",
                                                      "params": {"set": {"what": "{{record.hours}} hours"}}}]}}
    use(hub, flow)
    lines = [{"types": ["Job"], "fields": {"Job": {"hours": {"view": ["yard-lead"]}}}}]
    assert [who for _, who in field_lines.copies(hub, [], lines)] == [[f"the workflow {hub.workflow('yard-watch')[0].title}"]]
    say_line(hub, "Job", fields={"Job": {"hours": {"view": ["yard-lead"]}}})
    una = M(hub, "una")
    holder = hub.create_record(una, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    ref = "Job/" + hub.create_record(una, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull",
                                                  "stage": "asked", "hours": 4321})["id"]
    hub.update_record(una, ref, {"paint": "red"})
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})
    assert stored(hub, ref)["what"] == "Antifoul the hull" and run["status"] != "completed"
    said = words([ev["data"] for ev in hub.db.events.find({"run_id": run["_id"]})])
    assert "only some may see the hours of yard jobs" in said and "4321" not in said
