"""Groups, and access as lists of groups (docs/plans/groups-and-access.md, phase 1: the engine).

A role is a group of the same id and an access class a scheme of the same id; a scheme lists the groups that may view, create,
edit, delete and move the records of the types that name it, a workflow lists who may start it and who may take each exit, and
the organization lists who holds each of its powers. These tests write the new keys (``groups``, ``schemes``, ``members[].groups``,
``access``, a type's ``scheme``) on a copy of the test boatyard (tests/packs/neutral) and hold the one checker, ``Hub.allowed``, to
them. (The older keys are not read: tests/test_old_keys_refused.py.)

The boatyard has four roles (yard-lead, shipwright, dock-office, online-desk), two access classes (berths, yardwork) and one
workflow (yard-job: estimating, then the dock office agrees it, then a shipwright does it). The tests add groups and members of
their own, each in one list only, so a list that works is seen working for exactly the member it names.
"""

import json
import shutil
from pathlib import Path

import pytest

from conftest import M, quiet, scheme_delete
from nova import authz
from nova import pack as packmod
from nova import permission_lines, schema, setup_space, specifications
from nova.authz import AUTHZ_MODEL_DSL, IMPLIED, LocalAuthorizer, model_json, newer
from nova.drawings import DRAWING_SCHEME
from nova.groups import SPONSORS
from nova.hub import Denied, Hub, Invalid
from test_core_is_neutral import NEUTRAL

LATER = {DRAWING_SCHEME, specifications.SCHEME}   # Nova's own schemes that no older Nova had (#511, #577): everyone may write what is in them

ACTIONS = ("view", "create", "edit", "delete", "move")

LOGBOOK = {
    "id": "Logbook", "label": "Logbook entry", "plural": "Logbook entries", "scheme": "logbooks", "strict": True,
    "title": "{note}",
    "field": [{"name": "note", "label": "Note", "type": "string", "required": True},
              {"name": "state", "label": "State", "type": "choice", "choices": ["open", "closed", "set-aside"],
               "required": True}],
    "lifecycle": {"terminal": ["set-aside"], "field": "state", "initial": "open", "gone": ["set-aside"],
                  "transition": [{"from": ["open"], "to": "closed", "label": "Close"},
                                 {"from": ["open", "closed"], "to": "set-aside", "label": "Put aside"}]},
}
SECRET = {"id": "SecretLogbook", "extends": "Logbook", "label": "Private entry", "plural": "Private entries",
          "scheme": "private-logbooks"}


def new_keys(doc: dict) -> None:
    """The boatyard with the new keys added: six groups (one for each action, one for all), a member in each, two schemes
    of its own, and lists for them."""
    doc["groups"] += [{"id": f"can-{a}", "name": f"Can {a}"} for a in (*ACTIONS, "all")] + [
        {"id": "keepers", "name": "Keepers"}, {"id": "gate-keepers", "name": "Gate keepers"}]
    doc["schemes"] += [{"id": "logbooks", "name": "Logbooks"}, {"id": "private-logbooks", "name": "Private logbooks"}]
    doc["members"] += [{"id": who, "name": name, "groups": [f"can-{a}"]}
                       for who, name, a in (("vic", "Vic Hart", "view"), ("cass", "Cass Bruce", "create"),
                                            ("eli", "Eli Munro", "edit"), ("dee", "Dee Rowe", "delete"),
                                            ("max", "Max Pye", "move"), ("ann", "Ann Lowe", "all"))]
    doc["access"]["schemes"].update({
        "logbooks": {a: [f"can-{a}", "can-all"] for a in ACTIONS},
        "private-logbooks": {"view": ["keepers"], "edit": ["keepers"], "create": ["keepers"], "delete": ["keepers"],
                             "move": ["keepers"]}})


def a_yard(tmp_path, monkeypatch, edit=None, types=(LOGBOOK, SECRET), state=False):
    """A copy of the boatyard with ``edit(doc)`` applied to its pack.json and ``types`` added, installed."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    doc = json.loads((path / "pack.json").read_text())
    if edit:
        edit(doc)
    (path / "pack.json").write_text(json.dumps(doc, indent=1))
    for t in types:
        (path / "types" / f"{t['id']}.json").write_text(json.dumps(t))
    hub = Hub(tmp_path / "state" if state else None, pack=str(path))
    hub.install(str(path))
    return hub, path


def rewrite(path: Path, edit) -> None:
    doc = json.loads((path / "pack.json").read_text())
    edit(doc)
    doc["version"] = str(int(doc.get("version", "1") or "1") + 1)
    (path / "pack.json").write_text(json.dumps(doc, indent=1))


def raw_tuples(hub) -> set[tuple]:
    """The tuples as stored, whatever their names: the authorizer's own reading renames what is asked."""
    return {(r["object"], r["relation"], r["subject"]) for r in hub.db.tuples.find({})}


