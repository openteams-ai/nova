"""A type whose states a space's line gave its records: what asks where one of them is, and what may be done with it, asks the record's
workflow and not the type, which lists no state."""
from conftest import M
from specs import WORKFLOWS, approve, draft, follows, lending, space
from test_check_together import in_force
from test_web import call, server, token  # noqa: F401 - a fixture
from test_workflow_of_every_type import ANY, HEADING


def test_its_moves_are_offered_and_where_it_is_is_said(hub, server):
    lending(hub)
    in_force(hub, ("type", HEADING), ("workflow", ANY))
    at = space(hub, "Two", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Heading="any-way"))))
    liam = M(hub, "liam")
    made = hub.create_record(liam, "Heading", {"words": "After", "owned_by": {"reference": at}})
    ref = f"Heading/{made['id']}"
    assert [m["label"] for m in hub.transition_screen(liam, ref)["may"]] == ["Put to rest"]
    cred = token(hub, "liam")
    assert 'name="to" value="resting"' in call(server, "GET", f"/records/{ref}", cred)[1]
    assert "Put to rest" in call(server, "GET", f"/records/{ref}/moves", cred)[1]
    hub.move_record(liam, ref, "resting")
    now = hub.records.read("Heading", made["id"])
    assert hub.stage_of(liam, [now]) == {ref: "Resting"}
    assert hub.came_from(liam, ref) == "active"
