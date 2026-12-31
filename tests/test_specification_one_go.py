"""A space specification's parts made from its own form with **New**, and **Start from a copy of** (#791). Rana, Amara and Liam are
policy owners; Noor is not (all invented)."""
import html
import re
import urllib.parse

import pytest

import specs
from conftest import M, say_access
from nova import approved, schema, specification_set, specifications
from nova.hub import Denied, Invalid
from nova.seed import _write, without_credentials
from specs import RECORDS, SCREENS, STD, WORKFLOWS, approve
from test_module_added_pages import _get, _post

SPEC = specifications.SPACE
PERMS = specifications.PERMISSIONS
NEW = f"/records/{SPEC}/new"


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def said(ref_field) -> str:
    return schema.ref_of(ref_field)


def called(hub, kind: str, name: str) -> list[str]:
    return [r["id"] for r in hub.records.search(kind, limit=None) if r.get("name") == name]


def four(**names) -> dict:
    return {"record_specification": STD, "permission_specification": f"{PERMS}/standard", "workflow_specification": "",
            "screen_specification": "", **names}


def where(answer) -> str:
    code, head, page = answer
    assert code == 303, re.sub(r"<[^>]+>", " ", page[page.find('role="alert"'):][:600])
    return {k.lower(): v for k, v in dict(head).items()}["location"]


def test_new_opens_the_form_of_the_kind_and_comes_back_filled_in(yard):
    form = _get(yard, "rana", NEW)
    assert all(f'name="_new" value="{k}"' in form for k in specifications.NAMES)
    to = where(_post(yard, "rana", f"/records/{SPEC}", _new=WORKFLOWS, name="Sales", about="For the counter.", **four()))
    assert to.startswith(f"/records/{WORKFLOWS}/new?") and "for_space=1" in to
    part = _get(yard, "rana", to)
    assert 'value="Sales workflows"' in part and 'name="_for_space" value="1"' in part
    back = where(_post(yard, "rana", f"/records/{WORKFLOWS}", _for_space="1", name="Sales workflows", record_specification=STD))
    assert back == f"{NEW}?draft=1"
    again = _get(yard, "rana", back)
    made = f"{WORKFLOWS}/{called(yard, WORKFLOWS, 'Sales workflows')[0]}"
    assert 'value="Sales"' in again and "For the counter." in again and f'value="{made}" selected' in again


def test_a_record_specification_just_made_is_the_one_the_others_are_written_for(yard):
    where(_post(yard, "rana", f"/records/{SPEC}", _new=RECORDS, name="Sales", **four()))
    where(_post(yard, "rana", f"/records/{RECORDS}", _for_space="1", name="Sales records", offers="listed",
                **{"types": "rows", "types.0.type": "Sketch"}))
    made = f"{RECORDS}/{called(yard, RECORDS, 'Sales records')[0]}"
    assert made in _get(yard, "rana", f"{NEW}?draft=1")
    to = where(_post(yard, "rana", f"/records/{SPEC}", _new=PERMS, name="Sales", **four(record_specification=made)))
    part = _get(yard, "rana", to)
    assert 'value="Sales permissions"' in part
    there = where(_post(yard, "rana", "/settings/permissions", _for_space="1", name="Sales permissions", like=f"{PERMS}/standard",
                        record_specification=made))
    assert f'href="{html.escape(NEW + "?draft=1")}"' in _get(yard, "rana", there) and "Back to Sales" in _get(yard, "rana", there)
    assert there.rsplit("/", 1)[1] in _get(yard, "rana", f"{NEW}?draft=1")


def make_permissions(yard) -> str:
    """Rana's part made with New from the new form of Sales: the page it is filled in on."""
    where(_post(yard, "rana", f"/records/{SPEC}", _new=PERMS, name="Sales", **four()))
    return where(_post(yard, "rana", "/settings/permissions", _for_space="1", name="Sales permissions", like=f"{PERMS}/standard",
                       record_specification=STD))


def forgotten(yard, part: str) -> None:
    """No way back to a form that has been saved, and nothing of it left in the form for a new one."""
    assert yard.db.get_setting(f"{specifications.FORM_DRAFT}rana") is None
    assert "Back to Sales" not in _get(yard, "rana", part)
    assert "Back to Sales" not in _get(yard, "rana", f"/records/{WORKFLOWS}/new?for_space=1")
    empty = _get(yard, "rana", f"{NEW}?draft=1")
    assert 'value="Sales"' not in empty and part.rsplit("/", 1)[1] + '" selected' not in empty