# ------------------------------------------------------------------------------------------------------ the model
def test_the_model_has_groups_schemes_workflows_exits_and_the_organization_and_no_roles_or_data_classes():
    types = {t["type"]: t for t in model_json()["type_definitions"]}
    assert set(types) == {"member", "group", "organization", "scheme", "workflow", "exit", "channel"}
    assert set(types["scheme"]["relations"]) == {"viewer", "creator", "editor", "deleter", "mover", "commenter", "limiter"}
    assert set(types["organization"]["relations"]) == {"owner", "policy_owner", "member_admin", "break_glass"}
    for rel in ("viewer", "creator", "editor", "deleter", "mover", "commenter", "limiter"):   # each takes a member or a group's members
        assert {"type": "group", "relation": "member"} in types["scheme"]["metadata"]["relations"][rel]["directly_related_user_types"]
    assert set(types["exit"]["relations"]) == {"taker"} and set(types["workflow"]["relations"]) == {"starter"}
    for rel in ("policy_owner", "member_admin", "break_glass"):
        assert {"type": "group", "relation": "member"} in types["organization"]["metadata"]["relations"][rel]["directly_related_user_types"]
    assert "type role" not in AUTHZ_MODEL_DSL and "data_class" not in AUTHZ_MODEL_DSL and "type group" in AUTHZ_MODEL_DSL
    assert set(IMPLIED[("scheme", "viewer")]) == {"creator", "editor", "deleter", "mover", "commenter"}   # viewing is implied by the rest, but for limiting


def test_every_relation_of_the_model_is_one_the_local_authorizer_walks(hub):
    a = hub.authz
    a.write([("group:crew", "member", "member:x"), ("scheme:s", "mover", "group:crew#member"),
             ("exit:w/e", "taker", "group:crew#member"), ("workflow:w", "starter", "group:crew#member")])
    assert a.check("member:x", "mover", "scheme:s") and a.check("member:x", "viewer", "scheme:s")   # a mover views
    assert not a.check("member:x", "editor", "scheme:s")
    assert a.check("member:x", "taker", "exit:w/e") and a.check("member:x", "starter", "workflow:w")
    assert not a.check("member:x", "taker", "exit:w/other")
    assert not a.check("member:x", "mover", "scheme:s", frozenset({"group:crew"}))   # a group nothing defines grants nothing


# ------------------------------------------------------------------------------- what was stored as roles and classes
def test_a_tuple_written_under_the_older_names_is_the_tuple_it_became():
    assert newer(("role:ops", "assignee", "member:x")) == [("group:ops", "member", "member:x")]
    assert newer(("data_class:logs", "reader", "role:ops#assignee")) == [("scheme:logs", "viewer", "group:ops#member")]
    assert newer(("data_class:logs", "writer", "role:ops#assignee")) == [   # a writer did everything but only view
        ("scheme:logs", rel, "group:ops#member") for rel in ("editor", "creator", "mover", "deleter")]
    assert newer(("organization:main", "policy_owner", "role:ops#assignee")) == [("organization:main", "policy_owner", "group:ops#member")]
    assert newer(("workflow:w", "starter", "member:x")) == [("workflow:w", "starter", "member:x")]


def test_code_that_writes_or_asks_under_the_older_names_gets_no_translation(hub):
    """A tuple is stored and asked as it is named: ``role:`` and ``data_class:`` are not types of the model any more."""
    hub.authz.write([("role:ghost", "assignee", "member:zed")])
    assert ("role:ghost", "assignee", "member:zed") in raw_tuples(hub) and not hub.authz.read(obj="group:ghost")
    assert not hub.authz.check("member:zed", "writer", "data_class:ledger")
    hub.authz.delete([("role:ghost", "assignee", "member:zed")])
    assert not [t for t in raw_tuples(hub) if t[0] == "role:ghost"]


def test_a_database_with_role_and_data_class_tuples_is_written_again_as_groups_and_schemes_when_the_hub_opens(tmp_path, monkeypatch):
    def extra(doc):
        doc["access"]["schemes"]["yardwork"]["view"] = ["everyone"]
    hub, path = a_yard(tmp_path, monkeypatch, extra, types=(), state=True)
    now = raw_tuples(hub)
    assert ("scheme:yardwork", "viewer", "group:everyone#member") in now and ("group:shipwright", "member", "member:bo") in now
    assert ("scheme:yardwork", "editor", "group:shipwright#member") in now and ("organization:main", "policy_owner", "group:yard-lead#member") in now
    # the database as an older Nova left it: the same tuples under the names it knew (what came later, it had no entry for)
    older: set[tuple] = set()
    had = {t for t in now if t[0].removeprefix("scheme:") not in LATER}
    for obj, rel, sub in had:
        if obj.startswith("group:") or obj.startswith("scheme:") or sub.startswith("group:"):
            if sub.startswith("group:"):
                sub = "role:" + sub[6:-7] + "#assignee"
            if obj.startswith("group:"):
                older.add(("role:" + obj[6:], "assignee", sub if not sub.startswith("role:") else sub))
            elif obj.startswith("scheme:"):
                if rel == "viewer":
                    older.add(("data_class:" + obj[7:], "reader", sub))
                elif rel == "editor":
                    older.add(("data_class:" + obj[7:], "writer", sub))
            else:
                older.add((obj, rel, sub))
        else:
            older.add((obj, rel, sub))
    for t in had:
        hub.db.tuples.delete({"_id": f"{t[0]}#{t[1]}@{t[2]}"})
    for obj, rel, sub in older:
        hub.db.tuples.update({"_id": f"{obj}#{rel}@{sub}"}, {"$setOnInsert": {"object": obj, "relation": rel, "subject": sub}}, upsert=True)
    stored = raw_tuples(hub)
    assert any(t[0].startswith("data_class:") for t in stored) and any(t[0].startswith("role:") for t in stored)
    assert any(t[2].startswith("role:") for t in stored)

    again = Hub(tmp_path / "state")   # opening it is the upgrade
    assert raw_tuples(again) == now
    assert again.can(again.member("bo"), "editor", "scheme:yardwork") and again.may_write(again.member("bo"), "Job")
    assert again.is_policy_owner(again.member("una"))
    assert LocalAuthorizer(again.db).rename_object_type("role", "group", authz.OLDER_NAMES["role"][1]) == 0   # nothing left to move
    assert raw_tuples(Hub(tmp_path / "state")) == now   # and once more: idempotent


