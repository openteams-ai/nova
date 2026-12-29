"""People are records: one of the core's ``OrganizationMember`` base type for each person, agent and service, kept in step with
their account in the account's own transaction, and changed only field by field, each by whom it is for (nova/people.py)."""
import json
from types import SimpleNamespace

import pytest

from conftest import M, set_access
from nova import defaults, importer, mcp, schema
from nova.hub import Denied, HubError, Invalid
from nova.integrations import tapas
from nova.people import (KIND_TYPES, MEMBER_BASE, MEMBER_SCHEME, MEMBER_TYPE, MEMBERS_SEEN, PeopleMixin, kept_fields, member_kind_source, member_type_source,
                         of_account)
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn manage members and own policy; bo and mel do not)

ISS = "https://id.example.org/realms/team"
SAM, LEE, BOT = ({"id": i, "kind": k, "name": n, "status": "active"} for i, k, n in
                 (("sam", "person", "Sam Tremblay"), ("lee", "person", "Lee Martin"), ("bot", "agent", "Desk agent")))
LEFT = {"id": "kim", "kind": "person", "name": "Kim Roy", "status": "disabled"}


# ------------------------------------------------------------------------------------------ the rules, on their own (no database)
class Desk(PeopleMixin):
    """What the rules ask of a hub: the accounts, and who manages members (lee)."""
    db = SimpleNamespace(members={m["id"]: m for m in (SAM, LEE, BOT, LEFT)})
    pack = None

    def can(self, member, relation, obj):
        return member["id"] == "lee"


def text(kind="", **more):
    return json.dumps({**json.loads(member_kind_source(kind) if kind else member_type_source()), "remark": ["Ours."], **more})


def of_kind(kind, source=None):
    return schema.parse(source or member_kind_source(kind), parent=schema.parse(member_type_source()))


def tried(who, whose, change, kind="person", run_id=None):
    before = {"id": whose, "name": "Someone", "kind": kind, "status": "active"}
    Desk()._check_member_write(who, of_kind(kind), f"{KIND_TYPES[kind]}/{whose}", before, {**before, **change}, run_id)


def test_the_types_own_text_holds_no_field_and_the_cores_base_holds_novas():
    doc = json.loads(member_type_source())
    assert doc["id"] == MEMBER_TYPE and doc["extends"] == MEMBER_BASE and "field" not in doc
    rt = schema.parse(member_type_source())
    kept = {f["name"] for f in rt.fields if f["by"] == "account"}
    assert kept == {"name", "email", "kind", "status", "sponsor"}
    assert {f["name"] for f in rt.fields} - kept == {"title", "phone", "manager"}
    assert [f["name"] for f in rt.fields if f["self_change"]] == ["phone"]
    assert {f["name"] for f in schema.in_place_fields(rt)} == {"title", "phone", "manager"}   # no form offers the account's


def test_each_kind_has_the_fields_that_say_something_of_it_and_is_a_member():
    """Nova's three types under ``Member``: a person has no owner, an agent and a service no manager, and an agent alone says what it answers with."""
    every = {f["name"] for f in schema.parse(member_type_source()).fields}
    assert schema.parse(member_type_source()).abstract   # nobody is only a member
    for kind, less, more in (("person", {"sponsor"}, set()), ("agent", {"manager"}, {"model", "max_risk"}), ("service", {"manager"}, set())):
        rt = of_kind(kind)
        assert (rt.id, rt.label) == (KIND_TYPES[kind], kind.capitalize()) and rt.is_a(MEMBER_TYPE) and not rt.abstract
        assert {f["name"] for f in rt.fields} == every - less | more, kind
        assert rt.field("kind")["choices"] == [kind] and rt.scheme == MEMBER_SCHEME and rt.key == "MBR"   # who may read one, and its key, are Member's
        assert set(kept_fields(rt)) == {"name", "email", "kind", "status", *({"sponsor"} - less), *more}
        assert PeopleMixin.member_type_problems(None, rt) == []


@pytest.mark.parametrize("more, word", [({"by": "account"}, "account"), ({"self_change": True}, "self_change")])
def test_only_a_members_record_says_what_the_account_keeps_and_what_its_person_changes(more, word):
    with pytest.raises(schema.DefinitionError) as e:
        schema.parse(json.dumps({"id": "Desk", "label": "Desk", "scheme": "work", "field": [{"name": "seat", "type": "string", **more}]}))
    assert word in str(e.value)


