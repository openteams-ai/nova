"""The record and the workflow specification, which every space is set up by (``nova/specifications.py``, #577). How a space names any kind of
specification, and when one counts, is in ``tests/test_specification_kinds.py``."""
import json
from types import SimpleNamespace

import pytest

import specs
from conftest import M
from nova import approved, schema, specifications
from nova.catalog import CatalogMixin
from nova.hub import Denied, Invalid
from specs import RECORDS, WORKFLOWS, approve, draft, follows, offers, space
from test_check_together import in_force
from test_module_added_pages import _get

STANDARD = {f"{specifications.PERMISSIONS}/standard"}   # what a space names


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def says(hub, ref: str) -> dict | None:
    """What the specification says now, without what every record has."""
    return {k: v for k, v in (specifications.says(hub, ref) or {}).items() if k not in ("id", "meta", "resourceType", "status", "about", "owned_by")} or None


# ------------------------------------------------------------------------------------------------ a space names its specifications
def test_a_space_is_not_made_without_its_specifications(yard):
    rana = M(yard, "rana")
    with pytest.raises(Invalid, match="problems") as no:
        space(yard, permission_specification=None)
    assert [p for p in no.value.problems if "permission" in p.lower()], no.value.problems
    made = yard.records.read(*space(yard).split("/"))   # Nova fills in the other two
    named = {k: schema.ref_of(made[f["name"]]) for k, f in specifications.fields_of(yard.record_type("Space")).items()}
    assert named == {k: f"{k}/standard" for k in (specifications.PERMISSIONS, specifications.WORKFLOWS, specifications.SCREENS)}
    with pytest.raises(Denied, match="not changed by editing the space"):   # nor does one lose it
        yard.update_record(rana, f"Space/{made['id']}", {"permission_specification": None})


# ------------------------------------------------------------------------------------------------ what one says is checked
@pytest.mark.parametrize("kind, rows, why", [
    (RECORDS, {"types": []}, "say which types a space offers"),
    (RECORDS, {"types": offers("Sketch", "Sketch")}, "Sketch is listed twice"),
    (RECORDS, {"types": offers("LoanNote", "Sketch")}, "Loan note is kept in an equipment loan, which it does not list"),
    (RECORDS, {"types": offers("Space")}, "'Space' is not one of"),
    (WORKFLOWS, {"workflows": follows(EquipmentLoan="equipment-loan") * 2}, "Equipment loan is listed twice"),
    (WORKFLOWS, {"workflows": follows(Sketch="equipment-loan")}, "Sketch: the workflow Lend equipment is about EquipmentLoan, not Sketch"),
    (WORKFLOWS, {"workflows": follows(EquipmentLoan="no-such")}, "'no-such' is not one of"),
])
def test_what_it_says_is_checked_when_it_is_saved(yard, kind, rows, why):
    with pytest.raises(Invalid) as no:
        draft(yard, kind, **rows)
    assert why in "; ".join(no.value.problems)


def test_one_that_offers_every_type_lists_only_what_comes_first(yard):
    ref = approve(yard, draft(yard, RECORDS, offers="every", types=offers("LoanNote")))
    assert says(yard, ref) == {"name": "Yard", "offers": "every", "types": offers("LoanNote")}


def test_what_the_organization_no_longer_has_is_asked_again_before_it_is_approved(yard):
    """The workflow is changed after the draft was written: its states are no longer the type's."""
    ref = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan="lend-by-post"))
    yard.move_record(M(yard, "liam"), ref, approved.REVIEW)
    yard.db.workflow_versions.update({"workflow_id": "lend-by-post"}, {"$set": {"status": "retired"}}, many=True)
    yard._defs_reset()
    with pytest.raises(Invalid) as no:
        yard.approve_record(M(yard, "amara"), ref, approved.IN_FORCE)
    assert "no workflow 'lend-by-post' in force" in "; ".join(no.value.problems)


def test_the_choices_of_a_column_come_from_what_the_organization_has(yard):
    types = yard.record_type(RECORDS).field("types")
    assert types["columns"][0]["choices"] == ["EquipmentLoan", "LoanNote", "SpacePicture", "Sketch"]
    flows = yard.record_type(WORKFLOWS).field("workflows")
    assert flows["columns"][1]["labels"] == {"equipment-loan": "Lend equipment (Equipment loan)", "lend-by-post": "Lend by post (Equipment loan)"}
    page = _get(yard, "liam", f"/records/{RECORDS}/new")
    assert 'value="LoanNote"' in page and "Loan note" in page


def test_a_workflow_is_one_of_the_choices_as_soon_as_it_is_approved(yard):
    doc = json.loads(yard.workflow("lend-by-post")[1]["source"])
    assert len(yard.kept_workflows()) == 2   # (asked before: the list is kept with the definitions)
    in_force(yard, ("workflow", {**doc, "id": "lend-by-hand", "title": "Lend by hand"}))
    assert "lend-by-hand" in [c["value"] for c in yard.kept_workflows()]


def test_a_type_that_is_read_to_work_a_list_out_keeps_its_own_lists(yard):
    """In one request: the loans' type is read for the list of workflows, without its lists, and asked about after that."""
    loan = json.loads(yard.record_type("EquipmentLoan").source)
    in_force(yard, ("type", {**loan, "field": [*loan["field"], {"name": "crew", "label": "Crew", "type": "choice", "choices_from": "groups"}]}))
    yard._defs_reset()
    with yard.definitions_read_once():
        assert yard.record_type(WORKFLOWS) and yard.record_type("EquipmentLoan").field("crew")["choices"]


