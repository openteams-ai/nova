"""A record made before its type had any workflow has no state written. Given one, it is where the workflow begins (#768): a search
for that state finds it, and its next change says nothing of a state."""
from conftest import M
from nova import query
from specs import lending, space, without_plain
from test_check_together import in_force

HEADING = {"id": "Heading", "label": "Heading", "plural": "Headings", "scheme": "workshop-service", "title": "{words}", "owner": ["Space"],
           "field": [{"name": "words", "label": "Words", "required": True}]}
FLOW = {"id": "heading-flow", "title": "Headings", "record": "Heading", "start": {"to": "active"},
        "state": [{"id": "active", "label": "Active"}, {"id": "old", "label": "Old", "terminal": True}],
        "edge": [{"id": "put-by", "label": "Put by", "from": "active", "to": "old"}]}


def test_a_record_with_no_state_written_is_found_where_its_workflow_begins_and_says_nothing_of_it(hub):
    lending(hub)
    without_plain(hub, "Heading")   # a type from before every type had a workflow
    in_force(hub, ("type", HEADING))
    liam = M(hub, "liam")
    made = hub.create_record(liam, "Heading", {"words": "Before", "owned_by": {"reference": space(hub)}})
    in_force(hub, ("workflow", FLOW))
    assert hub.records.give_workflow("Heading", "heading-flow") == 1   # no new version: nothing it says changes
    hub._defs_reset()
    ref = f"Heading/{made['id']}"
    assert "status" not in hub.records.read("Heading", made["id"])
    assert [r["words"] for r in query.run(hub, liam, "type = Heading and state = active").rows] == ["Before"]
    hub.update_record(liam, ref, {"words": "Before, edited"})
    (said,) = [e["data"] for e in hub.db.events.find({"subject": ref, "action": "record.updated"})]
    assert said["changed"] == ["words"]
