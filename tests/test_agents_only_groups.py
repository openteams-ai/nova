"""A group that says ``"agents_only": true`` is held by an agent or a service, never by a person (the other side of
``people_only``). A pack that says both is a problem; the hub refuses a person the group (so the web form and the command
line both do); the people page does not offer it to a person; an agent may be in it; a stored group takes the flag at the next
upgrade; and the group's record and holders follow."""

import argparse
import json
import shutil
import urllib.parse

import pytest

from conftest import M
from nova import cli
from nova import pack as packmod
from nova import clock
from nova.hub import Denied, Hub
import test_agents_apart as boathouse
from test_groups_access import a_yard
from test_old_keys_refused import overlay

WATCH = {"id": "night-watch", "name": "Night watch", "agents_only": True}


def with_watch(doc):
    doc["groups"].append(dict(WATCH))
    doc["groups"].append({"id": "harbour-master", "name": "Harbour master", "people_only": True})


@pytest.fixture
def yard(tmp_path, monkeypatch):
    hub, path = a_yard(tmp_path, monkeypatch, edit=with_watch, types=())
    return hub, path


def _post(app, mid, path, pairs):
    return app.handle("POST", path, {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin",
                                     "content-type": "application/x-www-form-urlencoded"},
                      urllib.parse.urlencode(pairs).encode())


def test_a_group_that_says_agents_only_and_people_only_is_a_pack_problem_and_a_flag_that_is_not_true_or_false_too(tmp_path):
    def both(doc):
        doc["groups"].append({"id": "nobody", "name": "Nobody", "people_only": True, "agents_only": True})
    with pytest.raises(ValueError, match=r"groups: nobody: people_only and agents_only cannot both be true"):
        packmod.load(str(overlay(tmp_path / "a", both)))

    def odd(doc):
        doc["groups"].append({"id": "odd", "name": "Odd", "agents_only": "yes"})
    with pytest.raises(ValueError, match=r"groups: odd: agents_only is true"):
        packmod.load(str(overlay(tmp_path / "b", odd)))
    pack = packmod.load(str(overlay(tmp_path / "c", with_watch)))   # one of them alone is fine
    assert next(g for g in pack.roles if g["id"] == "night-watch")["agents_only"] is True


def test_the_hub_refuses_a_person_an_agents_only_group_and_lets_an_agent_have_it(yard):
    hub, _ = yard
    assert hub.role_agents_only("night-watch") and not hub.role_agents_only("shipwright")
    una = M(hub, "una")
    with pytest.raises(Denied, match=r"Bo Zwicker is a person, and Night watch is for agents only"):
        hub.set_roles(una, "bo", ["shipwright", "night-watch"])
    assert "night-watch" not in M(hub, "bo")["roles"]
    with pytest.raises(Denied, match=r"is a person, and Night watch is for agents only"):
        hub.add_member(una, {"kind": "person", "id": "kit", "name": "Kit Lowe", "roles": ["night-watch"]})
    assert not hub.db.members.get("kit")
    hub.set_roles(una, "yard-agent", ["shipwright", "night-watch"])           # an agent may
    assert "night-watch" in M(hub, "yard-agent")["roles"]
    assert [m["id"] for m in hub.group_members("night-watch")] == ["yard-agent"]
    assert [m["id"] for m in hub.active_holders("night-watch")] == ["yard-agent"]


def test_a_person_in_the_group_before_it_was_marked_does_not_count_as_a_holder(yard):
    hub, _ = yard
    hub.authz.write([("group:night-watch", "member", "member:bo"), ("group:night-watch", "member", "member:yard-agent")])
    assert [m["id"] for m in hub.active_holders("night-watch")] == ["yard-agent"]


def test_the_web_form_refuses_a_person_the_group_and_does_not_offer_it_but_offers_it_to_an_agent(yard):
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    code, _, page = app.handle("GET", "/team/bo", {"cookie": "nova_as=una"}, b"")
    assert code == 200 and b"Change groups" in page and b"Night watch" not in page.split(b"Change groups")[1]
    code, _, page = app.handle("GET", "/team/yard-agent", {"cookie": "nova_as=una"}, b"")
    assert b"Night watch" in page.split(b"Change groups")[1]
    code, _, page = _post(app, "una", "/team/bo/roles", [("roles", "shipwright"), ("roles", "night-watch")])
    assert code in (403, 422) and b"for agents only" in page and "night-watch" not in M(hub, "bo")["roles"]
    code, _, _ = _post(app, "una", "/team/yard-agent/roles", [("roles", "shipwright"), ("roles", "night-watch")])
    assert code == 303 and "night-watch" in M(hub, "yard-agent")["roles"]


