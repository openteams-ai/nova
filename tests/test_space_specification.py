"""A space specification names a record, a workflow, a screen and a permission specification (#791), and a space that names one follows what
it says in force. Rana and Amara are policy owners; Sam and Jo are not (all invented)."""
import re
import urllib.parse

import pytest

import specs
from conftest import M
from nova import approved, mcp, schema, space_choice, specifications
from nova.hub import Denied, HubError, Invalid
from specs import RECORDS, SCREENS, WORKFLOWS, approve
from test_by_space import NOVA, specification
from test_module_added_pages import _get

SPEC = specifications.SPACE
PERMS = specifications.PERMISSIONS
FIELD = "space_specification"
FOUR = {name: f"{kind}/standard" for kind, name in specifications.NAMES.items()}


@pytest.fixture
def yard(hub):
    """Loans and sketches are kept in spaces."""
    return specs.lending(hub)


def refs(**names) -> dict:
    return {k: {"reference": v} for k, v in {**FOUR, **names}.items() if v}


def written(hub, name: str = "Sales", who: str = "rana", **names) -> str:
    return f"{SPEC}/{hub.create_record(M(hub, who), SPEC, {'name': name, **refs(**names)})['id']}"


def made(hub, name: str = "Sales", **names) -> str:
    return approve(hub, written(hub, name, **names), "amara", "rana")


def space(hub, by: str | None, name: str = "CRM") -> str:
    says = {**hub.space_defaults("Space"), "name": name, FIELD: {"reference": by} if by else None}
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
    """A draft may name one that was never in force, to be approved with it (``nova/specification_set.py``); on its own it is not sent."""
    drafted = specs.draft(yard, WORKFLOWS)
    ref = written(yard, workflow_specification=drafted)
    with pytest.raises(Invalid) as no:
        yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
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


# ------------------------------------------------------------------------------------------------ making a space
def test_the_form_of_a_new_space_asks_a_name_and_one_pick(yard):
    ref = made(yard)
    form = specs.browser_form(yard, "rana", "/records/Space/new?kind=Space")
    assert form[FIELD] == [f"{SPEC}/standard"] and "permission_specification" not in form
    page = _get(yard, "rana", "/records/Space/new?kind=Space")
    pick = page[page.find("space-pick"):page.find("It brings the types")]
    assert ref in pick and "Standard" in pick and pick.count('<p class="muted">Pictures') == 2   # under each, the types she reads
    at = specs.send(yard, "rana", "/records/Space", {**form, "name": "CRM", FIELD: [ref]})
    assert schema.ref_of(yard.records.read(*at.removeprefix("/records/").split("/"))[FIELD]) == ref


def test_a_space_s_page_says_the_five(yard):
    at = space(yard, made(yard))
    page = _get(yard, "rana", f"/records/{at}")
    five = page[page.find("space-five"):page.find("</ul>", page.find("space-five"))]
    assert re.findall(r'data-kind="(\w+)"', five) == [SPEC, *specifications.NAMES]


def test_the_page_of_one_says_the_four_and_the_spaces_that_use_it(yard):
    ref = made(yard)
    space(yard, ref)
    page = _get(yard, "rana", f"/records/{ref}")
    for kind in specifications.NAMES:
        assert f"/records/{kind}/standard" in page
    assert "It sets up 1 space." in page


def test_its_form_offers_only_what_is_written_for_the_record_specification(yard):
    records = approve(yard, specs.draft(yard, RECORDS, types=[{"type": "Sketch"}], name="Sketching"))
    flows = approve(yard, specs.draft(yard, WORKFLOWS, record_specification={"reference": records}))
    form = specs.browser_form(yard, "rana", f"/records/{SPEC}/new?record_specification={urllib.parse.quote(records, safe='')}")
    assert form["record_specification"] == [records] and form["workflow_specification"] == [flows]   # the one there is
    assert form["screen_specification"] == [""] and form["permission_specification"] == [""]
    standard = specs.browser_form(yard, "rana", f"/records/{SPEC}/new")
    assert {name: standard[name] for name in FOUR} == {name: [ref] for name, ref in FOUR.items()}


