"""A record type is its fields (#783): a type that names no access scheme is closed until a list names somebody, a field may say no
two records have the same, and the form of a type asks for its fields only, keeping what its text says besides."""

import pytest

from nova import remarks
from nova.hub import Denied, Invalid

from conftest import M

NOTE = {"id": "SiteNote", "label": "Site note", "key": "SN", "field": [{"name": "title", "required": True}]}


def _in_force(hub, doc):
    p = hub.propose("type", M(hub, "rana"), remarks.dumps(doc), "")
    hub.approve(M(hub, "amara"), "type", doc["id"], p["version"])
    return hub.record_type(doc["id"])


def test_a_type_that_names_no_scheme_is_closed_until_a_list_names_somebody(hub):
    rt = _in_force(hub, NOTE)
    kind = _in_force(hub, {"id": "RoofNote", "label": "Roof note", "extends": "SiteNote"})
    assert rt.scheme == kind.scheme == "type-SiteNote"
    assert hub.scheme_lists(rt.scheme) == {a: [] for a in hub.scheme_lists(rt.scheme)}
    members = [m for m in hub.members() if m.get("status") == "active"]
    assert members and not [m["id"] for m in members if hub.may_read(m, "SiteNote") or hub.may_create(m, "SiteNote")]
    with pytest.raises(Denied):
        hub.create_record(M(hub, "rana"), "SiteNote", {"title": "Gate latch"})
    group = next(g for g in hub.roles_of("rana") if not hub.role_agents_only(g))
    row = hub.propose_access(M(hub, "rana"), ("scheme", rt.scheme), {"view": [group], "create": [group]})
    hub.approve_policy(M(hub, "amara"), "access", f"scheme:{rt.scheme}", row["version"])
    made = hub.create_record(M(hub, "rana"), "SiteNote", {"title": "Gate latch"})
    assert hub.read_record(M(hub, "rana"), f"SiteNote/{made['id']}")["title"] == "Gate latch"
    outside = [m for m in members if group not in hub.roles_of(m["id"])]
    assert outside and not [m["id"] for m in outside if hub.may_read(m, "SiteNote")]