@pytest.mark.parametrize("more, word", [
    ({"field": [{"name": "badge", "type": "string", "required": True}]}, "required"),     # Nova makes one knowing a name and an email
    ({"field": [{"name": "phone", "label": "Mobile", "type": "string"}]}, "Nova's own"),
    ({"unique": [["title"]]}, "unique"),
    ({"id": "Contractor"}, "no other type is under it")])
def test_an_organizations_text_of_the_type_adds_fields_and_stops_nobody_joining(more, word):
    problems = PeopleMixin.member_type_problems(None, schema.parse(text(**more)))
    assert problems and word in " ".join(problems)


@pytest.mark.parametrize("more, word", [
    ({"id": "Contractor"}, "no other type is under it"), ({"base": {}}, "Nova's to say"), ({"base": {"sponsor": False, "manager": False}}, "Nova's to say"),
    ({"field": []}, "no other type is under it"),   # (it says of no kind that it is that kind's)
    ({"field": [{"name": "kind", "choices": ["person"], "labels": {"person": "Colleague"}}]}, "it is Nova's own"), ({"unique": [["title"]]}, "unique"),
    ({"field": [*json.loads(member_kind_source("person"))["field"], {"name": "badge", "type": "string", "required": True}]}, "required")])
def test_nor_does_its_text_of_the_type_of_one_kind(more, word):
    problems = PeopleMixin.member_type_problems(None, of_kind("person", text("person", **more)))
    assert problems and word in " ".join(problems)


OFFICE = {"name": "office", "label": "Office", "type": "choice", "choices": ["pier", "town"], "self_change": True}


def test_a_field_of_the_organizations_own_is_fine_for_everyone_or_for_one_kind():
    ours = schema.parse(text(field=[OFFICE]))
    assert PeopleMixin.member_type_problems(None, ours) == []
    assert all(schema.parse(member_kind_source(k), parent=ours).field("office") for k in KIND_TYPES)   # what Member has, each kind has
    own = of_kind("person", text("person", field=[*json.loads(member_kind_source("person"))["field"], OFFICE]))
    assert own.field("office") and PeopleMixin.member_type_problems(None, own) == []


def test_a_field_of_the_organizations_own_called_as_one_of_an_agents_stays_the_organizations():
    ours = schema.parse(text(field=[{"name": "model", "label": "Model", "type": "string"}, {"name": "top", "label": "Highest Risk", "type": "string"}]))
    agent = schema.parse(member_kind_source("agent", parent=ours), parent=ours)
    assert agent.field("model")["by"] == "anyone" and agent.field("max_risk") is None and "model" not in kept_fields(agent)


@pytest.mark.parametrize("who, whose, change", [
    (SAM, "sam", {"phone": "902 555 0199"}), (LEE, "sam", {"title": "Clerk", "phone": "1", "manager": "lee"}), (LEE, "lee", {"title": "Manager"})])
def test_whoever_manages_members_changes_a_field_and_a_person_their_own_phone(who, whose, change):
    tried(who, whose, change)


@pytest.mark.parametrize("who, whose, change", [
    (SAM, "sam", {"title": "Manager"}), (SAM, "sam", {"manager": "lee"}), (SAM, "lee", {"phone": "1"}),
    (LEE, "lee", {"manager": "sam"}),   # not even whoever manages members, of themselves
    (BOT, "bot", {"phone": "1"}), ({"id": "workflow:x@1", "kind": "automation", "name": "X"}, "sam", {"phone": "1"}),
    *((LEE, "sam", {k: v}) for k, v in (("name", "Else"), ("email", "else@example.org"), ("kind", "service"), ("status", "disabled"))),
    *((LEE, "bot", {k: v}) for k, v in (("sponsor", "lee"), ("model", "other"), ("max_risk", "high")))])
def test_everyone_else_and_everything_the_account_keeps_is_refused(who, whose, change):
    with pytest.raises(Denied):
        tried(who, whose, change, kind="agent" if whose == "bot" else "person")