def test_the_openfga_authorizer_writes_and_asks_in_the_new_names_as_given():
    """No server here: the authorizer's calls are caught. A tuple reaches the server as it is named, and a check is asked of
    the relation it names."""
    sent = []

    class Caught(authz.OpenFGAAuthorizer):
        def _call(self, method, path, body=None):
            sent.append((path.rsplit("/", 1)[-1], body))
            return {"allowed": True} if path.endswith("/check") else {}

        def _exists(self, t):
            return False
    fga = Caught("http://fga.invalid", "store", "model")
    fga.write([("group:ops", "member", "member:x"), ("scheme:logs", "editor", "group:ops#member")])
    keys = [k for (_, body) in sent for k in body["writes"]["tuple_keys"]]
    assert {"object": "group:ops", "relation": "member", "user": "member:x"} in keys
    assert {"object": "scheme:logs", "relation": "editor", "user": "group:ops#member"} in keys
    sent.clear()
    assert fga.check("member:x", "editor", "scheme:logs")
    assert sent[-1][1]["tuple_key"] == {"user": "member:x", "relation": "editor", "object": "scheme:logs"}


def test_a_hub_that_pinned_its_pack_before_access_pins_it_from_the_files_it_was_signed_from(tmp_path, monkeypatch):
    hub, path = a_yard(tmp_path, monkeypatch, new_keys, state=True)
    cfg = hub.db.get_setting("pack_config")
    assert cfg["access"]["schemes"]["logbooks"]["view"] == ["can-view", "can-all"]
    cfg.pop("access")
    hub.db.set_setting("pack_config", cfg)
    again = Hub(tmp_path / "state")
    assert again.pack.access == hub.pack.access and again.pack_problem is None
    assert again.db.get_setting("pack_config")["access"] == hub.pack.access


