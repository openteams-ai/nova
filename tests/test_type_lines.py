"""Making a record type asks who may do what with it, and that is approved with the type (#782)."""
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M, dms_org
from nova import permission_lines as lines
from nova.hub import Invalid
from nova.web.server import App
from test_module_added_pages import _at, _get


@pytest.fixture
def yard(hub):
    """The test organization, with two policy owners."""
    dms_org(hub)
    return hub


def line(hub, t: str) -> dict:
    [found] = [x for x in lines.in_force(hub, lines.STANDARD) if t in x["types"]]
    return {a: found[a] for a in lines.SUGGESTED}


BERTH = ('{"id": "Berth", "key": "BRTH", "label": "Berth", "plural": "Berths", "title": "{name}", "extends": "Record",'
         ' "field": [{"name": "name", "type": "string", "required": true}]}')


def approve_type(hub, lines_, source=BERTH):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    version = hub.propose("type", rana, source, "Berths", lines=lines_)["version"]
    said = hub.impact("type", "Berth", version)
    hub.approve(amara, "type", "Berth", version)
    return said


def test_a_new_type_is_approved_with_who_may_do_what_with_it(yard):
    said = approve_type(yard, {"view": ["everyone"], "create": ["document-controller"]})
    assert "written in Standard as you approve it" in said[0] and "view Everyone" in said[0]
    assert line(yard, "Berth")["view"] == ["everyone"] and line(yard, "Berth")["create"] == ["document-controller"]


def test_a_new_type_nothing_is_said_of_is_closed_and_a_group_that_is_not_here_is_refused(yard):
    rana = M(yard, "rana")
    with pytest.raises(Invalid, match="there is no group nobody-here"):
        yard.propose("type", rana, BERTH, "Berths", lines={"view": ["nobody-here"]})
    version = yard.propose("type", rana, BERTH, "Berths")["version"]
    yard.approve(M(yard, "amara"), "type", "Berth", version)
    assert not any(line(yard, "Berth").values()) and not yard.may(rana, "view", "Berth")


def test_the_form_that_makes_a_type_asks_and_sends_it(yard):
    page = _get(yard, "rana", "/define/types/new")
    assert "Who may do what with its records" in page and "closed to everybody" in page
    empty = json.dumps({a: [] for a in lines.SUGGESTED}, sort_keys=True)
    sent = [("source", BERTH), ("note", "Berths"), ("line.new.was", empty), ("line.new.view", "everyone")]
    code, _, said = App(yard, dev=True).handle("POST", "/define/types/propose",
                                               _at(yard, "rana", **{"content-type": "application/x-www-form-urlencoded"}), urlencode(sent).encode())
    assert code == 303, re.sub(r"<[^>]+>|\s+", " ", said.decode().split("<main", 1)[-1])[:600]
    [row] = yard.db[yard.KINDS["type"][0]].find({yard.KINDS["type"][1]: "Berth"})
    assert row["lines"]["view"] == ["everyone"] and row["lines"]["create"] == []
    assert "written in Standard as you approve it" in _get(yard, "amara", "/define/types/Berth")


def waiting(hub, version: int) -> dict:
    return hub.db.type_versions.find_one({"type_id": "Berth", "version": version})


def event(hub, action: str, version: int) -> dict:
    [ev] = hub.track.trusted({"subject": "type:Berth", "action": action, "data.version": version})
    return ev


def test_who_may_do_what_is_fixed_once_the_type_waits_and_is_signed_with_it(yard):
    rana, amara = M(yard, "rana"), M(yard, "amara")
    said = {"view": ["everyone"]}
    version = yard.propose("type", rana, BERTH, "Berths", lines=said)["version"]
    assert event(yard, "type.proposed", version)["data"]["lines"] == said
    with pytest.raises(Invalid, match="withdrawn and proposed again"):
        yard.set_type_lines(rana, "Berth", version, {"view": ["everyone"], "delete": ["everyone"]})
    yard.db.type_versions.update({"type_id": "Berth", "version": version}, {"$set": {"lines": {"delete": ["everyone"]}}})
    with pytest.raises(Invalid, match="not as it was proposed"):
        yard.approve(amara, "type", "Berth", version)
    assert yard.record_type("Berth") is None
    yard.db.type_versions.update({"type_id": "Berth", "version": version}, {"$set": {"lines": said}})
    yard.approve(amara, "type", "Berth", version)
    assert event(yard, "type.approved", version)["data"]["signed"]["lines"] == said


def test_a_draft_s_lines_may_change_and_go_with_it_when_it_is_sent(yard):
    rana = M(yard, "rana")
    version = yard.keep_draft(rana, "type", BERTH, "Berths")["version"]
    yard.set_type_lines(rana, "Berth", version, {"view": ["document-controller"]})
    yard.set_type_lines(rana, "Berth", version, {"view": ["everyone"]})
    yard.send_draft(rana, "type", "Berth", version)
    assert waiting(yard, version)["lines"] == event(yard, "type.proposed", version)["data"]["lines"] == {"view": ["everyone"]}


def test_what_standard_s_form_refuses_is_refused_at_the_proposal_and_at_the_approval(yard):
    rana = M(yard, "rana")
    with pytest.raises(Invalid, match="there is no group nobody-here"):
        yard.propose("type", rana, BERTH, "Berths", lines={"view": ["nobody-here"]})
    named = {g for x in lines.in_force(yard, lines.STANDARD) for a in lines.SUGGESTED if isinstance(x.get(a), list) for g in x[a]}
    spare = sorted(set(yard.group_names()) - named - {"everyone"})[0]   # a group no line of Standard names: a named one stays sayable
    version = yard.propose("type", rana, BERTH, "Berths", lines={"view": [spare]})["version"]
    yard.db.roles.delete({"_id": spare})
    yard._defs_reset()
    with pytest.raises(Invalid, match=f"there is no group {spare}"):
        yard.approve(M(yard, "amara"), "type", "Berth", version)


def test_whoever_edits_a_space_still_limits_it_when_its_line_is_chosen(yard):
    approve_type(yard, {"view": ["everyone"]}, BERTH.replace('"extends": "Record"', f'"extends": "Space"'))
    [found] = [x for x in lines.in_force(yard, lines.STANDARD) if "Berth" in x["types"]]
    assert found["limit"] == lines.SPACES_LIMIT