@pytest.mark.parametrize("who", [SAM, BOT])
def test_a_write_that_changes_nothing_is_not_let_in_either(who):
    with pytest.raises(Denied):
        tried(who, "lee", {})


def test_a_runs_step_changes_none_whoever_did_it():
    with pytest.raises(Denied, match="automation"):
        tried(LEE, "sam", {"phone": "1"}, run_id="run-1")


@pytest.mark.parametrize("change", [{"roles": ["lead"]}, {"groups": ["lead"]}, {"external_id": "x"}, {"profile": {}}, {"tapas_hash": "0"}])
def test_what_is_no_field_of_the_record_is_refused_not_kept(change):
    with pytest.raises(Invalid, match="changed on the account"):
        tried(LEE, "sam", change)


@pytest.mark.parametrize("whose, kind, manager, word", [("sam", "person", "sam", "their own manager"), ("sam", "person", "kim", "switched off"),
                                                        ("bot", "agent", "sam", "an agent has no manager")])
def test_a_manager_is_someone_else_who_works_here_and_only_a_person_has_one(whose, kind, manager, word):
    with pytest.raises(Invalid, match=word):
        tried(LEE, whose, {"manager": manager}, kind=kind)


# ------------------------------------------------------------------------------------------ one for each, in step
def rec(hub, mid):
    return hub.records.read(*hub.member_ref_of(mid).split("/"))


def everyones(hub):
    return {"$in": hub.types_of_members()}


def seq(hub):
    return hub.db.events.max("seq")


def viewer(name="Alice Tremblay", email="alice@example.org"):
    return tapas.Viewer(id=f"alice-{tapas.subject_hash(ISS, 'sub-alice')[:8]}", user="alice", name=name, email=email)


def test_each_member_has_one_record_with_the_accounts_id_and_words_and_a_second_start_writes_nothing(yard):  # noqa: F811
    hub, _ = yard
    members = hub.members()
    assert {m["kind"] for m in members} >= {"person", "agent"}
    assert hub.db.records.count({"type": everyones(hub)}) == len(members) and hub.db.records.count({"type": MEMBER_TYPE}) == 0
    for m in members:
        r = rec(hub, m["id"])
        assert r["resourceType"] == KIND_TYPES[m["kind"]] and hub.resolve_ref(f"{MEMBER_TYPE}/{m['id']}") == f"{r['resourceType']}/{m['id']}"
        says = kept_fields(hub.record_type(r["resourceType"]))
        assert {k: r.get(k) or "" for k in says} == {k: v for k, v in of_account(m).items() if k in says}, m["id"]
    at = seq(hub)
    assert hub.sync_member_records() == {"made": [], "changed": []} and seq(hub) == at


def test_everyone_there_already_is_given_a_record_at_the_first_start(yard):  # noqa: F811
    """An organization from before, or an older export of one: no type, no scheme and no records. The next start makes them."""
    hub, _ = yard
    every = everyones(hub)
    for table, where in (("records", {"type": every}), ("record_versions", {"type": every}),
                         ("type_versions", {"type_id": every}), ("data_classes", {"_id": "access-members"})):
        assert hub.db[table].delete(where), table
    hub._defs_reset()
    assert hub.record_type(MEMBER_TYPE) is None
    hub.keep_groups()   # what a start does
    assert {(r["type"], r["id"]) for r in hub.db.records.find({"type": every})} == {(KIND_TYPES[m["kind"]], m["id"]) for m in hub.members()}


def test_joining_by_sign_in_makes_the_member_and_the_record_or_neither(hub, monkeypatch):
    real, people = hub.records.create, hub.db.members.count({})

    def fails(rtype, data, **k):
        if rtype == "Person":
            raise RuntimeError("the store is away")
        return real(rtype, data, **k)
    monkeypatch.setattr(hub.records, "create", fails)
    with pytest.raises(RuntimeError):
        hub.join_from_sign_in(viewer())
    assert hub.db.members.count({}) == people
    monkeypatch.setattr(hub.records, "create", real)
    me = hub.join_from_sign_in(viewer())
    r = rec(hub, me["id"])
    assert (r["name"], r["email"], r["kind"], r["status"]) == ("Alice Tremblay", "alice@example.org", "person", "active")
    made = hub.db.events.find_one({"subject": f"Person/{me['id']}", "action": "record.created"})
    assert made["actor"] == "hub" and hub.db.events.find_one({"seq": made["cause"]})["action"] == "member.added"


