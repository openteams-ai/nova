"""A space specification and what it names that was never in force are sent and approved as one (#791). Rana, Amara and Liam are policy
owners, Rana the organization's owner; Noor is not (all invented)."""
import html
import re

import pytest

import specs
from conftest import M, say_access
from nova import approved, schema, specification_set, specifications
from nova.hub import Denied, Invalid, member_ref
from specs import RECORDS, SCREENS, WORKFLOWS
from test_module_added_pages import _get, _post
from test_web import passphrase

SPEC = specifications.SPACE
PERMS = specifications.PERMISSIONS


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def made(hub, who: str = "rana", lines=None, permissions_by: str | None = None, types=("Sketch",), **more) -> dict:
    """A space specification and the four it names, all drafts: by kind."""
    records = specs.draft(hub, RECORDS, who, name="Sales records", types=[{"type": t} for t in types])
    of = {"record_specification": {"reference": records}}
    lines = lines if lines is not None else [{"types": [t], "view": ["everyone"]} for t in ("Space", "Sketch")]
    got = {RECORDS: records, PERMS: specs.draft(hub, PERMS, permissions_by or who, name="Sales permissions", lines=lines, **of),
           WORKFLOWS: specs.draft(hub, WORKFLOWS, who, name="Sales workflows", **of),
           SCREENS: specs.draft(hub, SCREENS, who, name="Sales screens", **of)}
    says = {name: {"reference": got[kind]} for kind, name in specifications.NAMES.items()}
    got[SPEC] = f"{SPEC}/{hub.create_record(M(hub, who), SPEC, {'name': 'Sales', **says, **more})['id']}"
    return got


def seen(hub, ref: str) -> dict:
    return {p: hub._record_digest(hub.records.read(*p.split("/"))) for p in specification_set.waiting(hub, ref)}


def approve(hub, ref: str, who: str = "amara", **more):
    return specification_set.approve(hub, M(hub, who), ref, seen(hub, ref), **more)


def none_in_force(hub, got: dict) -> bool:
    hub._request_forgets()
    return all(specifications.says(hub, r) is None for r in got.values())


def test_the_five_are_sent_and_approved_as_one_in_their_order(yard):
    got = made(yard)
    assert specification_set.send(yard, M(yard, "rana"), got[SPEC])[-1] == got[SPEC]
    assert none_in_force(yard, got)
    done = approve(yard, got[SPEC])
    assert done == [got[k] for k in (RECORDS, PERMS, WORKFLOWS, SCREENS, SPEC)]
    said = specifications.says(yard, got[SPEC])
    assert schema.ref_of(said["record_specification"]) == got[RECORDS]
    assert all(specifications.says(yard, r) for r in got.values()) and specification_set.sent(yard, got[SPEC]) is None


def test_one_that_names_drafts_is_not_sent_or_approved_on_its_own(yard):
    got = made(yard)
    for ref in (got[SPEC], got[WORKFLOWS]):
        with pytest.raises(Invalid) as no:
            yard.move_record(M(yard, "rana"), ref, approved.REVIEW)
        assert "not in force" in "; ".join(no.value.problems)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    with pytest.raises(Invalid) as no:
        yard.approve_record(M(yard, "amara"), got[SPEC], approved.IN_FORCE)
    assert "not in force" in "; ".join(no.value.problems)
    assert none_in_force(yard, got)


def test_who_wrote_the_set_does_not_approve_it(yard):
    got = made(yard)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    with pytest.raises(Denied, match="whoever wrote or sent a part"):
        approve(yard, got[SPEC], "rana")
    assert none_in_force(yard, got)
    approve(yard, got[SPEC], "amara")
    assert specifications.says(yard, got[SPEC])


def test_who_wrote_one_part_approves_none_of_it(yard):
    got = made(yard, permissions_by="amara")
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    for who in ("amara", "rana"):
        with pytest.raises(Denied, match="whoever wrote or sent a part"):
            approve(yard, got[SPEC], who)
    assert none_in_force(yard, got)


def test_who_sent_the_set_does_not_approve_it(yard):
    got = made(yard)
    specification_set.send(yard, M(yard, "amara"), got[SPEC])
    with pytest.raises(Denied, match="whoever wrote or sent a part"):
        approve(yard, got[SPEC], "amara")
    assert none_in_force(yard, got)


def test_only_the_organizations_owner_approves_their_own_alone_and_with_a_reason(yard):
    yard.authz.delete([("organization:main", "owner", member_ref("amara"))])   # Amara stays a policy owner by their group
    assert yard.is_policy_owner(M(yard, "amara")) and not yard.is_organization_owner(M(yard, "amara"))
    got = made(yard, "amara")
    specification_set.send(yard, M(yard, "amara"), got[SPEC])
    with pytest.raises(Denied):
        approve(yard, got[SPEC], "amara", alone="nobody else is in")
    assert none_in_force(yard, got)
    theirs = made(yard)
    specification_set.send(yard, M(yard, "rana"), theirs[SPEC])
    with pytest.raises(Denied):
        approve(yard, theirs[SPEC], "rana")
    approve(yard, theirs[SPEC], "rana", alone="nobody else is in")
    signed = [ev for r in theirs.values() for ev in yard.track.trusted({"subject": r, "action": "record.signed"})]
    assert len(signed) == 5 and all(ev["data"]["alone_reason"] == "nobody else is in" for ev in signed)


