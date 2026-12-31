"""A space that nobody can open (#791, ``nova/closed_spaces.py``): a policy owner chooses a space specification for it from Setup, and another
approves. Rana and Amara are policy owners; Sam and Jo are not (all invented)."""
import re

import pytest

import test_doable_everyday as chat
from conftest import M
from nova import closed_spaces, permission_lines as lines, specifications
from nova.hub import Denied, Hub, NotFound
from nova.space_choice import KIND
from nova.web.server import App
from specs import retire, space_specification
from test_by_space import quote, specification, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - what ``two`` is made in
from test_module_added_pages import _at, _get

SPEC = specifications.SPACE
FIELD = "space_specification"
STANDARD = f"{SPEC}/{specifications.STANDARD}"
SHED = f"{lines.TYPE}/shed"
PEOPLE = ("rana", "amara", "liam", "noor", "sam", "jo")


def of_space(h, ref: str) -> dict:
    return h.records.read(*ref.split("/"))


def names(h, ref: str) -> str:
    return (of_space(h, ref).get(FIELD) or {}).get("reference", "")


def status(h, who: str, path: str) -> int:
    return App(h, dev=False).handle("GET", path, _at(h, who), b"")[0]


# ------------------------------------------------------------------------------------------------ a way out
def no_specification(h, yard):
    h.db.records.set(yard, {"data": {k: v for k, v in h.db.records.find_one({"_id": yard})["data"].items() if k != FIELD}})
    return closed_spaces.NO_SPECIFICATION


def own_one(h, yard):
    """The yard follows a space specification and a permission specification of its own."""
    desk = specification(h, "Desk", Space={"view": ["everyone"], "create": ["everyone"], "edit": ["everyone"]})
    mine = space_specification(h, permission_specification=desk)
    h.propose_space_permissions(M(h, "rana"), yard, mine)
    h.approve_policy(M(h, "amara"), KIND, yard, h.policy_pending(KIND, yard)["version"])
    return mine, desk


def spoil(h, ref: str) -> None:
    """Changed where it is kept, past its signature: it fails its checks and says nothing."""
    rtype, rid = ref.split("/")
    for row in list(h.db.record_versions.find({"type": rtype, "id": rid})):
        h.db.record_versions.set(row["_id"], {"data": {**row["data"], "about": "changed by nobody who signed it"}})


def not_in_force(h, yard):
    mine, _ = own_one(h, yard)
    spoil(h, mine)
    return closed_spaces.NOT_IN_FORCE


def retired(h, yard):
    """One in use cannot be retired, so the yard is made to name one that was."""
    mine = space_specification(h, permission_specification=specification(h, "Old", Space={"view": ["everyone"]}))
    retire(h, mine, by="rana")
    h.db.records.set(yard, {"data": {**h.db.records.find_one({"_id": yard})["data"], FIELD: {"reference": mine}}})
    return closed_spaces.NOT_IN_FORCE


def no_permissions(h, yard):
    _, desk = own_one(h, yard)
    spoil(h, desk)
    return closed_spaces.NO_PERMISSIONS


def refused(call) -> str:
    try:
        call()
    except (Denied, NotFound) as exc:
        return type(exc).__name__
    return "answered"


@pytest.mark.parametrize("close", [no_specification, not_in_force, retired, no_permissions])
def test_a_policy_owner_chooses_for_a_closed_space_and_another_approves(two, close):  # noqa: F811
    h, yard, shed = two
    here = quote(h, "sam", yard, "A secret job")
    why = close(h, yard)
    h = Hub(None, database=h.db) if close is not no_specification else h
    h._defs_reset()
    h._request_forgets()
    key = h.key_of(yard)
    assert [(k, r, w) for k, r, w in closed_spaces.listed(h)] == [(key, yard, why)]
    assert not any(h.may(M(h, who), "view", ref) for who in PEOPLE for ref in (yard, here))
    setup = _get(h, "rana", "/records/Setup/setup")
    part = re.search(r'<section[^>]*id="closed-spaces".*?</section>', setup, re.S).group(0)
    assert "1 space can" in part and key in part and why in part and "The yard" not in part and yard.split("/")[1] not in part
    form = _get(h, "rana", f"/settings/permissions/closed/{key}")
    assert why in form and "The yard" not in form and "A secret job" not in form
    for who in ("sam", "jo"):   # an ordinary member and an editor are told nothing, as before
        assert 'id="closed-spaces"' not in App(h, dev=True).setup_contents(M(h, who))
        assert status(h, who, f"/settings/permissions/closed/{key}") == status(h, who, f"/settings/permissions/of/{yard}") == 403
        assert refused(lambda: h.propose_space_permissions(M(h, who), yard, STANDARD)) == "Denied"
    assert chat.do(h, "rana", "space.permissions", yard, to=STANDARD)["isError"] and h.policy_pending(KIND, yard) is None
    h.propose_space_permissions(M(h, "rana"), yard, STANDARD)
    assert not h.may(M(h, "rana"), "view", yard)   # nothing before the approval
    with pytest.raises(Denied):
        h.approve_policy(M(h, "rana"), KIND, yard, h.policy_pending(KIND, yard)["version"])
    page = _get(h, "amara", f"/records/{STANDARD}")
    assert f"It is the space {key}, which nobody can open" in page and "The yard" not in page and "A secret job" not in page
    h.approve_policy(M(h, "amara"), KIND, yard, h.policy_pending(KIND, yard)["version"])
    assert names(h, yard) == STANDARD and closed_spaces.listed(h) == []
    assert h.may(M(h, "rana"), "view", yard) and bool(h.may(M(h, "sam"), "view", here)) == bool(h.may(M(h, "sam"), "view", shed))


def test_the_organizations_owner_approves_alone_with_a_reason(two):  # noqa: F811
    h, yard, shed = two
    no_specification(h, yard)
    h._defs_reset()
    h.propose_space_permissions(M(h, "rana"), yard, STANDARD)
    version = h.policy_pending(KIND, yard)["version"]
    assert h.is_organization_owner(M(h, "rana"))
    with pytest.raises(Denied):
        h.approve_policy(M(h, "rana"), KIND, yard, version)
    h.approve_policy(M(h, "rana"), KIND, yard, version, alone="the only director")
    assert names(h, yard) == STANDARD


def test_a_space_that_is_open_to_somebody_is_never_listed(two):  # noqa: F811
    h, yard, shed = two
    for says in ({"view": ["document-controller"]}, {}):
        one = space_specification(h, permission_specification=specification(h, f"Few {len(says)}", Space={**says, "view": ["document-controller"]}))
        h.db.records.set(yard, {"data": {**h.db.records.find_one({"_id": yard})["data"], FIELD: {"reference": one}}})
        h._defs_reset()
        assert closed_spaces.listed(h) == []
        assert status(h, "rana", f"/settings/permissions/closed/{h.key_of(yard)}") == 404