@pytest.mark.parametrize("named, got", [
    ({"permission_specification": "narrow"}, "Sales"),
    ({"permission_specification": f"{PERMS}/standard"}, "standard"),
    ({"record_specification": f"{RECORDS}/standard"}, None),   # two name it
])
def test_code_that_names_one_of_the_three_is_given_the_one_space_specification_that_names_it(yard, named, got):
    narrow = specification(yard, "Narrow", Space={"view": ["everyone"], "create": ["everyone"]})
    ref = made(yard, permission_specification=narrow)
    data = {name: {"reference": narrow if value == "narrow" else value} for name, value in named.items()}
    data = {**yard.space_defaults("Space", data), **data, "name": "CRM"}
    if got is None:
        with pytest.raises(Invalid, match="Several in force name all that is named here"):
            yard.create_record(M(yard, "rana"), "Space", data)
        return
    at = yard.create_record(M(yard, "rana"), "Space", data)
    assert at[FIELD] == {"reference": ref if got == "Sales" else f"{SPEC}/standard"}


def test_an_older_chat_that_names_a_permission_specification_is_taken_the_same_way(yard):
    out = mcp.call_tool(yard, "spaces", yard.member("rana"), "create_space", {"name": "CRM", "permission_specification": f"{PERMS}/standard"})
    assert not out.get("isError"), out
    made_, = [r for r in yard.records.search("Space", limit=None) if r["name"] == "CRM"]
    assert made_[FIELD] == {"reference": f"{SPEC}/standard"}


def test_at_its_approval_open_work_of_whoever_may_not_finish_it_goes_to_others(yard, monkeypatch):
    narrow = specification(yard, "Narrow", Sketch={"view": ["workshop-front-desk"]}, Space={"view": ["workshop-front-desk"]})
    ref = made(yard)
    here = space(yard, ref)
    told = []
    monkeypatch.setattr(yard, "lists_changed", lambda covers, was, now, *a: told.append((covers, was, now)))
    swept = []
    monkeypatch.setattr(yard, "reach_sweep", lambda actor, why: swept.append(why))
    yard.move_record(M(yard, "rana"), ref, approved.DRAFT)
    yard.update_record(M(yard, "rana"), ref, {"permission_specification": {"reference": narrow}})
    yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
    assert told == swept == []
    yard.approve_record(M(yard, "amara"), ref, approved.IN_FORCE)
    assert swept == ["who may do what was changed"]
    lines = lambda r: specifications.says(yard, r)["lines"]   # noqa: E731
    assert told == [(yard.kept_there(here), lines(f"{PERMS}/standard"), lines(narrow))]


def test_a_space_that_is_there_is_given_another_by_one_policy_owner_and_approved_by_another(yard):
    narrow = specification(yard, "Narrow", Space={"view": ["workshop-front-desk"], "create": ["workshop-front-desk"]},
                           Sketch={"view": ["workshop-front-desk"]})
    ref = made(yard, permission_specification=narrow)
    at = space(yard, made(yard, name="Open"))
    was = yard.followed_choice(at)
    page = _get(yard, "rana", f"/records/{at}")
    assert "Change what this space uses" in page and "Standard (as now)" not in page
    assert "Who gains and who loses" in _get(yard, "rana", f"/settings/permissions/of/{at}")
    yard.propose_space_permissions(M(yard, "rana"), at, ref)
    version = lambda: yard.policy_pending(space_choice.KIND, at)["version"]   # noqa: E731
    assert yard.followed_choice(at) == was and specifications.followed(yard, PERMS, yard.records.read(*at.split("/"))) == f"{PERMS}/standard"
    with pytest.raises((Invalid, Denied)):
        yard.approve_policy(M(yard, "rana"), space_choice.KIND, at, version())
    assert "Sales" in _get(yard, "amara", f"/records/{ref}")
    yard.approve_policy(M(yard, "amara"), space_choice.KIND, at, version())
    yard._request_forgets()
    assert yard.followed_choice(at) == ref and specifications.followed(yard, PERMS, yard.records.read(*at.split("/"))) == narrow


def test_a_change_that_waits_is_refused_once_the_one_it_asks_for_names_something_else(yard):
    narrow = specification(yard, "Narrow", Space={"view": ["workshop-front-desk"]}, Sketch={"view": ["workshop-front-desk"]})
    ref = made(yard)
    at = space(yard, made(yard, name="Open"))
    was = yard.followed_choice(at)
    yard.propose_space_permissions(M(yard, "rana"), at, ref)
    yard.move_record(M(yard, "rana"), ref, approved.DRAFT)
    yard.update_record(M(yard, "rana"), ref, {"permission_specification": {"reference": narrow}})
    yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
    yard.approve_record(M(yard, "amara"), ref, approved.IN_FORCE)
    yard._request_forgets()
    with pytest.raises(Invalid, match="names other specifications since this was proposed"):
        yard.approve_policy(M(yard, "amara"), space_choice.KIND, at, yard.policy_pending(space_choice.KIND, at)["version"])
    assert yard.followed_choice(at) == was