def test_a_new_name_where_people_sign_in_reaches_the_record_or_neither_and_the_same_one_writes_nothing(hub, monkeypatch):
    me = hub.join_from_sign_in(viewer())
    now = hub.follow_sign_in(me, viewer("Alice Gagnon", "a.gagnon@example.org"))
    r = rec(hub, me["id"])
    assert (r["name"], r["email"], r["meta"]["versionId"]) == ("Alice Gagnon", "a.gagnon@example.org", "2")
    at = seq(hub)
    hub.follow_sign_in(now, viewer("Alice Gagnon", "a.gagnon@example.org"))
    assert seq(hub) == at

    def away(*a, **k):
        raise RuntimeError("the store is away")
    monkeypatch.setattr(hub.records, "update", away)
    with pytest.raises(RuntimeError):
        hub.follow_sign_in(now, viewer("Alice Roy", "a.gagnon@example.org"))
    assert hub.member(me["id"])["name"] == "Alice Gagnon"


def test_switching_off_and_a_new_sponsor_show_on_the_records(yard):  # noqa: F811
    hub, _ = yard
    was = hub.member("yard-agent")["sponsor"]
    to, by = ("finn", "una") if was != "finn" else ("una", "finn")
    hub._move_sponsor(M(hub, by), "yard-agent", to)
    assert rec(hub, "yard-agent")["sponsor"] == to
    hub._set_status(M(hub, by), hub.member(to), "disabled", "left", {"hand_over": {}, "stop": ["yard-agent"]}, keep=False)
    assert rec(hub, to)["status"] == "disabled" and rec(hub, "yard-agent")["status"] == "disabled"   # it stopped with them
    assert hub.title(rec(hub, to)) == hub.member(to)["name"]                                         # and the record stays


def test_a_job_title_changed_on_the_record_is_the_accounts_too(yard):  # noqa: F811
    hub, _ = yard
    una, ref = M(hub, "una"), f"{MEMBER_TYPE}/bo"
    hub.update_record(una, ref, {"title": "Lead shipwright", "phone": "902 555 0147", "manager": "mel"})
    assert hub.member("bo")["title"] == "Lead shipwright" and rec(hub, "bo")["manager"] == "mel"
    hub.update_record(M(hub, "bo"), ref, {"phone": "902 555 0199"})   # with no list that lets them edit any record of the type
    hub.update_record(una, ref, {"title": None})
    assert hub.member("bo")["title"] == "" and rec(hub, "bo")["phone"] == "902 555 0199"


# ------------------------------------------------------------------------------------------ nobody makes or deletes one
ROBOT = {"id": "workflow:yard-job@1", "kind": "automation", "name": "Yard job", "status": "active"}
NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}


def every_list(hub):
    """The scheme of the members' records gives every action to una's group, as an organization's own lists may come to say."""
    group = M(hub, "una")["roles"][0]
    hub.authz.write([("scheme:access-members", r, f"group:{group}#member") for r in ("creator", "editor", "deleter", "mover")])


def test_nobody_makes_converts_deletes_or_retires_one_not_even_an_automation(yard):  # noqa: F811
    hub, _ = yard
    una, ref = M(hub, "una"), f"{MEMBER_TYPE}/bo"
    every_list(hub)
    job = f"Job/{hub.search_records(una, 'Job')[0]['id']}"
    new = {"id": "ghost", "name": "Ghost", "kind": "person", "status": "active"}
    for who in (una, ROBOT, NOVA):
        for way in (lambda w: hub.create_record(w, MEMBER_TYPE, new), lambda w: hub.convert_record(w, job, MEMBER_TYPE, new),
                    lambda w: hub.convert_record(w, ref, "Job", {"what": "Paint the hull"}), lambda w: hub.delete_record(w, ref, "gone")):
            with pytest.raises(Denied, match="by hand" if who is una else None):   # una is on every list: only the rule stops it
                way(who)
    assert hub.delete_refusal(una, ref).startswith("A member's record is not deleted by hand")
    assert not hub.may_create(una, MEMBER_TYPE) and not hub.may_delete(una, MEMBER_TYPE) and not hub.may_move(una, MEMBER_TYPE)
    assert rec(hub, "ghost") is None and hub.db.members.get("ghost") is None and not hub.is_gone(rec(hub, "bo"))
    assert ("Nova keeps a record of it for each member", None) in hub.retire_blockers("type", MEMBER_TYPE)


