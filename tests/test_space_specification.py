"""A space specification names a record, a workflow, a screen and a permission specification (#791), and a space that names one follows what
it says in force. Rana and Amara are policy owners; Sam and Jo are not (all invented)."""
import pytest

import specs
from conftest import M
from nova import approved, remarks, schema, specifications
from nova.hub import Denied, HubError, Invalid
from specs import RECORDS, SCREENS, WORKFLOWS, approve
from test_by_space import NOVA, specification
from test_check_together import in_force

SPEC = specifications.SPACE
PERMS = specifications.PERMISSIONS
FIELD = "space_specification"
FOUR = {name: f"{kind}/standard" for kind, name in specifications.NAMES.items()}


@pytest.fixture
def yard(hub):
    """Loans and sketches are kept in spaces, whose type may name a space specification."""
    specs.lending(hub)
    doc = remarks.raw(hub._active_row("type", "Space")["source"])
    doc["field"] += [{"name": FIELD, "label": "Space specification", "type": "reference", "target": [SPEC]}]
    in_force(hub, ("type", doc))
    return hub


def refs(**names) -> dict:
    return {k: {"reference": v} for k, v in {**FOUR, **names}.items() if v}


def written(hub, name: str = "Sales", who: str = "rana", **names) -> str:
    return f"{SPEC}/{hub.create_record(M(hub, who), SPEC, {'name': name, **refs(**names)})['id']}"


def made(hub, name: str = "Sales", **names) -> str:
    return approve(hub, written(hub, name, **names), "amara", "rana")


def space(hub, by: str | None) -> str:
    says = {**hub.space_defaults("Space"), "name": "CRM", FIELD: {"reference": by} if by else None}
    return f"Space/{hub.create_record(M(hub, 'rana'), 'Space', {k: v for k, v in says.items() if v})['id']}"


def sketch(hub, at: str) -> str:
    return f"Sketch/{hub.create_record(NOVA, 'Sketch', {'words': 'A gate', 'owned_by': {'reference': at}})['id']}"


def viewers(hub, *records: str) -> list[list[str]]:
    hub._request_forgets()
    people = sorted(m["id"] for m in hub.members() if m["kind"] == "person" and m["status"] == "active")
    return [[p for p in people if hub.may(M(hub, p), "view", hub.records.read(*r.split("/")))] for r in records]


def test_standard_is_there_and_names_the_four_standards(yard):
    said = specifications.says(yard, f"{SPEC}/standard")
    assert {name: schema.ref_of(said[name]) for name in FOUR} == FOUR
    at = space(yard, f"{SPEC}/standard")
    held = yard.records.read(*at.split("/"))
    assert {k: specifications.followed(yard, k, held) for k in specifications.NAMES} == {k: f"{k}/standard" for k in specifications.NAMES}


def test_one_that_names_what_is_written_for_another_record_specification_is_refused_by_name(yard):
    records = approve(yard, specs.draft(yard, RECORDS, types=[{"type": "Sketch"}]))
    with pytest.raises(Invalid) as no:
        written(yard, record_specification=records)
    for label in ("Permission specification", "Workflow specification", "Screen specification"):
        assert any(x.startswith(f"Space specification: {label}: the {label.lower()} Standard is written for another") for x in no.value.problems), \
            no.value.problems


def test_it_names_only_what_is_in_force(yard):
    drafted = specs.draft(yard, WORKFLOWS)
    with pytest.raises(Invalid) as no:
        written(yard, workflow_specification=drafted)
    assert "Workflow specification: it is not in force" in "; ".join(no.value.problems)


def test_only_a_policy_owner_writes_one_and_another_approves_it(yard):
    with pytest.raises((Invalid, Denied)) as no:
        written(yard, who="sam")
    assert "only a policy owner" in str(getattr(no.value, "problems", no.value))
    ref = written(yard)
    yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
    assert specifications.says(yard, ref) is None
    with pytest.raises(HubError):
        yard.approve_record(M(yard, "sam"), ref, approved.IN_FORCE)


def test_standard_names_no_others(yard):
    yard.move_record(M(yard, "rana"), f"{SPEC}/standard", approved.DRAFT)
    with pytest.raises(Invalid) as no:
        yard.update_record(M(yard, "rana"), f"{SPEC}/standard", {"screen_specification": None})
    assert "Standard names the four Standards" in "; ".join(no.value.problems)