def test_a_value_a_column_had_before_is_kept_and_a_new_one_is_of_the_list():
    """No database: as for a field whose choices a provider gives."""
    rt = schema.parse(json.dumps({"id": "Kit", "label": "Kit", "scheme": "yards", "title": "{name}", "field": [
        {"name": "name"}, {"name": "parts", "type": "table", "column": [{"name": "part", "label": "Part", "type": "choice", "choices_from": "kept-types"}]}]}))
    rt.fields[-1]["columns"][0]["choices"] = ["Rope"]
    rows = lambda *parts: {"parts": [{"part": p} for p in parts]}   # noqa: E731
    assert schema.provided_problems(rt, rows("Rope", "Oar"), rows("Oar")) == []
    assert schema.provided_problems(rt, rows("Oar"), None) == ["Part: 'Oar' is not one of Rope"]


def test_a_provider_that_reads_the_types_itself_is_asked_once_for_each_list():
    """No database: two types take their choices from a provider that reads the types, as the one for a space's types does. Reading them
    again in the middle would ask it again, without an end."""
    kit = lambda n: schema.parse(json.dumps({"id": n, "label": n, "scheme": "yards", "title": "{name}", "field": [   # noqa: E731
        {"name": "name"}, {"name": "part", "label": "Part", "type": "choice", "choices_from": "parts"}]}))
    asked = []

    class Types(CatalogMixin):
        def __init__(self):
            self._defs, self.engine = {}, SimpleNamespace(hub=self)
            self.pack, self.raw = SimpleNamespace(providers={"parts": self.parts}), {n: kit(n) for n in ("Box", "Kit")}

        def parts(self, engine, run, step, member):
            asked.append(1)
            assert len(asked) < 10, "it is asked again while it answers"
            return sorted(engine.hub.record_types())

        def record_types(self):
            return {n: self._with_provided_choices(rt) for n, rt in self.raw.items()}

    got = Types().record_types()
    assert len(asked) == 2 and [rt.fields[-1]["choices"] for rt in got.values()] == [["Box", "Kit"]] * 2


# ------------------------------------------------------------------------------------------------ it counts once it is approved
def test_it_is_approved_by_a_policy_owner_who_did_not_write_it_and_a_change_waits(yard):
    ref = draft(yard, RECORDS, who="amara", types=offers("Sketch"))
    yard.move_record(M(yard, "amara"), ref, approved.REVIEW)
    for who in ("liam", "amara"):   # no policy owner; and one, who wrote it
        with pytest.raises(Denied):
            yard.approve_record(M(yard, who), ref, approved.IN_FORCE)
    assert says(yard, ref) is None
    yard.approve_record(M(yard, "rana"), ref, approved.IN_FORCE)
    assert says(yard, ref)["types"] == offers("Sketch")
    specs.change(yard, ref, types=offers("EquipmentLoan"))
    assert says(yard, ref)["types"] == offers("Sketch")   # what was approved counts until the change is
    approve(yard, ref)
    assert says(yard, ref)["types"] == offers("EquipmentLoan")


# ------------------------------------------------------------------------------------------------ what Nova keeps
def test_nova_brings_a_standard_one_of_each_kind_once(hub):
    made = [k for k in specifications.KINDS if k not in (*specifications.REPLACED, specifications.SPACE)]   # (no space type names the last)
    kept = {k: hub.records.read(k, "standard") for k in made}
    assert {r["name"] for r in kept.values()} == {"Standard"} and all(says(hub, f"{k}/standard") for k in kept)
    assert says(hub, f"{RECORDS}/standard")["offers"] == "every"
    assert {(r["meta"]["assignee"], r["meta"]["reporter"]) for r in kept.values()} == {("rana", "rana")}   # somebody has each from the start
    seq = hub.db.events.max("seq")
    hub.keep_groups()
    assert hub.db.events.max("seq") == seq
    specs.change(hub, f"{RECORDS}/standard", name="Ours")   # the organization's from then on
    hub.keep_groups()
    assert hub.records.read(RECORDS, "standard")["name"] == "Ours"


def test_a_space_from_before_is_given_standard_and_no_work_begins(yard):
    home, other = space(yard), space(yard, "Shed")
    fields = [f["name"] for f in specifications.fields_of(yard.record_type("Space")).values()]
    yard.db.records.update({"_id": home}, {"$unset": {f"data.{f}": "" for f in fields}})
    versions = {r: yard.record_version(r) for r in (home, other)}
    yard.keep_groups()
    now = yard.records.read(*home.split("/"))
    assert {schema.ref_of(now[f]) for f in fields if f in now} == STANDARD
    assert yard.record_version(home) == versions[home] + 1 and yard.record_version(other) == versions[other]
    ev = yard.db.events.find_one({"subject": home}, sort=[("seq", -1)])
    assert (ev["action"], ev["actor"], ev["data"]["changed"]) == ("record.updated", "hub", ["permission_specification"])
    assert specifications.spaces_using(yard, f"{RECORDS}/standard") == sorted([home, other])
    yard.keep_groups()
    assert yard.db.events.max("seq") == ev["seq"]