def test_the_form_that_adds_a_member_marks_the_group_for_the_script_to_hide_while_a_person_is_chosen(yard):
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    code, _, page = app.handle("GET", "/team/new", {"cookie": "nova_as=una"}, b"")
    assert code == 200 and b"data-agents-only" in page and page.count(b"data-agents-only") == 1
    code, _, page = _post(app, "una", "/team", [("kind", "person"), ("name", "Kit Lowe"), ("id", "kit"),
                                                 ("roles", "night-watch")])
    assert code in (403, 422) and b"for agents only" in page and not hub.db.members.get("kit")


def test_the_command_line_refuses_a_person_the_group_in_the_hubs_words(yard, monkeypatch):
    hub, _ = yard
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    args = argparse.Namespace(sub="groups", id="bo", group=["night-watch"], as_member="una")
    with pytest.raises(Denied, match=r"for agents only"):
        cli.cmd_member(args)
    args = argparse.Namespace(sub="groups", id="yard-agent", group=["night-watch"], as_member="una")
    cli.cmd_member(args)
    assert M(hub, "yard-agent")["roles"] == ["night-watch"]


def test_a_stored_group_takes_the_flag_at_the_next_upgrade_and_loses_its_people(tmp_path, monkeypatch):
    hub, path = a_yard(tmp_path, monkeypatch, types=(), state=True)
    assert not hub.role_agents_only("shipwright")
    una = M(hub, "una")
    doc = json.loads((path / "pack.json").read_text())
    for g in doc["groups"]:
        if g["id"] == "shipwright":
            g["agents_only"] = True
    doc["version"] = str(int(doc.get("version", "1") or "1") + 1)
    (path / "pack.json").write_text(json.dumps(doc, indent=1))
    hub._sync_people_only(una, packmod.load(str(path), run_code=False).roles)
    assert hub.role_agents_only("shipwright") and hub.db.roles.get("shipwright")["agents_only"] == 1
    assert [m["id"] for m in hub.group_members("shipwright")] == ["yard-agent"]       # Bo, a person, is out of it
    assert "shipwright" not in M(hub, "bo")["roles"]
    hub.sync_group_records()
    assert hub.records.read("UserGroup", "shipwright")["agents_only"] is True


# ------------------------------------------------------------------------- a field that picks groups by name
SPACE = {"id": "Room", "label": "Room", "plural": "Rooms", "title": "{name}", "scheme": "logbooks",
         "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                   {"name": "seers", "label": "Groups that may see it", "type": "choice", "list": True,
                    "choices_from": "groups"}]}


def test_a_field_that_takes_its_choices_from_groups_offers_each_by_name_and_refuses_an_id_no_group_has(tmp_path, monkeypatch):
    from nova.web.server import App
    from test_groups_access import LOGBOOK, new_keys

    def edit(doc):
        new_keys(doc)
        with_watch(doc)
    hub, _ = a_yard(tmp_path, monkeypatch, edit=edit, types=(LOGBOOK, SPACE))
    ann = M(hub, "ann")
    made = hub.create_record(ann, "Room", {"name": "Dock", "seers": ["shipwright", "night-watch"]})
    assert sorted(hub.records.read("Room", made["id"])["seers"]) == ["night-watch", "shipwright"]   # stored as group ids
    with pytest.raises(Exception) as refused:
        hub.create_record(ann, "Room", {"name": "Yard", "seers": ["shipwrights"]})
    assert any("Groups that may see it: 'shipwrights' is not one of" in p for p in refused.value.problems)
    app = App(hub, dev=True)
    code, _, page = app.handle("GET", "/records/Room/new", {"cookie": "nova_as=ann"}, b"")
    assert code == 200 and b"Shipwright" in page and b"Night watch" in page and b'value="shipwright"' in page


