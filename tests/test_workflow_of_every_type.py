"""A workflow about every record type (#768): states and ways taken by hand, which any type can be given."""
import json

import pytest

from conftest import M
from nova.hub import Invalid
from specs import WORKFLOWS, approve, draft, follows, lending, space
from test_check_together import in_force

HEADING = {"id": "Heading", "label": "Heading", "plural": "Headings", "scheme": "workshop-service", "title": "{words}", "owner": ["Space"],
           "field": [{"name": "words", "label": "Words", "required": True}]}
ANY = {"id": "any-way", "title": "Any record", "record": "Record", "start": {"to": "active"},
       "state": [{"id": "active", "label": "Active"}, {"id": "resting", "label": "Resting"}],
       "edge": [{"id": "rest", "label": "Put to rest", "from": "active", "to": "resting"},
                {"id": "wake", "label": "Wake", "from": "resting", "to": "active"}]}


def test_a_type_given_a_workflow_about_every_type_has_its_states_and_ways(hub):
    lending(hub)
    in_force(hub, ("type", HEADING), ("workflow", ANY))
    said = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Heading="any-way")))
    at = space(hub, "Two", workflow_specification=said)
    liam = M(hub, "liam")
    made = hub.create_record(liam, "Heading", {"words": "After", "owned_by": {"reference": at}})
    ref = f"Heading/{made['id']}"
    hub.move_record(liam, ref, "resting")
    assert hub.records.read("Heading", made["id"])["status"] == "resting"


@pytest.mark.parametrize("more, has", [
    ({"state": [{"id": "active", "label": "Active", "work": [{"id": "look", "kind": "task", "title": "Look", "fields": [{"name": "said", "label": "Said"}]}]}, ANY["state"][1]]},
     "work or automations"),
    ({"trigger": {"schedule": "daily 06:00"}}, "a trigger"),
    ({"edge": [{**ANY["edge"][0], "when": "record.words != ''"}, ANY["edge"][1]]}, "a way with a condition"),
    ({"edge": [{**ANY["edge"][0], "gates": [{"gate": "field-value", "field": "words", "is": "filled"}]}, ANY["edge"][1]]},
     "a gate that names a field"),
])
def test_one_with_more_than_states_and_ways_is_refused_and_says_why(hub, more, has):
    lending(hub)
    with pytest.raises(Invalid) as no:
        hub.propose_workflow(M(hub, "rana"), json.dumps({**ANY, **more}))
    assert any("holds only states and ways taken by hand" in p and has in p for p in no.value.problems), no.value.problems