def test_a_change_holds_for_its_spaces_at_its_approval_and_not_before(yard):
    narrow = specification(yard, "Narrow", Sketch={"view": ["workshop-front-desk"]}, Space={"view": ["workshop-front-desk"]})
    ref = made(yard)
    here, other = space(yard, ref), space(yard, ref)
    held = [here, sketch(yard, here), other]
    before = viewers(yard, *held)
    assert before[1] != ["jo"] and before[0]
    yard.move_record(M(yard, "rana"), ref, approved.DRAFT)
    yard.update_record(M(yard, "rana"), ref, {"permission_specification": {"reference": narrow}})
    yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
    assert viewers(yard, *held) == before
    yard.approve_record(M(yard, "amara"), ref, approved.IN_FORCE)
    assert viewers(yard, *held) == [["jo"], ["jo"], ["jo"]]
    assert yard.lists_for("Sketch", here) == yard.lists_in(yard.record_type("Sketch"), narrow)


@pytest.mark.parametrize("how", ["names none", "never approved", "retired", "signature broken"])
def test_a_space_that_follows_no_space_specification_in_force_gives_nobody_anything(yard, how):
    ref = made(yard) if how in ("retired", "signature broken") else written(yard) if how == "never approved" else None
    at = space(yard, f"{SPEC}/standard")
    note = sketch(yard, at)
    assert all(viewers(yard, at, note))
    if how == "retired":   # (Nova does not let one that a space names be retired: written as if it had been)
        now = yard.records.read(*ref.split("/"))
        rec = yard.records.update(*ref.split("/"), {**now, "status": approved.RETIRED})
        yard._write_version(yard.record_type(SPEC), rec, approved.HUB, None, comment="retired")
    if how == "signature broken":
        yard.db.record_versions.update({"type": SPEC, "id": ref.partition("/")[2]}, {"$set": {"data.name": "Another"}}, many=True)
    now = yard.records.read(*at.split("/"))
    yard.records.update(*at.split("/"), schema.put(now, FIELD, {"reference": ref}) if ref else {k: v for k, v in now.items() if k != FIELD})
    assert viewers(yard, at, note) == [[], []]
    held = yard.records.read(*at.split("/"))
    assert specifications.followed(yard, PERMS, held) == f"{PERMS}/{specifications.NONE}"
    assert specifications.followed(yard, WORKFLOWS, held) == specifications.followed(yard, SCREENS, held) == ""


def test_what_one_in_force_names_is_not_retired(yard):
    workflows = approve(yard, specs.draft(yard, WORKFLOWS))
    narrow = specification(yard, "Narrow", Sketch={"view": ["workshop-front-desk"]})
    made(yard, workflow_specification=workflows, permission_specification=narrow)
    for ref in (workflows, narrow):
        with pytest.raises(Invalid) as no:
            yard.move_record(M(yard, "rana"), ref, approved.RETIRED)
        assert "the space specification Sales names it" in "; ".join(no.value.problems)


def test_a_permission_specification_it_names_does_not_move_to_another_record_specification(yard):
    records = approve(yard, specs.draft(yard, RECORDS, types=[{"type": "Sketch"}]))
    lines = [{"types": [t], "view": ["everyone"]} for t in ("Space", "Sketch")]
    narrow = approve(yard, specs.draft(yard, PERMS, "rana", record_specification={"reference": f"{RECORDS}/standard"}, lines=lines),
                     "amara", "rana")
    made(yard, permission_specification=narrow)
    yard.move_record(M(yard, "rana"), narrow, approved.DRAFT)
    with pytest.raises(Invalid) as no:
        yard.update_record(M(yard, "rana"), narrow, {"record_specification": {"reference": records}})
    assert "the space specification Sales names it beside another one" in "; ".join(no.value.problems)


def test_one_a_space_names_is_not_retired(yard):
    ref = made(yard)
    space(yard, ref)
    with pytest.raises(Invalid) as no:
        yard.move_record(M(yard, "rana"), ref, approved.RETIRED)
    assert "1 space uses it" in "; ".join(no.value.problems)