def test_a_group_for_people_only_is_not_offered_to_an_agent_on_its_page_and_is_refused_it(yard):
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    code, _, page = app.handle("GET", "/team/yard-agent", {"cookie": "nova_as=una"}, b"")
    assert code == 200 and b"Harbour master" not in page.split(b"Change groups")[1] and b"Night watch" in page.split(b"Change groups")[1]
    code, _, page = app.handle("GET", "/team/bo", {"cookie": "nova_as=una"}, b"")
    assert b"Harbour master" in page.split(b"Change groups")[1]
    with pytest.raises(Denied, match=r"for people only"):
        hub.set_roles(M(hub, "una"), "yard-agent", ["shipwright", "harbour-master"])
    code, _, page = app.handle("GET", "/team/new", {"cookie": "nova_as=una"}, b"")
    assert page.count(b"data-people-only") == 2 and page.count(b"data-agents-only") == 1   # Harbour master, and Nova's own Agent sponsors


def test_the_access_of_an_agents_only_group_gets_nothing_a_list_names_for_everyone_even_with_no_members_yet(tmp_path, monkeypatch):
    from test_groups_access import LOGBOOK, new_keys

    def edit(doc):
        new_keys(doc)
        with_watch(doc)
        doc["groups"].append({"id": "idle", "name": "Idle"})
        doc["access"]["schemes"]["logbooks"]["view"] = ["everyone"]
    hub, _ = a_yard(tmp_path, monkeypatch, edit=edit, types=(LOGBOOK,))
    assert hub.group_members("night-watch") == [] and hub.group_members("idle") == []
    view = lambda gid: next(t for t in hub.access_of_group(gid)["types"] if t["id"] == "Logbook")["can"]["view"]
    assert view("idle") is True             # a group with no members is not told to be agents: everyone's lists reach it
    assert view("night-watch") is False     # one that says agents_only is, members or none


# ------------------------------------------------------------------------------------ past-due work of a group of agents only
@pytest.fixture
def late(tmp_path, monkeypatch):
    """The boathouse with the finder's group for agents only, and its step due in a day and passed up to the leads: the work stands
    at that step. Omar is a person the work is not passed up to."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def make():
        path = tmp_path / "boathouse"
        shutil.copytree(boathouse._house_dir(), path)
        doc = json.loads((path / "pack.json").read_text())
        next(g for g in doc["groups"] if g["id"] == "finder")["agents_only"] = True
        doc["groups"].append({"id": "porter", "name": "Porter", "description": "Carries boats."})
        doc["members"].append({"id": "omar", "name": "Omar Lindqvist", "groups": ["porter"]})
        doc["access"]["schemes"]["desk"]["view"].append("porter")
        flow = path / "workflows" / f"{boathouse.FLOW}.json"
        wf = json.loads(flow.read_text())
        step = wf["state"][1]["work"][0]
        step.pop("in_parts")
        step.update(due="1d", escalate_to="lead", context=["record:desk"])
        flow.write_text(json.dumps(wf))
        (path / "pack.json").write_text(json.dumps(doc))
        hub = Hub(None, pack=str(path))
        hub.install(str(path))
        return hub, boathouse.reviewed(hub)
    return make()


def pass_up(hub, item):
    hub.db.items.set(item, {"due_at": "2000-01-01T01:00:00Z", "created_at": "2000-01-01T00:00:00Z"})
    hub.engine.tick(clock.real())
    assert hub.engine.item(item)["escalated"] == 1
    return hub.db.items.find_one({"kind": "notice", "escalates": item})


def test_past_due_work_of_an_agents_only_group_is_taken_and_finished_by_a_person_it_was_passed_up_to_and_no_other(late):
    hub, item = late
    eng, lena, omar = hub.engine, M(hub, "lena"), M(hub, "omar")
    assert eng.eligibility(lena, eng.item(item)) == (False, "the Finder group is for agents only")     # not before it is late
    note = pass_up(hub, item)
    assert eng.eligibility(omar, eng.item(item)) == (False, "the Finder group is for agents only")     # nor one it was not passed to
    with pytest.raises(Denied):
        eng.claim(omar, item)
    taken = eng.take_over(lena, note["_id"])
    assert taken["id"] == item and taken["claimed_by"] == "lena"
    assert "finder" not in M(hub, "lena")["roles"] and [m["id"] for m in hub.active_holders("finder")] == [boathouse.SECOND]
    eng.context(lena, item)
    eng.complete(lena, item, {"summary": "Looked it up by hand."})
    assert hub.db.items.get(item)["step_id"] == "redo"                         # and the work goes on


def test_past_due_work_an_agent_holds_is_taken_off_it_from_the_notice(late):
    hub, item = late
    hub.engine.claim(M(hub, boathouse.SECOND), item)
    note = pass_up(hub, item)
    assert hub.engine.take_over(M(hub, "lena"), note["_id"])["claimed_by"] == "lena"
