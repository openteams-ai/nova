"""A space says its permission, workflow and screen specification, all of one record specification (#785): what the form that makes one
takes, what its page shows, and changing the three in one proposal. All invented: the yard of ``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M, say_access
from nova import approved, permission_lines, schema, space_choice, specifications
from nova.hub import Invalid
from specs import RECORDS, WORKFLOWS, approve, browser_form, draft, follows, offers, send, space, written_for
from test_carried_workflow import POST, carried
from test_module_added_pages import _get, _post
from test_specification_pages import section

NEW = "/records/Space/new"
PERM, FLOWS = "permission_specification", "workflow_specification"


@pytest.fixture
def yard(hub):
    """Rana makes spaces, and works on loans."""
    specs.lending(hub)
    say_access(hub, "workshop-service", {k: ["document-controller"] for k in ("view", "create", "edit", "move", "delete")})
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    hub.lent = written_for(hub, hub.loans)
    return hub


def flows(hub, name: str, workflow: str, approved_: bool = True) -> str:
    ref = draft(hub, WORKFLOWS, name=name, workflows=follows(EquipmentLoan=workflow), record_specification={"reference": hub.loans})
    return approve(hub, ref) if approved_ else ref


def held(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


def made(hub, name: str, **then) -> str:
    """A space made with the browser's form, the lending specification picked."""
    fields = browser_form(hub, "rana", NEW)
    fields.update({"name": [name], PERM: [hub.lent], **{f"then:{hub.lent}:{WORKFLOWS}": [v] for v in then.values()}})
    return send(hub, "rana", "/records/Space", fields).removeprefix("/records/").split("?")[0]


def beside(page: str, ref: str) -> str:
    """What the form says beside the permission specification ``ref``."""
    return re.search(rf'value="{ref}"[^>]*>.*?<div class="space-then">(.*?)</div>', page, re.S)[1]


def test_with_none_written_for_it_a_new_space_is_on_the_usual(yard):
    assert "Workflow specification: every type on its usual workflow" in beside(_get(yard, "rana", NEW), yard.lent)
    assert FLOWS not in held(yard, made(yard, "Loft"))


def test_the_one_written_for_it_comes_with_the_pick(yard):
    one = flows(yard, "By post", POST)
    said = beside(_get(yard, "rana", NEW), yard.lent)
    assert "Workflow specification: <b>By post</b>" in said and "<select" not in said
    assert schema.ref_of(held(yard, made(yard, "Loft"))[FLOWS]) == one


def test_of_several_the_form_asks_which(yard):
    flows(yard, "By post", POST)
    two = flows(yard, "By hand", "equipment-loan")
    said = beside(_get(yard, "rana", NEW), yard.lent)
    assert f'name="then:{yard.lent}:{WORKFLOWS}"' in said and "By post</option>" in said and "By hand</option>" in said
    code, _, page = _post(yard, "rana", "/records/Space", name="Loft", **{PERM: yard.lent})
    assert code == 422 and "several in force are written for its record specification" in page
    assert schema.ref_of(held(yard, made(yard, "Loft", flows=two))[FLOWS]) == two


def test_the_page_shows_the_record_specification_and_the_three_written_for_it(yard):
    one = flows(yard, "By post", POST)
    shed = space(yard, "Shed", record_specification=yard.loans)
    said = section(_get(yard, "amara", f"/records/{shed}"), "specifications")
    order = [said.index(f'href="/records/{x}"') for x in (yard.loans, yard.lent, one)]
    assert order == sorted(order) and "None: every type is on its usual screens" in said and "No line yet" not in said


def test_a_type_without_a_line_is_said(yard):
    both = approve(yard, draft(yard, RECORDS, name="Loans and notes", types=offers("EquipmentLoan", "LoanNote")))
    every = {a: ["everyone"] for a in ("view", "create", "edit")}
    made_, = approved.put(yard, [(permission_lines.TYPE, "notes", {"name": "Loans only", permission_lines.LINK: {"reference": both},
                                                                  "lines": [{"types": ["Space", "EquipmentLoan"], **every}]})])
    with yard._definitions_change():
        pass
    yard._request_forgets()
    shed = space(yard, "Shed", permission_specification=made_)
    said = section(_get(yard, "rana", f"/records/{shed}"), "specifications")
    assert "No line yet: Loan notes. Nobody may open such records here." in said


def test_the_first_for_a_record_specification_names_the_spaces_that_come_to_use_it(yard):
    shed = space(yard, "Shed", record_specification=yard.loans)
    first = flows(yard, "By post", POST, approved_=False)
    said = re.search(r'<p class="spaces-coming">.*?</p>', _get(yard, "liam", f"/records/{first}"), re.S)[0]
    assert "From its approval, these use it:" in said and f'href="/records/{shed}"' in said
    approve(yard, first)
    assert "spaces-coming" not in _get(yard, "liam", f"/records/{flows(yard, 'By hand', 'equipment-loan', approved_=False)}")


@pytest.mark.parametrize("records", ["leave", "move"])
def test_the_three_are_changed_in_one_proposal_that_says_what_becomes_of_the_records(yard, records):
    flows(yard, "By post", POST)
    shed = space(yard, "Shed", record_specification=yard.loans)
    two = flows(yard, "By hand", "equipment-loan")
    loan = f"EquipmentLoan/{yard.create_record(M(yard, 'rana'), 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': shed}})['id']}"
    at = f"/settings/permissions/of/{shed}"
    form = _get(yard, "rana", at)
    assert "(as now)" in form and f'name="then:{yard.lent}:{WORKFLOWS}"' in form
    sent = {"to": yard.lent, f"then:{yard.lent}:{WORKFLOWS}": two}
    code, _, asked = _post(yard, "rana", at, **sent)
    assert code == 200 and "Records that are there" in asked and not yard.policy_pending(space_choice.KIND, shed)
    state = next(k for k in re.findall(r'<select name="(to:[^"]+)"', asked))
    to = re.findall(rf'<select name="{re.escape(state)}">.*?</select>', asked, re.S)[0]
    where = re.findall(r'<option value="([^"]+)"', to)[0]
    code, _, _ = _post(yard, "rana", at, records=records, **sent, **({state: where} if records == "move" else {}))
    assert code == 303
    page = _get(yard, "amara", f"/records/{yard.lent}")
    assert "<b>Workflow specification:</b> <b>By hand</b> instead of <b>By post</b>." in page and "Records that are there" in page
    was = carried(yard, loan)
    yard.approve_policy(M(yard, "amara"), space_choice.KIND, shed, yard.policy_pending(space_choice.KIND, shed)["version"])
    assert schema.ref_of(held(yard, shed)[FLOWS]) == two
    assert carried(yard, loan) == (was if records == "leave" else "equipment-loan")


def test_one_written_for_another_record_specification_is_refused_in_words(yard):
    other = approve(yard, draft(yard, RECORDS, name="Sketching", types=offers("Sketch")))
    wrong = approve(yard, draft(yard, WORKFLOWS, name="Drawing", workflows=[], record_specification={"reference": other}))
    shed = space(yard, "Shed", record_specification=yard.loans)
    with pytest.raises(Invalid, match="Workflow specification: it is not written for the record specification"):
        yard.propose_space_permissions(M(yard, "rana"), shed, yard.lent, also={WORKFLOWS: wrong})
