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


def approve_type(hub, lines_):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    version = hub.propose("type", rana, BERTH, "Berths")["version"]
    hub.set_type_lines(rana, "Berth", version, lines_)
    said = hub.impact("type", "Berth", version)
    hub.approve(amara, "type", "Berth", version)
    return said


def test_a_new_type_is_approved_with_who_may_do_what_with_it(yard):
    said = approve_type(yard, {"view": ["everyone"], "create": ["document-controller"]})
    assert "written in Standard as you approve it" in said[0] and "view Everyone" in said[0]
    assert line(yard, "Berth")["view"] == ["everyone"] and line(yard, "Berth")["create"] == ["document-controller"]


def test_a_new_type_nothing_is_said_of_is_closed_and_a_group_that_is_not_here_is_refused(yard):
    rana = M(yard, "rana")
    version = yard.propose("type", rana, BERTH, "Berths")["version"]
    with pytest.raises(Invalid, match="no group"):
        yard.set_type_lines(rana, "Berth", version, {"view": ["nobody-here"]})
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