# --------------------------------------------------------------------------------------------------- the new keys
def test_groups_schemes_and_members_groups_are_read(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    assert {"can-view", "keepers", "yard-lead"} <= {r["id"] for r in hub.roles()}
    assert {"logbooks", "private-logbooks", "berths"} <= hub.data_class_ids()
    assert hub.member("vic")["roles"] == ["can-view"] and hub.member("ann")["roles"] == ["can-all"]
    assert hub.db.roles.get("can-edit")["name"] == "Can edit"
    assert hub.db.data_classes.get("logbooks")["name"] == "Logbooks"
    assert hub.class_of("Logbook") == "logbooks" and hub.record_type("Logbook").scheme == "logbooks"
    assert hub.pack.access["schemes"]["logbooks"]["edit"] == ["can-edit", "can-all"]
    assert hub.db.get_setting("pack_config")["access"] == hub.pack.access   # pinned with the rest of what is in force


def test_the_new_keys_are_checked_where_the_pack_is_read(tmp_path, monkeypatch):
    tried = []

    def bad(change, match):
        def edit(doc):
            new_keys(doc)
            change(doc)
        tried.append(match)
        with pytest.raises(ValueError, match=match):
            a_yard(tmp_path / f"try-{len(tried)}", monkeypatch, edit)
    bad(lambda d: d["access"]["schemes"]["logbooks"].update(view=["no-such-group"]), "there is no group 'no-such-group'")
    bad(lambda d: d["access"]["schemes"].update(nowhere={"view": ["can-view"]}), "there is no scheme 'nowhere'")
    bad(lambda d: d["access"]["schemes"]["logbooks"].update(erase=["can-all"]), "lists for view, create, edit, delete, move")
    bad(lambda d: d["access"].update(organization={"policy_owner": ["everyone"]}), "'everyone' may not hold a power")
    bad(lambda d: d["groups"].append({"id": "everyone"}), "'everyone' is every person")
    bad(lambda d: d["access"].update(extra={}), "access holds schemes, workflows, organization")
    bad(lambda d: d["access"].update(workflows={"yard-job": {"exits": {"drop": "can-all"}}}), "a list of group ids")


def test_a_module_may_declare_schemes_and_groups_but_the_lists_are_the_organizations():
    doc = {"groups": [{"id": "g"}], "schemes": [{"id": "s", "name": "S"}], "access": {"organization": {}}}
    assert packmod.access_keys(doc, "module", "the module m")[-1].endswith("which a module or connector names none of")
    assert packmod.access_keys({k: v for k, v in doc.items() if k != "access"}, "module", "the module m") == []
    assert packmod.member_rows({"members": [{"id": "x", "groups": ["a", "b"]}]}) == [{"id": "x", "roles": ["a", "b"]}]   # as Nova holds them


# ---------------------------------------------------------------------------------------- the five lists of a scheme
def test_each_of_the_five_type_lists_lets_exactly_the_groups_it_names(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    who = {"view": "vic", "create": "cass", "edit": "eli", "delete": "dee", "move": "max", "all": "ann"}
    for action in ACTIONS:
        named = {who[action], "ann"}
        got = {m for m in who.values() if hub.allowed(M(hub, m), action, ("type", "Logbook"))}
        if action == "view":   # viewing is implied by every other list: whoever may do something to a record may see it
            assert got == set(who.values()), action
        else:
            assert got == named, action
    # the same lists through the functions everything else asks
    assert hub.may_read(M(hub, "dee"), "Logbook") and not hub.may_write(M(hub, "dee"), "Logbook")
    assert hub.may_write(M(hub, "eli"), "Logbook") and not hub.may_move(M(hub, "eli"), "Logbook")
    assert hub.may_create(M(hub, "cass"), "Logbook") and not hub.may_create(M(hub, "eli"), "Logbook")
    assert hub.may_move(M(hub, "max"), "Logbook") and hub.may_delete(M(hub, "dee"), "Logbook")
    assert not hub.allowed(M(hub, "una"), "view", ("type", "Logbook"))   # a yard lead is in none of its lists
    with pytest.raises(Denied, match="Vic Hart may not"):
        hub.require_allowed(M(hub, "vic"), "edit", ("type", "Logbook"), "write logbook entries")
    hub.require_allowed(M(hub, "eli"), "edit", ("type", "Logbook"), "write logbook entries")
    with pytest.raises(ValueError):
        hub.allowed(M(hub, "eli"), "erase", ("type", "Logbook"))


def test_an_agent_holds_what_the_groups_give_it_and_a_web_agent_no_write_list(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["members"].append({"id": "scribe", "kind": "agent", "name": "Scribe agent", "sponsor": "una", "groups": ["can-edit"],
                               "profile": {"model": "standin", "max_risk": "low", "skills": ["job-estimate"]}})
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    scribe = M(hub, "scribe")
    assert hub.allowed(scribe, "edit", ("type", "Logbook")) and not hub.may_write(scribe, "Logbook")   # an agent writes by its work
    from nova import web_access
    assert {"editor", "creator", "deleter", "mover"} <= web_access.WRITE_RELATIONS


# --------------------------------------------------------------------------------------------------------- everyone
def test_everyone_may_be_named_in_a_type_list_and_not_in_the_organizations_and_editing_by_everyone_is_warned(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["access"]["schemes"]["logbooks"]["view"] = ["everyone"]
        doc["access"]["schemes"]["logbooks"]["edit"] = ["everyone"]
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    assert hub.allowed(M(hub, "una"), "view", ("type", "Logbook")) and hub.allowed(M(hub, "bo"), "edit", ("type", "Logbook"))
    assert not hub.allowed(M(hub, "una"), "delete", ("type", "Logbook"))
    assert not hub.allowed(M(hub, "yard-agent"), "view", ("type", "Logbook"))   # every person, never an agent
    said = hub.access_warnings()
    assert "Everyone may edit Logbooks records: its edit list names everyone, every person in the organization." in said
    assert not [w for w in said if "may view" in w]   # everyone viewing is the usual thing to say


# ------------------------------------------------------------------------------------------------ the nobody-may warning
def test_an_action_nobody_may_take_is_said_in_plain_words_for_the_lists_the_pack_writes(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["access"]["schemes"]["logbooks"]["move"] = []
        doc.pop("portal", None)   # (the portal's member must be on the Start list of what it starts)
        doc["access"]["workflows"] = {"yard-job": {"start": [], "exits": {"nowhere": ["can-all"]}}, "ghost-flow": {"start": ["can-all"]}}
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    said = hub.access_warnings()
    assert "Nobody may move Logbooks records: its move list names no group." in said
    assert not [w for w in said if "private-logbooks" in w or "Private logbooks" in w and "Nobody" in w]   # the others are all listed
    assert "The access lists name the workflow ghost-flow, which is not in force." in said
    assert "The access lists name the exit nowhere of Yard job, which it has no edge for." in said
    # the boatyard's own classes, said nothing of in access, are read as they always were: berths has no deleters by design
    assert not [w for w in said if "Berth" in w]


def test_a_workflow_nobody_may_start_by_hand_is_warned_in_its_change_notes_and_one_something_else_starts_is_not(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc.pop("portal", None)
        doc["access"]["workflows"] = {"yard-job": {"start": []}}
    hub, path = a_yard(tmp_path, monkeypatch, edit)
    wf, _ = hub.workflow("yard-job")
    assert hub.workflow_access_warnings(wf) == ["Nobody may start Yard job: its start list names no group, and no event or schedule starts it."]
    src = json.loads(wf.source)
    src["trigger"] = {}
    manual = hub.check_workflow(json.dumps(src))
    assert hub.workflow_access_warnings(manual) == ["Nobody may start Yard job: its start list names no group, and no event or schedule starts it."]


# ----------------------------------------------------------------------------------------- the kind with its own scheme
def test_a_kind_that_names_its_own_scheme_is_read_by_it_everywhere_a_records_audience_is_decided(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    assert hub.class_of("SecretLogbook") == "private-logbooks" and hub.record_type("SecretLogbook").data_class == "private-logbooks"
    assert hub.class_of("Logbook") == "logbooks"
    vic = M(hub, "vic")
    hub.authz.write([("group:keepers", "member", "member:ann")])   # ann also keeps the private ones
    ann = M(hub, "ann")
    plain = hub.create_record(ann, "Logbook", {"note": "Tide table", "state": "open"})
    secret = hub.create_record(ann, "SecretLogbook", {"note": "Gate code", "state": "open"})
    assert hub.may_read(vic, "Logbook") and not hub.may_read(vic, "SecretLogbook") and hub.may_read(ann, "SecretLogbook")
    with pytest.raises(Denied):
        hub.read_record(vic, f"SecretLogbook/{secret['id']}")
    assert hub.read_record(vic, f"Logbook/{plain['id']}")["note"] == "Tide table"
    # the family of the parent type holds both kinds: a list, a count and a search take in only the kinds a member may read
    assert [r["note"] for r in hub.search_records(vic, "Logbook")] == ["Tide table"]
    assert hub.count_records(vic, "Logbook") == 1 and hub.count_records(ann, "Logbook") == 2
    assert {t for t in hub.readable_family(vic, "Logbook")} == {"Logbook"} and set(hub.readable_family(ann, "Logbook")) == {"Logbook", "SecretLogbook"}
    # the choices to change the kind of a record are those the member may write, each by its own scheme
    hub.authz.write([("group:keepers", "member", "member:eli")])
    assert [k["id"] for k in hub.kinds_for_change(ann, f"Logbook/{plain['id']}")] == ["SecretLogbook"]
    assert hub.kinds_for_change(M(hub, "eli"), f"Logbook/{plain['id']}")
    hub.authz.delete([("group:keepers", "member", "member:eli"), ("group:keepers", "member", "member:ann")])
    assert hub.kinds_for_change(M(hub, "eli"), f"Logbook/{plain['id']}") == []


def test_a_kind_may_say_its_scheme_and_a_data_class_is_refused(tmp_path, monkeypatch):
    kind = {"id": "Sub", "extends": "Logbook", "label": "Sub entry", "plural": "Sub entries"}
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    parent = hub.record_type("Logbook")
    assert schema.parse(json.dumps({**kind, "scheme": "private-logbooks"}), parent=parent).data_class == "private-logbooks"
    assert schema.parse(json.dumps(kind), parent=parent).data_class == "logbooks"   # inherited
    with pytest.raises(schema.DefinitionError, match='"data_class" is no longer read'):
        schema.parse(json.dumps({**kind, "data_class": "private-logbooks"}), parent=parent)


def test_a_field_may_name_a_scheme_and_only_its_view_and_edit_lists_apply(tmp_path, monkeypatch):
    LOG = {**LOGBOOK, "field": [*LOGBOOK["field"], {"name": "code", "label": "Code", "type": "string", "scheme": "private-logbooks"}]}
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys, types=(LOG,))
    rt = hub.record_type("Logbook")
    assert rt.field_class(rt.field("code")) == "private-logbooks" and [f["name"] for f in rt.classed_fields] == ["code"]
    hub.authz.write([("group:keepers", "member", "member:eli")])
    ann, eli = M(hub, "ann"), M(hub, "eli")
    from nova import visibility
    assert [f["name"] for f in visibility.hidden_fields(hub, ann, rt)] == ["code"]
    assert [f["name"] for f in visibility.hidden_fields(hub, eli, rt)] == []
    assert [f["name"] for f in visibility.hidden_fields(hub, eli, rt, write=True)] == []


# ----------------------------------------------------------------------------------------------------------- Delete
def test_a_move_into_a_gone_state_is_for_the_delete_list_alone_and_says_why(tmp_path, monkeypatch):
    """Putting aside is deleting (issue #231): it asks the Delete list and not Move, and a reason; every other move asks Move."""
    def edit(doc):
        new_keys(doc)
        doc["access"]["schemes"]["logbooks"]["delete"] = ["can-delete"]
        doc["access"]["schemes"]["logbooks"]["move"] = ["can-move", "can-delete", "can-all"]
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    ann = M(hub, "ann")
    hub.authz.write([("group:can-all", "member", "member:ann"), ("group:can-edit", "member", "member:ann")])
    rec = hub.create_record(M(hub, "ann"), "Logbook", {"note": "Old tides", "state": "open"})
    ref = f"Logbook/{rec['id']}"
    rt = hub.record_type("Logbook")
    gone = next(t for t in rt.lifecycle["transition"] if t["to"] == "set-aside")
    close = next(t for t in rt.lifecycle["transition"] if t["to"] == "closed")
    raw = hub.records.read("Logbook", rec["id"])
    # max may move it and not delete it: closing is a move, putting it aside is deleting
    max_, dee = M(hub, "max"), M(hub, "dee")
    assert hub.move_refusal(max_, rt, ref, raw, close) is None
    assert hub.move_refusal(max_, rt, ref, raw, gone) == "putting a logbook entry aside is for the Can delete group"
    assert hub.move_refusal(dee, rt, ref, raw, gone) is None
    with pytest.raises(Denied):
        hub.move_record(max_, ref, "set-aside", comment="Written twice")
    with pytest.raises(Invalid, match="Say why it is deleted"):
        hub.move_record(dee, ref, "set-aside")
    assert hub.records.read("Logbook", rec["id"])["state"] == "open"
    hub.move_record(dee, ref, "set-aside", comment="Written twice")
    assert hub.records.read("Logbook", rec["id"])["state"] == "set-aside"
    # a member on the delete list who may not move records may put one aside, and nothing else
    scheme_delete(hub, [("scheme:logbooks", "mover", "group:can-delete#member")])
    rec2 = hub.create_record(ann, "Logbook", {"note": "More tides", "state": "open"})
    raw2 = hub.records.read("Logbook", rec2["id"])
    ref2 = f"Logbook/{rec2['id']}"
    assert hub.move_refusal(dee, rt, ref2, raw2, close) == "moving a logbook entry is for the Can all or Can move groups"
    with pytest.raises(Denied):
        hub.move_record(dee, ref2, "closed")
    assert hub.move_refusal(dee, rt, ref2, raw2, gone) is None
    hub.move_record(dee, ref2, "set-aside", comment="Written twice")
    assert hub.records.read("Logbook", rec2["id"])["state"] == "set-aside"


# ---------------------------------------------------------------------------------------------------- Start and exits
def test_the_start_list_is_who_may_start_the_workflow_by_hand(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["access"]["workflows"]["yard-job"]["start"] = ["can-all", "dock-office", "online-desk"]
    hub, path = a_yard(tmp_path, monkeypatch, edit)
    assert hub.allowed(M(hub, "ann"), "start", ("workflow", "yard-job")) and hub.allowed(M(hub, "mel"), "start", ("workflow", "yard-job"))
    assert hub.start_groups("yard-job") == ["can-all", "dock-office", "online-desk"]
    assert not hub.allowed(M(hub, "bo"), "start", ("workflow", "yard-job")) and not hub.allowed(M(hub, "vic"), "start", ("workflow", "yard-job"))
    # a new pack puts a different list in force: the starters are written again, not added to
    rewrite(path, lambda d: d["access"]["workflows"]["yard-job"].update(start=["can-view", "online-desk"]))
    hub.review_pack(M(hub, "finn"))
    hub.upgrade_pack(M(hub, "una"))
    assert hub.allowed(M(hub, "vic"), "start", ("workflow", "yard-job")) and not hub.allowed(M(hub, "ann"), "start", ("workflow", "yard-job"))
    assert not hub.allowed(M(hub, "mel"), "start", ("workflow", "yard-job"))


def _at_the_gate(hub):
    """The job (made by the dock office) walked to the decision the dock office takes; returns its open item and step."""
    from nova.agents.runner import run_all_local
    mel, bo = M(hub, "mel"), M(hub, "bo")
    holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    job = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull",
                                        "asked": "2026-11-02", "stage": "estimating"})
    run_all_local(hub, log=quiet)
    run = hub.db.runs.find_one({"record": f"Job/{job['id']}"})
    open_item = lambda: hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})  # noqa: E731
    hub.engine.complete(bo, open_item()["id"], {"hours": 6, "summary": "Two coats, one day on the hard"})
    item = open_item()
    assert item["step_id"] == "agree"
    return item, hub.workflow("yard-job")[0].step("agree")


def test_an_exit_is_taken_by_its_groups_and_the_work_by_the_groups_of_all_its_exits(tmp_path, monkeypatch):
    hub, path = a_yard(tmp_path, monkeypatch, new_keys)
    item, step = _at_the_gate(hub)
    mel, una, bo, ann = M(hub, "mel"), M(hub, "una"), M(hub, "bo"), M(hub, "ann")
    assert step.exits == ["go-ahead", "drop"] and step.workflow == "yard-job"
    # the boatyard lists the dock office on both exits: it takes both, nobody else
    assert hub.work_takers(step) == ["dock-office"]
    for edge in ("go-ahead", "drop"):
        assert hub.allowed(mel, "take", ("exit", "yard-job", edge)) and not hub.allowed(una, "take", ("exit", "yard-job", edge))
    assert [m["id"] for m in hub.step_holders(step)] == ["mel"]
    assert hub.engine.eligibility(mel, item)[0] and not hub.engine.eligibility(una, item)[0]
    assert hub.engine.eligibility(una, item)[1] == "it needs the Dock office group"   # the sentence, with the group's name
    # the drop exit lists the yard lead and the new group: the work is taken by both exits' takers together
    rewrite(path, lambda d: d["access"]["workflows"]["yard-job"]["exits"].update(drop=["yard-lead", "can-all"]))
    hub.review_pack(M(hub, "finn"))
    hub.upgrade_pack(M(hub, "una"))
    assert hub.exit_groups("yard-job", "drop") == ["yard-lead", "can-all"] and hub.exit_groups("yard-job", "go-ahead") == ["dock-office"]
    assert set(hub.work_takers(step)) == {"yard-lead", "can-all", "dock-office"}
    assert hub.allowed(una, "take", ("exit", "yard-job", "drop")) and hub.allowed(ann, "take", ("exit", "yard-job", "drop"))
    assert not hub.allowed(mel, "take", ("exit", "yard-job", "drop"))   # the list is the whole of who takes it
    assert hub.allowed(mel, "take", ("exit", "yard-job", "go-ahead")) and not hub.allowed(una, "take", ("exit", "yard-job", "go-ahead"))
    # the pick list, the inbox and the engine's refusal read the takers
    assert {m["id"] for m in hub.step_holders(step)} == {"mel", "una", "finn", "ann"}
    offered = hub.engine.assignable("yard-job", "Yard job", step)   # the pick list of whoever sets the work going
    assert {p["id"] for p in offered["people"]} == {"mel", "una", "finn", "ann"}
    finn = M(hub, "finn")
    assert hub.engine.eligibility(una, item)[0] and hub.engine.eligibility(finn, item)[0] and hub.engine.eligibility(mel, item)[0]
    assert hub.engine.eligibility(bo, item)[1] == "it needs the Dock office, Yard lead or Can all groups"   # all of them, as one sentence
    assert hub.engine.eligibility(ann, item)[1].startswith("it reads 'a step you may not see'")   # a taker, but the work reads what ann may not
    assert item["id"] in {i["id"] for i in hub.engine.inbox(finn)} and item["id"] not in {i["id"] for i in hub.engine.inbox(bo)}
    # choosing the exit that lists others is refused to a member the work is theirs by another exit: mel may not drop it
    with pytest.raises(Denied, match="may not take 'Drop the job'"):
        hub.engine.decide(mel, item["id"], "drop", "no")


# ------------------------------------------------------------------------------------- the organization's own lists
def test_the_organization_lists_say_who_holds_each_power_and_who_may_give_it_waits_for_a_second_policy_owner(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["access"]["organization"] = {"policy_owner": ["can-edit"], "member_admin": ["can-move"], "break_glass": ["can-delete"]}
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    eli, max_, dee, vic = M(hub, "eli"), M(hub, "max"), M(hub, "dee"), M(hub, "vic")
    assert hub.allowed(eli, "policy_owner", ("org",)) and hub.is_policy_owner(eli) and not hub.allowed(vic, "policy_owner", ("org",))
    assert hub.allowed(max_, "member_admin", ("org",)) and not hub.allowed(max_, "policy_owner", ("org",))
    assert hub.allowed(dee, "break_glass", ("org",)) and not hub.allowed(eli, "break_glass", ("org",))
    assert hub.privileged_roles() >= {"can-edit", "can-move"} and "can-delete" not in hub.privileged_roles()
    # the owners (una, finn) hold the organization by being owners; adding vic to a group of a list is not a say alone
    assert {"can-edit", "can-move"} <= hub.held_back_roles(M(hub, "una"))
    hub.set_roles(M(hub, "una"), "vic", ["can-view", "can-edit"])   # raising someone into a group of the list waits
    assert hub.member("vic")["roles"] == ["can-view"] and set(hub.role_request("vic")["roles"]) == {"can-view", "can-edit"}
    hub.approve_roles(M(hub, "finn"), "vic")
    assert hub.is_policy_owner(M(hub, "vic"))


def test_a_group_a_scheme_lists_for_writing_is_held_back_from_an_agent_as_a_role_was(tmp_path, monkeypatch):
    def edit(doc):
        new_keys(doc)
        doc["members"].append({"id": "scribe", "kind": "agent", "name": "Scribe agent", "sponsor": "finn", "groups": [],
                               "profile": {"model": "standin", "max_risk": "low", "skills": ["job-estimate"]}})
    hub, _ = a_yard(tmp_path, monkeypatch, edit)
    assert {"can-create", "can-delete", "can-move", "can-all"} <= hub.data_roles()   # each reaches a restricted scheme
    held = hub.held_back_roles(M(hub, "una"), "agent")
    assert {"can-create", "can-delete", "can-move"} <= held
    hub.set_roles(M(hub, "una"), "scribe", ["can-move"])   # a group that reaches a restricted scheme waits for a second policy owner
    assert hub.member("scribe")["roles"] == [] and hub.role_request("scribe")


# ------------------------------------------------------------------------------------- what each member may do, as a table
def table(hub) -> dict:
    """What each member may do, as the hub answers it: the types they read, write, create, move and delete, the powers of the
    organization, the workflows they start and their fields hidden: one row for each member, in plain data."""
    from nova import visibility
    out = {}
    from nova.groups import GROUP_TYPE
    from nova.people import is_member_type
    # what there was before: not Nova's own later types, nor a space, which every organization has since #555, nor Setup and what it holds,
    # nor views, records since #554, nor who may do what, since #682
    types = sorted(t for t, rt in hub.record_types().items() if t != GROUP_TYPE and not is_member_type(rt)
                   and rt.data_class not in {*LATER, "spaces", "views", setup_space.SCHEME, permission_lines.SCHEME})
    flows = sorted(w["workflow"].id for w in hub.workflows())
    for m in sorted(hub.members(), key=lambda x: x["id"]):
        row = {"roles": sorted({*m["roles"]} - {SPONSORS}), "status": m["status"], "kind": m["kind"]}   # (Nova's own group came later, and gives no access)
        row["read"] = [t for t in types if hub.may_read(m, t)]
        row["write"] = [t for t in types if hub.may_write(m, t)]
        row["create"] = [t for t in types if hub.may_create(m, t)]
        row["hidden"] = {t: sorted(f["name"] for f in visibility.hidden_fields(hub, m, hub.record_type(t))) for t in types
                         if visibility.hidden_fields(hub, m, hub.record_type(t))}
        row["hidden_when_writing"] = {t: sorted(f["name"] for f in visibility.hidden_fields(hub, m, hub.record_type(t), write=True))
                                      for t in types if visibility.hidden_fields(hub, m, hub.record_type(t), write=True)}
        row["org"] = [p for p in ("policy_owner", "member_admin", "break_glass") if hub.can(m, p, "organization:main")]
        row["start"] = [w for w in flows if hub.can(m, "starter", f"workflow:{w}")]
        out[m["id"]] = row
    return out


# ------------------------------------------------------------------------------------------ nothing changes: workshop
SNAPSHOT = Path(__file__).with_name("snapshots") / "workshop_access_before_groups.json"


def test_every_members_access_on_the_workshop_is_what_it_was_before_groups(hub):
    """``snapshots/workshop_access_before_groups.json`` is ``table(hub)`` as the code of main before the groups change
    (f949b18d) answered it, for this same test organization: the workshop installed with its test data. It was made by running
    ``table`` (this file's own) under that code, in a checkout of it, writing the JSON; nothing in the file was edited. The tuples
    behind the answers are named otherwise now (``group:`` and ``scheme:``), the answers must not be."""
    want = json.loads(SNAPSHOT.read_text())
    assert json.loads(json.dumps(table(hub))) == want
    # what the older code could not be asked, Move and Delete, was the write grant: it still is, under the old keys
    for m in hub.members():
        for t, rt in hub.record_types().items():
            if rt.data_class not in LATER:
                assert hub.may_move(m, t) == hub.may_delete(m, t) == hub.may_write(m, t), (m["id"], t)
    assert len(want) >= 10 and any(r["org"] for r in want.values()) and any(r["hidden"] for r in want.values())
    # what there was not before, and every active person may read and nobody writes by hand: the group records, and Setup (#623) with a
    # record of each definition (a specification is kept there too, and anyone may write one: the next test)
    kept = {k for k, kind in specifications.KINDS.items() if kind.kept}   # (who may do what, #682: a policy owner's, read by whoever manages members too)
    own = {t for t, rt in hub.types_ruled_by_setup().items() if rt.data_class not in LATER} - kept
    assert {"Setup", "TypeDefinition", "WorkflowDefinition"} <= own and set(hub.types_ruled_by_setup()) - own == set(specifications.KINDS) - set(specifications.REPLACED)
    for m in hub.members():
        owns = hub.is_policy_owner(m)
        for t in kept:
            assert (hub.may_read(m, t), hub.may_write(m, t)) == (owns or hub.can(m, "member_admin", "organization:main"), owns and m["kind"] == "person"), m["id"]
    from nova import visibility
    # a person's record, an agent's and a service's (#753) are for whom a member's were, field by field
    kinds = hub.member_kind_types()
    assert set(kinds) == {"person", "agent", "service"}
    for m in hub.members():
        for t in kinds.values():
            for may in (hub.may_read, hub.may_write, hub.may_create, hub.may_move, hub.may_delete):
                assert may(m, t) == may(m, "Member"), (m["id"], t, may.__name__)
            shown = {f["name"] for f in hub.record_type(t).fields}
            for write in (False, True):
                hidden = [{f["name"] for f in visibility.hidden_fields(hub, m, hub.record_type(x), write=write)} for x in (t, "Member")]
                assert hidden[0] & {f["name"] for f in hub.record_type("Member").fields} == hidden[1] & shown, (m["id"], t)
    for m in hub.members():
        for t in ("UserGroup", *own):
            assert hub.may_read(m, t) == (m["status"] == "active" and m["kind"] == "person"), (m["id"], t)
            assert not (hub.may_write(m, t) or hub.may_create(m, t) or hub.may_move(m, t) or hub.may_delete(m, t)), (m["id"], t)


def test_everyone_may_write_a_drawing_and_a_specification_and_nobody_is_given_delete(hub):
    """What makes one count is its approval, so every active person writes one. No code of Nova's gives anybody Delete on them, a policy
    owner neither: an organization puts a group on that list itself."""
    given = {(obj, rel, sub) for obj, rel, sub in raw_tuples(hub) if obj.removeprefix("scheme:") in LATER}
    assert given == {(f"scheme:{s}", rel, "group:everyone#member") for s in LATER for rel in ("viewer", "creator", "editor", "mover")}
    types = [t for t, rt in hub.record_types().items() if rt.data_class in LATER]
    assert {hub.record_type(t).data_class for t in types} == LATER
    for m in hub.members():
        person = m["status"] == "active" and m["kind"] == "person"
        for t in types:
            assert hub.may_read(m, t) == hub.may_create(m, t) == hub.may_write(m, t) == hub.may_move(m, t) == person, (m["id"], t)
            assert not hub.may_delete(m, t), (m["id"], t)


# ---------------------------------------------------------------------------------------------- the schemas on disk
def test_the_schemas_in_docs_say_the_new_keys(tmp_path):
    from nova import schema_export
    schemas = schema_export.schemas()
    assert {"groups", "schemes", "access"} <= set(schemas["pack.json"]["properties"])
    assert {"groups", "schemes", "access"} <= set(schemas["base.json"]["properties"])
    assert {"groups", "schemes"} <= set(schemas["module.json"]["properties"]) and "access" not in schemas["module.json"]["properties"]
    assert "scheme" in schemas["type.json"]["properties"]
    assert set(schemas["pack.json"]["properties"]["access"]["properties"]) >= {"schemes", "workflows", "organization"}
    docs = Path(__file__).resolve().parent.parent / "docs" / "schema"
    for name, body in schemas.items():
        assert json.loads((docs / name).read_text()) == body, f"docs/schema/{name} is out of date: nova schema export --out docs/schema"