def test_the_page_of_a_new_version_says_who_gains_and_loses_once_and_for_each_space_what_work_changes_hands(yard):
    narrow = specification(yard, "Narrow", Space={"view": ["workshop-front-desk"]}, Sketch={"view": ["workshop-front-desk"]})
    flows = approve(yard, specs.draft(yard, WORKFLOWS))
    ref = made(yard)
    at = space(yard, ref)
    yard.move_record(M(yard, "rana"), ref, approved.DRAFT)
    yard.update_record(M(yard, "rana"), ref, {"permission_specification": {"reference": narrow},
                                              "workflow_specification": {"reference": flows}})
    yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
    page = _get(yard, "amara", f"/records/{ref}")
    assert page.count("View sketches:") == 1 and "keep the workflow they have" not in page
    assert "In the spaces that use it" not in page   # no open work there: what changes is said above, once


def test_a_waiting_choice_of_a_space_shows_on_the_page_of_the_one_it_asks_for(yard):
    ref = made(yard)
    at = space(yard, made(yard, name="Open"))
    before = _get(yard, "amara", f"/records/{ref}")
    yard.propose_space_permissions(M(yard, "rana"), at, ref)
    assert space_choice.KIND not in before and space_choice.KIND in _get(yard, "amara", f"/records/{ref}")


def test_a_page_that_asks_for_many_reads_them_at_once_and_says_the_same(yard, monkeypatch):
    spaces = [space(yard, made(yard, name=name), name=name) for name in ("One", "Two", "Three")]
    rows = [yard.records.read(*at.split("/")) for at in spaces]
    alone = [specifications.followed(yard, PERMS, r) for r in rows]
    alone_, together = approved.in_force, approved.in_force_all
    asked, once = [], []
    monkeypatch.setattr(approved, "in_force", lambda hub, ref: asked.append(ref) or alone_(hub, ref))
    monkeypatch.setattr(approved, "in_force_all", lambda hub, tid, ids: once.append(tid) or together(hub, tid, ids))
    with yard.definitions_read_once():
        assert [specifications.followed(yard, PERMS, r) for r in rows] == alone
    assert once == [SPEC] and not [a for a in asked if a.startswith(SPEC)]


def test_read_at_once_each_says_what_it_says_alone(yard):
    ref, gone = made(yard), made(yard, name="Gone")
    yard.move_record(M(yard, "rana"), gone, approved.RETIRED)
    ids = [r["id"] for r in yard.records.search(SPEC, limit=None)]
    assert approved.in_force_all(yard, SPEC, ids) == {f"{SPEC}/{i}": approved.in_force(yard, f"{SPEC}/{i}") for i in ids}


def test_a_space_is_made_while_the_standard_one_is_not_there_yet_and_nobody_may_do_anything_in_it(yard):
    yard.db.records.delete({"_id": f"{SPEC}/standard"})
    yard.db.record_versions.delete({"type": SPEC, "id": "standard"})
    yard._request_forgets()
    at = yard.create_record(M(yard, "rana"), "Space", {**yard.space_defaults("Space"), "name": "CRM"})
    held = yard.records.read("Space", at["id"])
    assert held[FIELD] == {"reference": f"{SPEC}/standard"}
    assert specifications.followed(yard, PERMS, held) == specifications.closed(PERMS)


def test_the_page_of_a_new_one_says_nothing_of_a_change(yard):
    ref = made(yard)
    yard.move_record(M(yard, "rana"), ref, approved.DRAFT)
    assert "What this change does" not in _get(yard, "rana", f"/records/{ref}")
    new = specs.draft(yard, SPEC, "rana", **{name: {"reference": FOUR[name]} for name in ("record_specification", "permission_specification")})
    assert "What this change does" not in _get(yard, "rana", f"/records/{new}")


def test_a_chat_that_reads_a_space_is_told_the_five_and_the_types_it_takes(yard):
    at = space(yard, made(yard))
    got = mcp.call_tool(yard, "core", yard.member("rana"), "read_page", {"what": "space", "of": at})
    assert not got.get("isError"), got
    said = str(got["structuredContent"])
    assert [w for w in ("Space specification", "Record specification", "Permission specification", "Sales", "Pictures") if w not in said] == [], said
