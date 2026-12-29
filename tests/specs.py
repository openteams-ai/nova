"""Specifications for the tests that need some: equipment loans kept in spaces, lent by hand or by post, each with notes (all invented)."""
import json

from conftest import M
from nova import approved
from nova.hub import member_ref
from test_carried_workflow import BY_HAND, POSTED, UNSAID
from test_check_together import FLOW, in_force

RECORDS, WORKFLOWS, SCREENS = "RecordSpecification", "WorkflowSpecification", "ScreenSpecification"
HOME = {"owner": ["Space"]}
NOTE = {"id": "LoanNote", "label": "Loan note", "plural": "Loan notes", "scheme": "workshop-service", "title": "{words}", "owner": ["EquipmentLoan"],
        "field": [{"name": "words", "label": "Words", "required": True}]}
SKETCH = {**NOTE, "id": "Sketch", "label": "Sketch", "plural": "Sketches", "owner": ["Space"]}


def lending(hub):
    """Loans, their notes and sketches are kept in spaces; loans are lent by hand, and a workflow for the post is in force beside it. Rana
    makes spaces."""
    in_force(hub, ("type", {**UNSAID, **HOME}), ("workflow", FLOW), ("type", {**BY_HAND, **HOME}), ("workflow", POSTED), ("type", NOTE),
             ("type", SKETCH))
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    return hub


def draft(hub, kind: str, who: str = "liam", **says) -> str:
    return f"{kind}/{hub.create_record(M(hub, who), kind, {'name': 'Yard', **({'offers': 'listed'} if kind == RECORDS else {}), **says})['id']}"


def approve(hub, ref: str, who: str = "amara", by: str = "liam") -> str:
    hub.move_record(M(hub, by), ref, approved.REVIEW)
    hub.approve_record(M(hub, who), ref, approved.IN_FORCE)
    return ref


def change(hub, ref: str, by: str = "liam", **says) -> str:
    """A change of one in force, written and not approved."""
    hub.move_record(M(hub, by), ref, approved.DRAFT)
    hub.update_record(M(hub, by), ref, says)
    return ref


def offers(*types) -> list[dict]:
    return [{"type": t} for t in types]


def follows(**workflows) -> list[dict]:
    return [{"type": t, "workflow": w} for t, w in workflows.items()]


def space(hub, name: str = "Yard", who: str = "rana", **by) -> str:
    """A space, set up by Nova's standard specifications but for those given (``record_specification="Type/id"``)."""
    says = {**hub.space_defaults("Space"), **{k: {"reference": v} if v else v for k, v in by.items()}}
    return f"Space/{hub.create_record(M(hub, who), 'Space', {'name': name, **{k: v for k, v in says.items() if v}})['id']}"


def text(doc: dict) -> str:
    return json.dumps(doc)
