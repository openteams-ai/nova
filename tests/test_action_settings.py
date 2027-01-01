"""An action is given the organization's settings that its definition names (#770), as ``input["organization"]``: fields of a settings form and no
other, never one its form marks secret."""
import json

import pytest

from conftest import M, set_access
from nova import actions, pack as packmod
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _world

CODE = """def run(input):
    return {'output': {'said': repr(input.get('organization'))}}
"""
SETTINGS = [{"key": "dock", "label": "Dock work", "fields": [
    {"name": "berths", "label": "Berths", "kind": "number"}, {"name": "tide", "label": "Tide words", "kind": "words"},
    {"name": "harbour", "label": "Harbour", "kind": "text"}, {"name": "gate_code", "label": "Gate code", "kind": "text", "secret": True}]}]
TABLE = {"berths": 4, "tide": ["high"], "harbour": "Sydney", "gate_code": "8812", "unlisted": "kept back"}


def naming(*names, **over):
    doc = {"id": "look", "title": "Look at the dock", "record": "Audit", "organization": list(names),
           "output": [{"name": "said", "type": "string"}], "code": CODE}
    return json.dumps({**doc, **over})


@pytest.fixture
def world(hub, monkeypatch):
    refs = _world(hub)
    hub.pack.settings = packmod.settings_schema(SETTINGS, "the organization")
    monkeypatch.setitem(hub.pack.organization, "dock", TABLE)
    hub.db.set_setting("organization", {**(hub.db.get_setting("organization", {}) or {}), "dock": TABLE})
    return hub, refs


def run_it(hub, refs):
    flow = {"id": "see", "title": "See", "record": "Audit", "trigger": {}, "start": {"to": "done", "do": [
        {"id": "look", "title": "Look", "action": "own.look", "on_fail": "failed"}]},
        "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}
    in_force(hub, json.dumps(flow))
    set_access(hub, "see", start=M(hub, "liam")["roles"])
    run = hub.engine.run(hub.engine.start(M(hub, "liam"), "see", record=refs["audit_cove"])["id"])
    return run, run["steps"]["look"]


def test_it_is_given_the_settings_it_names_and_no_other(world):
    hub, refs = world
    approved(hub, naming("dock.berths", "dock.harbour"))
    run, st = run_it(hub, refs)
    assert st["state"] == "done", st
    assert run["ctx"]["look"]["said"] == "{'dock': {'berths': 4, 'harbour': 'Sydney'}}"


def test_one_asked_as_a_start_s_check_is_given_them_too(world):
    hub, refs = world
    code = "def run(input):\n    return {'ok': False, 'message': repr(input.get('organization'))}\n"
    approved(hub, naming("dock.berths", code=code, output=[]))
    flow = {"id": "see", "title": "See", "record": "Audit", "trigger": {"start_check": "look"}, "start": {"to": "done"},
            "state": [{"id": "done", "label": "Done", "terminal": True}]}
    in_force(hub, json.dumps(flow))
    assert hub.start_refusal(hub.workflow("see")[0], M(hub, "liam"), refs["audit_cove"], None, {}) == "{'dock': {'berths': 4}}"


def test_one_that_names_none_is_given_none(world):
    hub, refs = world
    approved(hub, naming())
    run, _ = run_it(hub, refs)
    assert run["ctx"]["look"]["said"] == "None"


def test_a_setting_its_form_marks_secret_cannot_be_named_whatever_it_is_called(world):
    hub, _ = world
    a_problem(problems(hub, naming("dock.gate_code")), "its settings form marks it secret")


@pytest.mark.parametrize("name, says", [("dock.unlisted", "no field of a settings form"), ("yard.berths", "no field of a settings form"),
                                        ("organization.name", "no field of a settings form"), ("dock", "is not a setting written as")])
def test_only_a_field_a_settings_form_declares_is_named(world, name, says):
    a_problem(problems(world[0], naming(name)), says)


def test_a_field_marked_secret_since_the_approval_stops_the_run(world):
    hub, refs = world
    approved(hub, naming("dock.harbour"))
    marked = [{**SETTINGS[0], "fields": [{**f, "secret": True} if f["name"] == "harbour" else f for f in SETTINGS[0]["fields"]]}]
    hub.pack.settings = packmod.settings_schema(marked, "the organization")
    _, st = run_it(hub, refs)
    assert st["state"] == "failed" and "marks it secret" in st["error"] and "Sydney" not in st["error"], st


def test_the_approver_signs_which_settings_and_the_history_holds_none_of_them(world):
    hub, refs = world
    proposed = hub.propose_action(M(hub, "jo"), naming("dock.harbour"))
    hub.approve_action(M(hub, "rana"), "look", proposed["version"])
    signed = hub.db.events.find_one({"subject": "action:look", "signature": {"$ne": None}}, sort=[("seq", -1)])
    assert "Harbour of Dock work (dock.harbour)" in json.dumps(signed["data"])
    page = hub.action("look")[0]
    assert page.organization_in_words(hub) == "Harbour of Dock work (dock.harbour)"
    approved(hub, naming("dock.harbour", code="def run(input):\n    return {}\n"))
    run, st = run_it(hub, refs)
    assert st["state"] == "done", st
    assert "Sydney" not in json.dumps([e for e in hub.db.events.find({"run_id": run["id"]})], default=str)


def test_a_form_marks_a_secret_with_true_or_false():
    with pytest.raises(ValueError, match="secret is true or false"):
        packmod.settings_schema([{"key": "dock", "label": "x", "fields": [{"name": "a", "label": "A", "secret": "yes"}]}], "the organization")


def test_the_page_says_which_settings_it_is_given(world):
    from nova.web.server import App
    hub, _ = world
    approved(hub, naming("dock.harbour"))
    body = App(hub, dev=True).handle("GET", "/actions/look", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert "Harbour of Dock work (dock.harbour)" in body


def test_the_editor_keeps_the_settings_it_names(world):
    from nova.web.server import App
    hub, _ = world
    source = App(hub, dev=True)._source_of({"id": "look", "title": "Look", "record": "Audit", "organization": "dock.berths, dock.harbour", "code": CODE})
    assert actions.parse(source).organization == ["dock.berths", "dock.harbour"]