# ------------------------------------------------------------------------------------------ the account is out of its reach
STEAL = {"status": "active", "roles": ["yard-lead"], "external_id": "bo-00000000", "email": "else@example.org"}


def account(hub, mid):
    return {**hub.db.members.get(mid), "tuples": sorted(map(tuple, hub.authz.read())), "tokens": hub.db.tokens.count({})}


def test_signing_in_groups_access_and_switching_off_are_reached_through_the_record_by_no_way(yard):  # noqa: F811
    """Each way a record is written, tried by whoever may do most with it (una manages members and owns policy): the hub's own door,
    the API, a page, a value in a list, an import and MCP. An own action and a workflow's step: the test after."""
    from nova.web.server import App
    hub, _ = yard
    every_list(hub)
    una, ref = M(hub, "una"), f"{MEMBER_TYPE}/bo"
    hub._set_status(una, hub.member("bo"), "disabled", "left")
    before, was = account(hub, "bo"), rec(hub, "bo")
    app = App(hub, dev=True)
    page = {"cookie": "nova_as=una", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    for k, v in STEAL.items():
        for who, more in ((una, {}), (ROBOT, {}), (NOVA, {}), (una, {"run_id": "run-1"}), ({**una, "via_model": "desk-model"}, {})):
            with pytest.raises(HubError):
                hub.update_record(who, ref, {k: v}, **more)
        code, _, _ = app.handle("PATCH", f"/api/records/{MEMBER_TYPE}/bo", {**page, "content-type": "application/json"}, json.dumps({k: v}).encode())
        assert code in (400, 403, 422), (k, code)
        for path in ("edit", f"field/{k}"):
            app.handle("POST", f"/records/{MEMBER_TYPE}/bo/{path}", page, f"{k}={v}&_version=1".encode())
    with pytest.raises(Invalid):
        importer.run(hub, una, {"type": MEMBER_TYPE, "match": ["id"], "on_match": "update", "columns": {"id": "id", "status": "status"}},
                     b"id,status\nbo,active\n")
    tools = {t["name"]: t for s in mcp.servers(hub) for t in mcp.tools(hub, s["id"], una) if t["name"].endswith("_member")}
    assert set(tools) == {"search_member", "read_member", "update_member"}   # none that makes, moves or deletes one
    assert not {*STEAL, "groups", "name", "kind", "sponsor"} & set(tools["update_member"]["inputSchema"]["properties"])
    assert rec(hub, "bo") == was and account(hub, "bo") == before


def test_an_own_action_and_a_workflows_step_reach_no_account_either(hub):
    from test_own_actions import approved
    jo, was = M(hub, "jo"), account(hub, "jo")
    doc = {"id": "promote", "title": "Promote", "record": MEMBER_TYPE, "params": [], "reads": ["title"], "writes": {"set": ["title"]},
           "output": [], "code": "def run(input):\n    return {'set': {'title': 'Owner'}}\n"}
    with pytest.raises(HubError):   # one that would set what the account keeps is not even proposed
        hub.propose_action(jo, json.dumps({**doc, "writes": {"set": ["status"]}}))
    approved(hub, json.dumps(doc))
    flow = {"id": "promote-all", "title": "Promote", "record": MEMBER_TYPE, "trigger": {},
            "start": {"to": "done", "do": [{"id": "go", "title": "Promote", "action": "own.promote", "on_fail": "failed"}]},
            "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}
    hub.approve_workflow(M(hub, "rana"), "promote-all", hub.propose_workflow(jo, json.dumps(flow), "own")["version"])
    set_access(hub, "promote-all", start=["workshop-front-desk"])
    run = hub.engine.run(hub.engine.start(jo, "promote-all", record=f"{MEMBER_TYPE}/jo")["id"])
    assert run["steps"]["go"]["state"] == "failed" and "an automation" in run["steps"]["go"]["error"]
    now = account(hub, "jo")
    assert (now["title"], now["status"], now["profile"]) == (was["title"], was["status"], was["profile"])
    assert rec(hub, "jo")["meta"]["versionId"] == "1"


# ------------------------------------------------------------------------------------------ who sees them
def test_every_person_sees_the_records_and_no_agent_unless_a_group_of_its_own_is_listed(yard):  # noqa: F811
    hub, _ = yard
    assert hub.read_record(M(hub, "bo"), f"{MEMBER_TYPE}/mel")["name"] == "Mel Tanner"
    with pytest.raises(Denied):
        hub.read_record(M(hub, "yard-agent"), f"{MEMBER_TYPE}/mel")
    assert not hub._is_grant_tuple(("scheme:access-members", "viewer", "group:everyone#member"))   # no overlay takes it away


def test_a_search_of_everything_finds_a_person_once_and_by_their_name_alone(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    assert [r["id"] for r in hub.search_records(una, MEMBER_TYPE, text="Zwicker")] == ["bo"]
    everything = hub.search_records(una, None, text="Zwicker")
    assert MEMBER_TYPE not in {r["resourceType"] for r in everything} and hub.count_records(una, None, text="Zwicker") == len(everything)
    assert hub.labelled(rec(hub, "bo")) == "Bo Zwicker"   # no key before a person's name
    assert not [v.id for v in defaults.generate(hub).values() if any(w.get("type") == MEMBER_TYPE for w in v.widgets)]   # nor in the sidebar


# ------------------------------------------------------------------------------------------ an organization's own text of the type
def test_what_an_organization_added_stays_and_does_not_keep_the_record_from_its_account(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")

    def ours(*choices):
        src = text(field=[{"name": "office", "label": "Office", "type": "choice", "choices": list(choices)}])
        row = hub.propose("type", una, src, "ours")
        hub.approve(finn, "type", MEMBER_TYPE, row["version"])
        return row["version"]
    version = ours("pier", "town")
    hub.update_record(una, f"{MEMBER_TYPE}/bo", {"office": "pier"})
    assert hub.sync_member_records() == {"made": [], "changed": []} and hub._active_row("type", MEMBER_TYPE)["version"] == version
    ours("town")   # a choice taken away since: Bo still leaves
    hub._set_status(una, hub.member("bo"), "disabled", "left")
    assert (rec(hub, "bo")["status"], rec(hub, "bo")["office"]) == ("disabled", "pier")
    with pytest.raises(HubError):   # and the check is asked of what is proposed
        hub.propose("type", una, text(field=[{"name": "badge", "type": "string", "required": True}]), "ours")


def test_an_organizations_own_type_called_member_is_left_alone_and_people_still_join(yard):  # noqa: F811
    hub, _ = yard
    theirs = json.dumps({"id": MEMBER_TYPE, "label": "Club member", "plural": "Club members", "scheme": "access-groups", "key": "CLUB",
                         "title": "{name}", "field": [{"name": "name", "type": "string"}]})
    every = everyones(hub)
    for table, where in (("records", {"type": every}), ("record_versions", {"type": every}), ("type_versions", {"type_id": every})):
        hub.db[table].delete(where)                       # an organization from before, which then made a type by that name
    hub.db.data_classes.delete({"_id": MEMBER_SCHEME})
    hub.authz.delete([MEMBERS_SEEN])
    hub._defs_reset()
    hub.approve(M(hub, "finn"), "type", MEMBER_TYPE, hub.propose("type", M(hub, "una"), theirs, "ours")["version"])
    assert hub.record_type(MEMBER_TYPE).label == "Club member"
    assert hub.sync_member_records() == {"made": [], "changed": []}
    assert hub.db.data_classes.get(MEMBER_SCHEME) is None and MEMBERS_SEEN not in hub.authz.read()   # nor is anything of Nova's added
    hub._create_member(M(hub, "una"), {"id": "sarah", "kind": "person", "name": "Sarah Martin"})
    assert hub.db.records.count({"type": every}) == 0 and hub.member("sarah")["status"] == "active"