def test_once_the_space_specification_is_made_its_draft_is_forgotten(yard):
    part = make_permissions(yard)
    assert "Back to Sales" in _get(yard, "rana", part)
    made = f"{PERMS}/{part.rsplit('/', 1)[1]}"
    where(_post(yard, "rana", f"/records/{SPEC}", name="Sales", **four(permission_specification=made)))
    forgotten(yard, part)


def test_once_a_space_specification_is_saved_its_draft_is_forgotten(yard):
    rid = yard.create_record(M(yard, "rana"), SPEC, {"name": "Sales", **{k: {"reference": v} for k, v in four().items() if v}})["id"]
    where(_post(yard, "rana", f"/records/{SPEC}/{rid}/edit", _new=PERMS, name="Sales", **four()))
    part = where(_post(yard, "rana", "/settings/permissions", _for_space="1", name="Sales permissions", like=f"{PERMS}/standard",
                       record_specification=STD))
    assert "Back to Sales" in _get(yard, "rana", part)
    other = yard.create_record(M(yard, "rana"), SPEC, {"name": "Trade", **{k: {"reference": v} for k, v in four().items() if v}})["id"]
    where(_post(yard, "rana", f"/records/{SPEC}/{other}/edit", name="Trade", **four()))   # another one saved: it stays
    assert "Back to Sales" in _get(yard, "rana", part)
    made = f"{PERMS}/{part.rsplit('/', 1)[1]}"
    where(_post(yard, "rana", f"/records/{SPEC}/{rid}/edit", name="Sales", **four(permission_specification=made)))
    assert yard.db.get_setting(f"{specifications.FORM_DRAFT}rana") is None and "Back to Sales" not in _get(yard, "rana", part)


@pytest.mark.parametrize("keep", [None, without_credentials])
def test_a_draft_of_the_form_is_in_no_export(yard, tmp_path, keep):
    make_permissions(yard)
    _write(yard.db, tmp_path / "seed", False, keep)   # ``seed save``, and what the organization's page downloads
    held = (tmp_path / "seed" / "settings.jsonl").read_text()
    assert '"organization"' in held and specifications.FORM_DRAFT not in held


def test_new_beside_the_three_says_what_to_do_first(yard):
    code, _, page = _post(yard, "rana", f"/records/{SPEC}", _new=WORKFLOWS, name="Sales", **four(record_specification=""))
    assert code == 422 and "Choose or make the record specification first" in page and 'value="Sales"' in page


def test_new_is_only_for_who_writes_specifications(yard):
    code, _, _ = _post(yard, "noor", f"/records/{SPEC}", _new=WORKFLOWS, name="Sales", **four())
    assert code == 403 and yard.db.get_setting("space_specification_draft:noor") is None


def sales(yard) -> dict:
    """A space specification in force with a record and a permission specification of its own."""
    records = approve(yard, specs.draft(yard, RECORDS, name="Sales records", types=[{"type": "Sketch"}]))
    of = {"record_specification": {"reference": records}}
    lines = [{"types": [t], "view": ["everyone"]} for t in ("Space", "Sketch")]
    perms = approve(yard, specs.draft(yard, PERMS, "rana", name="Sales permissions", lines=lines, **of), "amara", "rana")
    flows = approve(yard, specs.draft(yard, WORKFLOWS, name="Sales workflows", **of))
    says = {"record_specification": {"reference": records}, "permission_specification": {"reference": perms},
            "workflow_specification": {"reference": flows}}
    ref = specs.space_specification(yard, **says)
    return {SPEC: ref, RECORDS: records, PERMS: perms, WORKFLOWS: flows}


def copy(yard, like: str, who: str = "rana", name: str = "Trade", ticked=()) -> str:
    to = where(_post(yard, who, "/specification-sets-copy", **{"from": like, "name": name, **{f"copy:{k}": "1" for k in ticked}}))
    return f"{SPEC}/{to.rsplit('/', 1)[1]}"


def test_a_copy_takes_what_is_ticked_and_shares_the_rest_and_gives_nobody_anything(yard):
    was = sales(yard)
    before = specifications.in_force_of(yard, PERMS)
    ref = copy(yard, was[SPEC], ticked=[PERMS])
    got = yard.records.read(*ref.split("/"))
    perms = said(got["permission_specification"])
    assert perms != was[PERMS] and said(got["record_specification"]) == was[RECORDS]
    assert said(got["workflow_specification"]) == was[WORKFLOWS]
    mine = yard.records.read(*perms.split("/"))
    assert mine["name"] == "Trade permissions" and mine["status"] == got["status"] == approved.DRAFT
    assert mine["lines"] == yard.records.read(*was[PERMS].split("/"))["lines"]
    assert specifications.says(yard, ref) is None and specifications.says(yard, perms) is None
    assert specifications.in_force_of(yard, PERMS) == before
    assert specification_set.parts(yard, ref) == [perms, ref]


