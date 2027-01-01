"""A space names one space specification, which names its record, permission, workflow and screen specification (#791): what the form that
makes one takes, what its page shows, and giving a space another one, with what becomes of the records. All invented: the yard of
``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M, say_access
from nova import approved, permission_lines, schema, space_choice, specifications
from nova.hub import Invalid
from specs import RECORDS, WORKFLOWS, approve, browser_form, draft, follows, offers, send, space, space_specification, written_for
from test_carried_workflow import POST, carried
from test_module_added_pages import _get, _post
from test_specification_pages import section

NEW = "/records/Space/new"
SPEC, FIELD = specifications.SPACE, "space_specification"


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


def set_up(hub, **named) -> str:
    """The space specification for loans, with the workflow specification given or none."""
    return space_specification(hub, record_specification=hub.loans, **named)


def held(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


def followed(hub, ref: str, kind: str = WORKFLOWS) -> str:
    return specifications.followed(hub, kind, held(hub, ref))


def made(hub, name: str, picked: str) -> str:
    """A space made with the browser's form, ``picked`` chosen."""
    fields = browser_form(hub, "rana", NEW)
    fields.update({"name": [name], FIELD: [picked]})
    return send(hub, "rana", "/records/Space", fields).removeprefix("/records/").split("?")[0]


def offered(page: str, ref: str) -> str:
    """What the form says of the space specification ``ref``."""
    return re.search(rf'value="{ref}"[^>]*>(.*?)(?=<div class="space-pick-one"|</fieldset>)', page, re.S)[1]


def test_one_that_names_no_workflow_specification_leaves_every_type_on_its_usual_workflow(yard):
    usual = set_up(yard)
    flows(yard, "By post", POST)   # in force for the same record specification, and named by nothing: it comes to no space
    loft = made(yard, "Loft", usual)
    assert followed(yard, loft) == "" and schema.ref_of(held(yard, loft)[FIELD]) == usual
    loan = f"EquipmentLoan/{yard.create_record(M(yard, 'rana'), 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': loft}})['id']}"
    assert carried(yard, loan) == "equipment-loan"
    assert "None: every type is on its usual workflow" in section(_get(yard, "amara", f"/records/{loft}"), "specifications")


def test_the_one_pick_gives_what_that_one_names(yard):
    post = flows(yard, "By post", POST)
    usual, posted = set_up(yard), set_up(yard, workflow_specification=post)
    page = _get(yard, "rana", NEW)
    assert "Equipment loan" in offered(page, usual) and "Equipment loan" in offered(page, posted) and 'name="then:' not in page
    loft, shed = made(yard, "Loft", usual), made(yard, "Shed", posted)
    assert (followed(yard, loft), followed(yard, shed)) == ("", post)
    loan = f"EquipmentLoan/{yard.create_record(M(yard, 'rana'), 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': shed}})['id']}"
    assert carried(yard, loan) == "lend-by-post"


def test_the_page_shows_the_space_specification_and_the_four_it_names(yard):
    one = flows(yard, "By post", POST)
    spec = set_up(yard, workflow_specification=one)
    shed = made(yard, "Shed", spec)
    said = section(_get(yard, "amara", f"/records/{shed}"), "specifications")
    order = [said.index(f'href="/records/{x}"') for x in (spec, yard.loans, yard.lent, one)]
    assert order == sorted(order) and "None: every type is on the screens Standard names" in said and "No line yet" not in said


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


def test_approving_the_first_workflow_specification_changes_no_space(yard):
    shed = space(yard, "Shed", record_specification=yard.loans)
    version = yard.record_version(shed)
    first = flows(yard, "By post", POST, approved_=False)
    assert "spaces-coming" not in _get(yard, "liam", f"/records/{first}")
    approve(yard, first)
    assert followed(yard, shed) == "" and yard.record_version(shed) == version


@pytest.mark.parametrize("records", ["leave", "move"])
def test_another_space_specification_is_one_proposal_that_says_what_becomes_of_the_records(yard, records):
    was_flows = flows(yard, "By post", POST)
    shed = space(yard, "Shed", record_specification=yard.loans, workflow_specification=was_flows)
    two = flows(yard, "By hand", "equipment-loan")
    by_hand = set_up(yard, workflow_specification=two)
    loan = f"EquipmentLoan/{yard.create_record(M(yard, 'rana'), 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': shed}})['id']}"
    at = f"/settings/permissions/of/{shed}"
    form = _get(yard, "rana", at)
    assert "(as now)" not in form and f'value="{by_hand}"' in form   # the one it follows is not offered: there is nothing else to choose with it
    sent = {"to": by_hand}
    code, _, asked = _post(yard, "rana", at, **sent)
    assert code == 200 and "Records that are there" in asked and not yard.policy_pending(space_choice.KIND, shed)
    state = next(k for k in re.findall(r'<select name="(to:[^"]+)"', asked))
    to = re.findall(rf'<select name="{re.escape(state)}">.*?</select>', asked, re.S)[0]
    where = re.findall(r'<option value="([^"]+)"', to)[0]
    code, _, _ = _post(yard, "rana", at, records=records, **sent, **({state: where} if records == "move" else {}))
    assert code == 303
    page = _get(yard, "amara", f"/records/{by_hand}")
    assert "<b>Workflow specification:</b> <b>By hand</b> instead of <b>By post</b>." in page and "Records that are there" in page
    was = carried(yard, loan)
    assert followed(yard, shed) == was_flows   # nothing before its approval
    yard.approve_policy(M(yard, "amara"), space_choice.KIND, shed, yard.policy_pending(space_choice.KIND, shed)["version"])
    assert followed(yard, shed) == two and schema.ref_of(held(yard, shed)[FIELD]) == by_hand
    assert carried(yard, loan) == (was if records == "leave" else "equipment-loan")


def test_one_written_for_another_record_specification_is_refused_in_words(yard):
    other = approve(yard, draft(yard, RECORDS, name="Sketching", types=offers("Sketch")))
    wrong = approve(yard, draft(yard, WORKFLOWS, name="Drawing", workflows=[], record_specification={"reference": other}))
    with pytest.raises(Invalid) as no:
        yard.create_record(M(yard, "rana"), SPEC, {"name": "Mixed", "record_specification": {"reference": yard.loans},
                                                   "permission_specification": {"reference": yard.lent},
                                                   "workflow_specification": {"reference": wrong}})
    assert "the workflow specification Drawing is written for another record specification" in "; ".join(no.value.problems)
