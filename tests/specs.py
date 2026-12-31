"""Specifications for the tests that need some: equipment loans kept in spaces, lent by hand or by post, each with notes (all invented)."""
import json
import re
from urllib.parse import urlencode

from conftest import M
from nova import approved
from nova.hub import member_ref
from nova.web.server import App
from test_carried_workflow import BY_HAND, POSTED, UNSAID
from test_check_together import FLOW, in_force
from test_module_added_pages import _at
from test_type_form_roundtrip import _Posted

RECORDS = "RecordSpecification"
WORKFLOWS = SCREENS = RECORDS   # a record specification says each type's workflow and screens (#785)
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
    offers = {"offers": "listed" if "types" in says else "every"} if kind == RECORDS else {}
    return f"{kind}/{hub.create_record(M(hub, who), kind, {'name': 'Yard', **offers, **says})['id']}"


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


# ------------------------------------------------------------------------------------------------ the form of one, as a browser without scripts has it
def browser_form(hub, who: str, path: str) -> dict[str, list[str]]:
    """What a browser without scripts sends of the record form at ``path`` when nothing in it was touched."""
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    page = said.decode()
    assert code == 200, (code, page[:300])
    action = path.partition("?")[0].removesuffix("/new")
    form = re.search(rf'<form method="post" action="{re.escape(action)}(?:/edit)?"(?: enctype="[^"]*")? class="card stack.*?</form>', page, re.S)
    posted = _Posted()
    posted.feed(re.sub(r"<template>.*?</template>", "", form.group(0), flags=re.S))   # (what is in one is for a script: no browser sends it)
    return posted.fields


def send(hub, who: str, path: str, fields: dict) -> str:
    """The form sent: the address the browser is led to."""
    code, head, said = App(hub, dev=False).handle("POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}),
                                                  urlencode([(k, v) for k, vs in fields.items() for v in (vs if isinstance(vs, list) else [vs])]).encode())
    page = said.decode()
    assert code == 303, re.sub(r"<[^>]+>", " ", page[page.find('role="alert"'):][:600])
    return {k.lower(): v for k, v in dict(head).items()}["location"]


def held(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))