def test_one_part_changed_since_it_was_sent_and_none_is_approved(yard):
    got = made(yard)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    read = seen(yard, got[SPEC])
    yard.move_record(M(yard, "rana"), got[RECORDS], approved.DRAFT)
    yard.update_record(M(yard, "rana"), got[RECORDS], {"about": "Other words."})
    yard.move_record(M(yard, "rana"), got[RECORDS], approved.REVIEW)
    with pytest.raises(Denied, match="Sales records changed since it was sent"):
        specification_set.approve(yard, M(yard, "amara"), got[SPEC], read)
    assert none_in_force(yard, got)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    approve(yard, got[SPEC])
    assert specifications.says(yard, got[RECORDS])["about"] == "Other words."


def test_a_part_read_as_it_was_not_is_refused_with_all(yard):
    got = made(yard)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    read = {**seen(yard, got[SPEC]), got[SCREENS]: "another"}
    with pytest.raises(Invalid, match="changed since you read it"):
        specification_set.approve(yard, M(yard, "amara"), got[SPEC], read)
    assert none_in_force(yard, got)


def test_one_part_refused_at_the_last_and_none_is_in_force(yard, monkeypatch):
    got = made(yard)
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    real = yard.move_refusal
    monkeypatch.setattr(yard, "move_refusal", lambda actor, rt, ref, *a, **k: "not this one" if ref == got[SPEC] else real(actor, rt, ref, *a, **k))
    with pytest.raises(Denied, match="not this one"):
        approve(yard, got[SPEC])
    assert none_in_force(yard, got)
    assert all(yard.records.read(*r.split("/"))["status"] == approved.REVIEW for r in got.values())


def test_a_part_that_cannot_be_sent_leaves_every_part_a_draft(yard):
    got = made(yard, lines=[{"types": ["Sketch"], "view": ["everyone"]}])   # nobody could open a space
    with pytest.raises(Invalid):
        specification_set.send(yard, M(yard, "rana"), got[SPEC])
    assert all(yard.records.read(*r.split("/"))["status"] == approved.DRAFT for r in got.values())


def test_who_is_no_policy_owner_neither_sends_nor_approves(yard):
    got = made(yard)
    with pytest.raises(Denied):
        specification_set.send(yard, M(yard, "noor"), got[SPEC])
    specification_set.send(yard, M(yard, "rana"), got[SPEC])
    with pytest.raises(Denied):
        approve(yard, got[SPEC], "noor")
    assert none_in_force(yard, got)


def page(hub, who: str, got: dict) -> str:
    return _get(hub, who, f"/specification-sets/{got[SPEC].partition('/')[2]}")


def test_the_page_says_each_part_and_who_may_do_what_and_approves_all(yard):
    got = made(yard, types=("Sketch", "EquipmentLoan"))
    url = f"/specification-sets/{got[SPEC].partition('/')[2]}"
    assert f'href="{url}"' in _get(yard, "rana", f"/records/{got[SPEC]}")
    first = page(yard, "rana", got)
    assert "Send all for approval" in first
    assert not yard.may_read(M(yard, "rana"), "EquipmentLoan") and "Equipment loans" in first   # every type, whatever the reader is in
    assert _post(yard, "rana", f"{url}/send")[0] == 303
    mine = page(yard, "rana", got)
    assert "Approve all" not in mine.split('id="set-act-h"')[1] and "whoever wrote or sent" in html.unescape(mine).lower()
    said = page(yard, "amara", got)
    for r in got.values():
        assert f'data-part="{r}"' in said
    who = re.search(r'<table class="list set-who".*?</table>', said, re.S).group(0)
    assert "Sketches" in who and ">Create</th>" in who
    assert "Workflows and screens" in said and ">Approve all</button>" in said
    code, _, answer = _post(yard, "amara", f"{url}/approve", _sign_ok="1", passphrase=passphrase(yard, "amara"), **{f"seen:{p}": d for p, d in seen(yard, got[SPEC]).items()})
    assert code == 303 and specifications.says(yard, got[SPEC]), re.sub(r"<[^>]+>", " ", answer[answer.find('role="alert"'):][:400])


def test_the_page_is_not_for_who_may_not_open_a_part(yard):
    got = made(yard)
    say_access(yard, specifications.SCHEME, {k: ["workshop-manager"] for k in ("view", "create", "edit", "delete", "move")})
    code = _post(yard, "noor", f"/specification-sets/{got[SPEC].partition('/')[2]}/send")[0]
    assert code in (403, 404)
    assert all(yard.records.read(*r.split("/"))["status"] == approved.DRAFT for r in got.values())
