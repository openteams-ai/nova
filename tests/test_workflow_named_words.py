"""Where records follow a workflow, as the editor, its approver and a chat are told it (#768): by the workflow specifications
that name it, never as something to write on the record type (``nova/workflow_naming.py``). On errands, which are kept in spaces."""
import json

from conftest import M
from nova import approved, specifications, workflow_naming
from test_check_together import in_force
from test_web import call, server, token  # noqa: F401 - server is a fixture
from test_workflow_from_lifecycle import check, errand, flow_of, starters

FLOWS = specifications.WORKFLOWS
NONE = "No workflow specification names it yet. Records follow it in the spaces whose workflow specification names it."


def kept(doc):
    return {**doc, "owner": ["Space"]}


def flow(hub, server, wid="errand-tracking"):  # noqa: F811
    return {**flow_of(starters(server, token(hub, "amara"))[1]["Errand"]), "id": wid, "title": wid}


def name_it(hub, wid):
    """A workflow specification in force that gives errands the workflow."""
    rec = hub.create_record(M(hub, "rana"), FLOWS, {"name": "Yard", "record_specification": {"reference": "RecordSpecification/standard"},
                                                     "workflows": [{"type": "Errand", "workflow": wid}]})
    ref = f"{FLOWS}/{rec['id']}"
    hub.move_record(M(hub, "rana"), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)
    return ref


def test_it_says_that_no_specification_names_it_yet_and_then_which_one_does(hub, server):  # noqa: F811
    in_force(hub, ("type", kept(errand())))
    one = flow(hub, server)
    got = check(server, token(hub, "amara"), one)["unnamed"]
    assert got == {"says": NONE, "href": "/records/WorkflowSpecification", "link": "Workflow specifications",
                   "choices": [{"ref": "WorkflowSpecification/standard", "name": "Standard"}]}
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(one))["version"]
    assert NONE in hub.agent_impact("errand-tracking", version)
    page = call(server, "GET", "/workflows/errand-tracking", token(hub, "amara"))[1]
    assert f'{NONE} <a href="/records/WorkflowSpecification">Workflow specifications</a>' in page
    hub.approve_workflow(M(hub, "amara"), "errand-tracking", version)
    name_it(hub, "errand-tracking")
    got = check(server, token(hub, "amara"), one)["unnamed"]
    assert got["says"] == "It is named for errands by the workflow specification Yard." and not got["choices"]
    said = workflow_naming.of(hub, hub.workflow("errand-tracking")[0])
    assert str(specifications.reason(*said["says"])) == "It is named for errands by a workflow specification."


def test_a_type_that_names_one_itself_says_which_is_followed_where(hub, server):  # noqa: F811
    in_force(hub, ("type", kept(errand())))
    old, new = flow(hub, server, "old-way"), flow(hub, server, "new-way")
    in_force(hub, ("workflow", old), ("type", {**kept(errand()), "workflow": "old-way"}), ("workflow", new))
    amara = token(hub, "amara")
    assert check(server, amara, old)["unnamed"] is None
    assert check(server, amara, new)["unnamed"]["says"] == \
        f"{NONE} Elsewhere errands follow old-way, which the Errand record type still names."
    name_it(hub, "new-way")
    assert check(server, amara, new)["unnamed"]["says"] == ("It is named for errands by the workflow specification Yard. Where none "
                                                            "names one, they follow old-way, which the Errand record type still names.")
    assert check(server, amara, old)["unnamed"]["says"] == (
        "Errands follow it where no workflow specification names another for them: the Errand record type still names it. "
        "Another is named for them by the workflow specification Yard.")