def test_a_copy_of_all_of_it_is_written_for_the_copy_of_the_record_specification(yard):
    was = sales(yard)
    ref = copy(yard, was[SPEC], ticked=[RECORDS, PERMS, WORKFLOWS])
    got = yard.records.read(*ref.split("/"))
    records = said(got["record_specification"])
    assert records != was[RECORDS]
    for name in ("permission_specification", "workflow_specification"):
        assert said(yard.records.read(*said(got[name]).split("/"))["record_specification"]) == records
    specification_set.send(yard, M(yard, "rana"), ref)
    seen = {p: yard._record_digest(yard.records.read(*p.split("/"))) for p in specification_set.waiting(yard, ref)}
    specification_set.approve(yard, M(yard, "amara"), ref, seen)
    assert specifications.says(yard, ref)


def test_a_copy_of_the_record_specification_takes_the_others_with_it(yard):
    was = sales(yard)
    have = len(yard.records.search(RECORDS, limit=None))
    code, _, page = _post(yard, "rana", "/specification-sets-copy", **{"from": was[SPEC], "name": "Trade", f"copy:{RECORDS}": "1"})
    assert code == 422 and "needs a copy of the" in page and len(yard.records.search(RECORDS, limit=None)) == have


def test_a_part_the_writer_may_not_open_stays_shared(yard, monkeypatch):
    was = sales(yard)
    pages = __import__("nova.web.records_pages", fromlist=["RecordPages"]).RecordPages
    real = pages._record_closed
    monkeypatch.setattr(pages, "_record_closed", lambda self, me, ref: ref == was[PERMS] or real(self, me, ref))
    form = _get(yard, "rana", f"/specification-sets-copy?from={was[SPEC]}")
    assert f'name="copy:{PERMS}"' not in form and "stays shared" in form
    code, _, page = _post(yard, "rana", "/specification-sets-copy", **{"from": was[SPEC], "name": "Trade", f"copy:{PERMS}": "1"})
    assert code == 422 and "is not one you may copy" in page
    got = yard.records.read(*copy(yard, was[SPEC]).split("/"))
    assert said(got["permission_specification"]) == was[PERMS]


def test_a_copy_is_only_a_policy_owners(yard):
    was = sales(yard)
    code, _, _ = _post(yard, "noor", "/specification-sets-copy", **{"from": was[SPEC], "name": "Trade"})
    assert code == 403 and called(yard, SPEC, "Trade") == []


@pytest.mark.parametrize("kind", [PERMS, WORKFLOWS, SCREENS])
def test_the_create_pages_offer_a_draft_record_specification_to_who_may_open_it(yard, monkeypatch, kind):
    drafted = specs.draft(yard, RECORDS, "rana", name="Trade records", types=[{"type": "Sketch"}])
    path = f"/records/{kind}/new"
    said = _get(yard, "rana", path)
    assert "Trade records (draft)" in said and "A draft is approved together with this one." in said and (drafted in said or urllib.parse.quote(drafted, safe="") in said)
    pages = __import__("nova.web.records_pages", fromlist=["RecordPages"]).RecordPages
    real = pages._record_closed
    monkeypatch.setattr(pages, "_record_closed", lambda self, me, ref: ref == drafted or real(self, me, ref))
    hidden = _get(yard, "rana", path)
    assert "Trade records" not in hidden and drafted not in hidden and urllib.parse.quote(drafted, safe="") not in hidden


def test_a_permission_specification_written_for_a_draft_from_its_own_page_goes_with_the_set(yard):
    drafted = specs.draft(yard, RECORDS, "rana", name="Trade records", types=[{"type": "Sketch"}])
    there = where(_post(yard, "rana", "/settings/permissions", name="Trade permissions", like=f"{PERMS}/standard",
                        record_specification=drafted))
    perms = f"{PERMS}/{there.rsplit('/', 1)[1]}"
    ref = f"{SPEC}/{yard.create_record(M(yard, 'rana'), SPEC, {'name': 'Trade', 'record_specification': {'reference': drafted}, 'permission_specification': {'reference': perms}})['id']}"
    assert specification_set.parts(yard, ref) == [drafted, perms, ref]
