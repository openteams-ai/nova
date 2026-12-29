"""Access scoped to a record's members (nova/reach.py): the core's rules, on a neutral client and engagement fixture.

A client lists its people (``[members]``); an engagement is under a client (``[access] scope``) and a memo is part of
an audit, so it takes its owner's scope. Each test names the rule it holds the hub to."""

import json
import types

import pytest

from conftest import M
from nova import portal, schema
from nova.hub import Denied, Invalid
from nova.reach import Reach
from nova.records import LocalRecordStore
from nova.visibility import KeptMemo

AT_FIRST = {"Space": "people", "SpacePicture": "owned_by"}   # what every organization has: spaces list their members, and their pictures are under them
CLIENT = """id = "Client"
label = "Client"
scheme = "workshop-service"
title = "{name}"
[members]
field = "people"
override = ["workshop-assistant"]
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "people"
label = "People"
type = "member"
list = true
agents = true
[[field]]
name = "private"
type = "boolean"
"""
ENGAGEMENT = """id = "Engagement"
label = "Engagement"
abstract = true
scheme = "workshop-service"
title = "{title}"
key = "ENG"
[access]
scope = "client"
[[field]]
name = "title"
required = true
[[field]]
name = "client"
label = "Client"
type = "reference"
target = "Client"
required = true
[[field]]
name = "reviewer"
label = "Reviewer"
type = "member"
agents = true
[[field]]
name = "notes"
type = "markdown"
"""
AUDIT = 'id = "Audit"\nextends = "Engagement"\nlabel = "Audit"\n'
MEMO = """id = "Memo"
label = "Memo"
scheme = "workshop-service"
part_of = "audit"
title = "{text}"
[[field]]
name = "text"
required = true
[[field]]
name = "audit"
type = "reference"
target = "Audit"
required = true
"""
PLAIN = """id = "Plain"
label = "Plain"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
"""
TYPES = (CLIENT, ENGAGEMENT, AUDIT, MEMO, PLAIN)
AUTOMATION = {"id": "fixture", "kind": "automation", "name": "Fixture", "status": "active"}


def _in_force(hub, src: str):
    import tomllib
    tid = tomllib.loads(src)["id"]
    p = hub.propose("type", M(hub, "rana"), src, "scopes")
    hub.approve(M(hub, "amara"), "type", tid, p["version"])
    return hub.record_type(tid)


def _refused(hub, src: str) -> list[str]:
    with pytest.raises(Invalid) as e:
        hub.propose("type", M(hub, "rana"), src)
    return e.value.problems


def _parse_refused(src: str) -> list[str]:
    with pytest.raises(schema.DefinitionError) as e:
        schema.parse(src)
    return e.value.problems


def _world(hub):
    """Clients Acme (private; Amara, Rana and the scribe agent are in it), Bolt (private; Liam) and Cove (open; Amara),
    an audit under each of Acme and Bolt with a memo on Acme's, a plain record, and Noor (an assistant: the override role)."""
    for src in TYPES:
        _in_force(hub, src)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    acme = hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara", "rana", "scribe-agent"],
                                               "private": True})
    bolt = hub.create_record(liam, "Client", {"name": "Bolt", "people": ["liam"], "private": True})
    cove = hub.create_record(amara, "Client", {"name": "Cove", "people": ["amara"], "private": False})
    refs = {k: f"Client/{v['id']}" for k, v in (("acme", acme), ("bolt", bolt), ("cove", cove))}
    for k in ("acme", "bolt", "cove"):
        who = liam if k == "bolt" else amara
        a = hub.create_record(who, "Audit", {"title": f"Audit of {k}", "client": {"reference": refs[k]}})
        refs[f"audit_{k}"] = f"Audit/{a['id']}"
    memo = hub.create_record(amara, "Memo", {"text": "Seen", "audit": {"reference": refs["audit_acme"]}})
    refs["memo"] = f"Memo/{memo['id']}"
    refs["plain"] = f"Plain/{hub.create_record(amara, 'Plain', {'title': 'Open to all'})['id']}"
    return refs


def _row(hub, ref):
    return hub.db.records.get(ref)


def _denied(hub, ref=None):
    rows = hub.db.events.find({"action": "access.denied", **({"subject": ref} if ref else {})})
    return [e for e in rows if (e.get("data") or {}).get("relation") == "member"]


def test_a_scope_record_lists_members_and_what_falls_under_it_keeps_the_scope_in_its_row(hub):
    """Rule: a scope type's records are given ``scope_members`` and ``scope_closed`` and fall under themselves; a record
    under a scope has the scope's ref in ``scope``, and a part has its owner's, all written with the record."""
    refs = _world(hub)
    acme = _row(hub, refs["acme"])
    assert acme["scope"] == refs["acme"] and acme["scope_members"] == ["amara", "rana", "scribe-agent"]
    assert acme["scope_closed"] is True and _row(hub, refs["cove"])["scope_closed"] is False
    assert _row(hub, refs["audit_acme"])["scope"] == refs["acme"] and "scope_members" not in _row(hub, refs["audit_acme"])
    assert _row(hub, refs["memo"])["scope"] == refs["acme"]  # a part: its owner's
    assert "scope" not in _row(hub, refs["plain"])  # an unscoped type stores nothing more
    assert hub.scoped_types() == {**AT_FIRST, "Client": "people", "Engagement": "client", "Audit": "client", "Memo": "audit"}
    assert set(hub.scope_types()) == {"Space", "Client"}


def test_a_member_of_a_scope_sees_its_records_and_a_reader_who_is_not_a_member_does_not(hub):
    """Rule 1 (core): a person who may read the scheme and is in the scope opens its records; one who may read it
    and is not in the scope is refused by address in words, and the refusal is on the track with the record and the scope's
    type, never its name."""
    refs = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    assert hub.read_record(amara, refs["audit_acme"])["title"] == "Audit of acme"
    with pytest.raises(Denied) as e:
        hub.read_record(liam, refs["audit_acme"])
    assert str(e.value) == ("You are not a member of this client, so you may not open this audit. Ask someone on the "
                            "client to add you.")
    (event,) = _denied(hub, refs["audit_acme"])
    assert event["actor"] == "liam" and event["data"]["scope"] == "Client"
    assert "Acme" not in str(event) and refs["acme"] not in str(event)  # never the scope's name or ref
    assert hub.read_record(liam, refs["plain"])["title"] == "Open to all"  # an unscoped record: as ever
    assert hub.read_record(liam, refs["audit_cove"])["title"] == "Audit of cove"  # an open scope: every reader


def test_an_override_role_reaches_every_scope_and_a_member_without_the_scheme_sees_nothing(hub):
    """Rule 2: a holder of the scope type's override role reaches every record of it (the scheme is still
    needed); a member of the scope who may not read the scheme gets the refusal of the grant, not a stub."""
    refs = _world(hub)
    noor, rana = M(hub, "noor"), M(hub, "rana")
    for k in ("audit_acme", "audit_bolt", "memo", "acme", "bolt"):
        assert hub.read_record(noor, refs[k])["id"] == refs[k].split("/")[1]
    assert hub.reach(noor).filter(["Client", "Engagement", "Audit", "Memo"]) is None  # nothing is left out of a query
    with pytest.raises(Denied, match="Rana Haddad may not read audits"):
        hub.read_record(rana, refs["audit_acme"])  # in the scope, but the scheme is not hers
    assert hub.reach(rana).keeps_from(refs["audit_bolt"]) and not hub.reach(rana).keeps_from(refs["audit_acme"])


def test_the_scope_record_is_hidden_from_non_members_and_a_part_follows_its_owner(hub):
    """Rule 3: a scope record is seen only by its members and the override roles; what a non-member holds of any
    record in a scope is a stub with no key, no title fields and no scope, named neutrally; a part is as far out of
    reach as its owner."""
    refs = _world(hub)
    liam, amara = M(hub, "liam"), M(hub, "amara")
    with pytest.raises(Denied, match="You are not a member of this client, so you may not open this client"):
        hub.read_record(liam, refs["acme"])
    stub = hub.redact(liam, hub.records.read(*refs["audit_acme"].split("/")))
    assert stub == {"resourceType": "Audit", "id": refs["audit_acme"].split("/")[1],
                    "meta": {"withheld": {"note": "Not shown: you are not a member of its client", "whole": True,
                                          "scope": True}}}
    assert hub.title(stub) == "Audit in a client you are not in"
    assert hub.title(hub.redact(liam, hub.records.read(*refs["acme"].split("/")))) == "A client you are not in"
    assert hub.reach(liam).keeps_from(refs["memo"]) and not hub.reach(amara).keeps_from(refs["memo"])
    assert hub.redact(liam, hub.records.read(*refs["memo"].split("/")))["meta"]["withheld"]["scope"] is True
    with pytest.raises(Denied, match="you may not open this memo"):
        hub.read_record(liam, refs["memo"])


def test_the_filter_keeps_exactly_what_the_record_check_keeps(hub):
    """Rule 1 (the database): for each member the fragment ``Reach.filter`` leaves in a query the same records
    ``keeps_from`` leaves in reach: one reading, two ways of asking, never two answers."""
    refs = _world(hub)
    every = {r["_id"] for r in hub.db.records.find({}, fields=["_id"])}
    for who in ("amara", "liam", "noor", "rana", "scribe-agent", "service-admin-agent", "jo"):
        reach = hub.reach(M(hub, who))
        flt = reach.filter()
        got = {r["_id"] for r in hub.db.records.find(flt or {}, fields=["_id"])}
        want = {ref for ref in every if not reach.keeps_from(ref)}
        assert got == want, who
        for asked in (["Client", "Space"], ["Audit", "Plain", "Space"]):   # types closed off by lists of their own, in one query
            got = {r["_id"] for r in hub.db.records.find({"$and": [{"type": {"$in": asked}}, reach.filter(asked) or {}]}, fields=["_id"])}
            assert got == {ref for ref in want if ref.partition("/")[0] in asked}, (who, asked)
    liam = hub.reach(M(hub, "liam")).filter()
    in_reach = {r["_id"] for r in hub.db.records.find({"$and": [liam, {"type": {"$in": ["Client", "Audit", "Memo"]}}]})}
    assert in_reach == {refs["bolt"], refs["cove"], refs["audit_bolt"], refs["audit_cove"]}
    assert hub.reach(M(hub, "liam")).filter(["Plain"]) is None  # a query about an unscoped type is not limited


def test_the_filter_is_one_condition_on_the_scope_column(hub):
    """The filter is made in the form the database answers by the index on (scope, updated_at): null (no scope) and the
    scopes the member is in, in one ``$in``, with no ``$or`` of null and the rest (the planner reads the index on type
    and filters, a walk down every record of the type), and none on type."""
    refs = _world(hub)
    flt = hub.reach(M(hub, "liam")).filter(["Audit"])
    assert set(flt) == {"scope"} and set(flt["scope"]) == {"$in"}, flt
    assert flt["scope"]["$in"][0] is None and {refs["bolt"], refs["cove"]} <= set(flt["scope"]["$in"])
    assert refs["acme"] not in flt["scope"]["$in"]
    assert "type" not in json.dumps(hub.reach(M(hub, "liam")).filter())


def test_the_filter_names_the_scopes_not_in_when_they_are_fewer(hub):
    """Rule 1 (performance): with many open scopes, the fragment lists the few closed ones the member is not in
    (``$nin``) instead of the many they reach (``$in``); the two give the same records."""
    refs = _world(hub)
    amara = M(hub, "amara")
    for i in range(210):
        hub.create_record(amara, "Client", {"name": f"Open {i}", "people": ["amara"], "private": False})
    liam = M(hub, "liam")
    flt = hub.reach(liam).filter(["Audit"])
    assert flt == {"scope": {"$nin": [refs["acme"]]}}
    got = {r["_id"] for r in hub.db.records.find({"$and": [flt, {"type": "Audit"}]}, fields=["_id"])}
    assert got == {refs["audit_bolt"], refs["audit_cove"]}


def test_a_record_naming_a_scope_that_is_gone_is_hidden_the_same_in_every_form(hub):
    """A record whose scope row is gone is out of reach: ``keeps_from`` (a ref and a record), the ``$in`` form of the
    filter and the ``$nin`` form (a member of many scopes) all say so, for a person and not for automation."""
    refs = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.db.records.delete({"_id": refs["cove"]})  # Cove is gone; its audit still names it
    audit = refs["audit_cove"]
    every = {r["_id"] for r in hub.db.records.find({}, fields=["_id"])}
    for who in (liam, amara):  # Amara is in Acme and was in Cove: she keeps none of it, Liam never was
        reach = hub.reach(who)
        assert reach.keeps_from(audit) and reach.keeps_from(hub.records.read("Audit", audit.split("/")[1]))
        got = {r["_id"] for r in hub.db.records.find(reach.filter() or {}, fields=["_id"])}
        assert audit not in got and got == {ref for ref in every if not reach.keeps_from(ref)}
    assert not hub.reach(AUTOMATION).keeps_from(audit) and hub.reach(AUTOMATION).filter() is None
    # the same with so many open scopes that the filter names the ones left out (``$nin``)
    for i in range(210):
        hub.create_record(amara, "Client", {"name": f"Open {i}", "people": ["amara"], "private": False})
    every = {r["_id"] for r in hub.db.records.find({}, fields=["_id"])}
    for who in (liam, amara):
        reach = hub.reach(who)
        flt = reach.filter()
        assert "$nin" in flt["scope"] and refs["cove"] in flt["scope"]["$nin"], flt["scope"].keys()
        got = {r["_id"] for r in hub.db.records.find(flt, fields=["_id"])}
        assert audit not in got and got == {ref for ref in every if not reach.keeps_from(ref)}
    assert hub.read_record(M(hub, "noor"), audit)["title"] == "Audit of cove"  # an override role reaches every scope


def test_rows_are_given_their_scope_columns_before_anyone_is_served_from_them(hub):
    """A row with no scope columns reads as open in a list, so every way a scoped type comes into force gives them first:
    approving the type (in its transaction), and for the ways that do not approve (a module installed or upgraded, a pack
    upgrade, a start after the types changed) ``Hub._scopes_ready``, which runs ``give_scopes`` once for the plan in force."""
    refs = _world(hub)
    liam = M(hub, "liam")
    want = hub.reach(liam).filter()
    assert hub.db.get_setting("records_scoped")  # approving a scoped type kept what the columns were written for
    # the columns are gone, as on a hub whose types were put in force without ``give_scopes`` (or never were)
    for ref in (refs["acme"], refs["audit_acme"], refs["memo"]):
        hub.db.records.update({"_id": ref}, {"$unset": {"scope": "", "scope_members": "", "scope_closed": ""}})
    hub.db.del_setting("records_scoped")
    assert hub.scope_problems()  # verify says so
    hub._scopes_ready()
    assert hub.scope_problems() == [] and _row(hub, refs["audit_acme"])["scope"] == refs["acme"]
    assert hub.reach(liam).filter() == want
    assert refs["audit_acme"] not in {r["_id"] for r in hub.db.records.find(hub.reach(liam).filter(["Audit"]))}
    hub.db.records.update({"_id": refs["audit_acme"]}, {"$set": {"scope": "Client/elsewhere"}})
    hub._scopes_ready()  # once for a plan: nothing is read or written again until the types change
    assert _row(hub, refs["audit_acme"])["scope"] == "Client/elsewhere"
    hub.db.records.update({"_id": refs["audit_acme"]}, {"$set": {"scope": refs["acme"]}})


def test_a_record_made_or_changed_by_a_non_member_is_refused_and_automation_is_not_limited(hub):
    """Rule 5: a person cannot add to, change or move a record in a scope they are not in, in words and on the track;
    nothing is written. The hub's own automation is not limited."""
    refs = _world(hub)
    liam, amara = M(hub, "liam"), M(hub, "amara")
    versions = hub.db.record_versions.count({})
    with pytest.raises(Denied, match="Liam Fraser may not add an audit to a client they are not a member of."):
        hub.create_record(liam, "Audit", {"title": "Sneak", "client": {"reference": refs["acme"]}})
    with pytest.raises(Denied, match="Liam Fraser may not add a memo to a client they are not a member of."):
        hub.create_record(liam, "Memo", {"text": "Sneak", "audit": {"reference": refs["audit_acme"]}})
    with pytest.raises(Denied, match="Liam Fraser may not change this audit: not a member of the client."):
        hub.update_record(liam, refs["audit_acme"], {"title": "Mine now"})
    with pytest.raises(Denied, match="Liam Fraser may not change this client: not a member of the client."):
        hub.update_record(liam, refs["acme"], {"name": "Mine now"})
    assert hub.db.record_versions.count({}) == versions
    assert hub.records.read(*refs["audit_acme"].split("/"))["title"] == "Audit of acme"
    assert {e["data"]["scope"] for e in _denied(hub)} == {"Client"} and len(_denied(hub)) == 4
    hub.update_record(AUTOMATION, refs["audit_acme"], {"title": "Renamed by a step"})
    made = hub.create_record(AUTOMATION, "Audit", {"title": "Filed", "client": {"reference": refs["acme"]}})
    assert made["title"] == "Filed" and hub.records.read(*refs["audit_acme"].split("/"))["title"] == "Renamed by a step"
    hub.update_record(amara, refs["audit_acme"], {"title": "Back"})  # a member writes as ever


def test_a_record_moved_to_another_scope_follows_its_members_and_needs_reach_to_both(hub):
    """Rule 4: moving a record to another scope needs reach to the one it leaves and the one it enters; its row and its
    parts' rows follow, in the write; who is in the new scope sees it and who was in the old one no longer does."""
    refs = _world(hub)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    with pytest.raises(Denied, match="Amara Okafor may not move this audit to another client: not a member of it."):
        hub.update_record(amara, refs["audit_acme"], {"client": {"reference": refs["bolt"]}})
    with pytest.raises(Denied, match="Liam Fraser may not change this audit: not a member of the client."):
        hub.update_record(liam, refs["audit_acme"], {"client": {"reference": refs["bolt"]}})
    assert _row(hub, refs["audit_acme"])["scope"] == refs["acme"]
    memo_versions = hub.db.record_versions.count({"type": "Memo"})
    hub.update_record(noor, refs["audit_acme"], {"client": {"reference": refs["bolt"]}})  # reach to both: the override
    assert _row(hub, refs["audit_acme"])["scope"] == refs["bolt"]
    assert _row(hub, refs["memo"])["scope"] == refs["bolt"]  # the part followed, in the same write
    assert hub.db.record_versions.count({"type": "Memo"}) == memo_versions  # and was not rewritten
    assert hub.read_record(liam, refs["audit_acme"])["client"]["reference"] == refs["bolt"]
    assert hub.read_record(liam, refs["memo"])["text"] == "Seen"
    with pytest.raises(Denied, match="you may not open this audit"):
        hub.read_record(amara, refs["audit_acme"])
    assert hub.reach(amara).keeps_from(refs["memo"])


def test_members_changed_in_one_write_rewrite_no_scoped_record_and_the_next_request_sees_it(hub):
    """Rule 9: the member list is one record's write: no record under the scope is touched (same version, same
    time), the removed ids reach ``_scope_members_changed`` in that write's transaction, and a member added or removed
    is in or out on their next request, with nothing kept between requests."""
    refs = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    seen = []
    hub._scope_members_changed = lambda actor, rec, removed: seen.append((actor["id"], rec["name"], removed))
    audit = _row(hub, refs["audit_acme"])
    before = hub.reach(liam)  # one built before: a request's own
    assert before.keeps_from(refs["audit_acme"])
    hub.update_record(amara, refs["acme"], {"people": ["amara", "rana", "scribe-agent", "liam"]})
    assert seen == []
    after = _row(hub, refs["audit_acme"])
    assert (after["version"], after["updated_at"]) == (audit["version"], audit["updated_at"])
    assert hub.read_record(liam, refs["audit_acme"])["title"] == "Audit of acme"  # the next request
    hub.update_record(amara, refs["acme"], {"people": ["amara", "rana"]})
    assert seen == [("amara", "Acme", ["scribe-agent", "liam"])]
    with pytest.raises(Denied):
        hub.read_record(liam, refs["audit_acme"])
    assert _row(hub, refs["acme"])["scope_members"] == ["amara", "rana"]


def test_the_last_member_of_a_limited_scope_leaves_only_with_an_override_role(hub):
    """Rule 5: taking the last member off a limited scope is refused ("a client needs at least one member") unless the
    writer holds an override role; an open scope may be emptied."""
    refs = _world(hub)
    liam, amara, noor = M(hub, "liam"), M(hub, "amara"), M(hub, "noor")
    with pytest.raises(Invalid, match="a client needs at least one member: add someone before taking the last one off"):
        hub.update_record(liam, refs["bolt"], {"people": []})
    assert _row(hub, refs["bolt"])["scope_members"] == ["liam"]
    hub.update_record(amara, refs["cove"], {"people": []})  # open: nobody is kept out by an empty list
    hub.update_record(noor, refs["bolt"], {"people": []})
    assert _row(hub, refs["bolt"])["scope_members"] == []
    with pytest.raises(Denied):
        hub.read_record(liam, refs["audit_bolt"])


def test_a_member_field_of_a_record_in_a_limited_scope_names_only_its_members(hub):
    """Rule 6 (the writing side): a member field on a record in a limited scope (a reviewer) names a member of the
    scope or who holds the override role; a record in an open scope names anyone unless the scope lists its members (then only them); what the record already named is kept."""
    refs = _world(hub)
    amara = M(hub, "amara")
    with pytest.raises(Invalid) as e:
        hub.update_record(amara, refs["audit_acme"], {"reviewer": "liam"})
    assert e.value.problems == ["Reviewer: Liam Fraser is not a member of this client, so cannot be picked"]
    hub.update_record(amara, refs["audit_acme"], {"reviewer": "rana"})  # a member
    hub.update_record(amara, refs["audit_acme"], {"reviewer": "noor"})  # an override holder
    hub.update_record(amara, refs["audit_acme"], {"reviewer": "scribe-agent"})  # an agent in the list
    with pytest.raises(Invalid, match="has problems") as e:
        hub.update_record(amara, refs["audit_acme"], {"reviewer": "service-admin-agent"})
    assert "not a member of this client" in e.value.problems[0]
    # an open scope that lists its members names only them too (who reads it is not who is named); one that lists no one
    # names anyone
    with pytest.raises(Invalid) as e:
        hub.update_record(amara, refs["audit_cove"], {"reviewer": "liam"})
    assert e.value.problems == ["Reviewer: Liam Fraser is not a member of this client, so cannot be picked"]
    hub.update_record(amara, refs["audit_cove"], {"reviewer": "amara"})
    hub.update_record(amara, refs["cove"], {"people": []})
    hub.update_record(amara, refs["audit_cove"], {"reviewer": "liam"})
    hub.update_record(amara, refs["audit_acme"], {"title": "Still named"})  # an agent already there stays


def test_an_agent_not_in_the_list_gets_a_stub_and_one_in_it_the_record(hub):
    """Rule 7 (the core of it): an agent is a member like a person: listed it reaches, not listed it is kept out,
    and an override role works for it as for a person."""
    refs = _world(hub)
    scribe, admin = M(hub, "scribe-agent"), M(hub, "service-admin-agent")
    rec = hub.records.read(*refs["audit_acme"].split("/"))
    assert hub.redact(scribe, rec)["title"] == "Audit of acme"
    assert hub.redact(admin, rec)["meta"]["withheld"]["scope"] is True
    hub.add_member(M(hub, "rana"), {"id": "sweeper", "kind": "agent", "name": "Sweeper", "sponsor": "noor",
                                    "roles": ["workshop-assistant"]})
    hub.approve_roles(M(hub, "amara"), "sweeper")
    assert hub.redact(M(hub, "sweeper"), rec)["title"] == "Audit of acme"


def test_a_directive_and_reach_both_apply_and_kept_from_asks_both(hub):
    """Rule 8: ``kept_from`` is a subject's directive or reach: a record in reach is not kept, one out of reach is,
    whatever a directive says, and a ref that names nothing is kept from no one."""
    refs = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    assert not hub.kept_from(amara, refs["audit_acme"]) and hub.kept_from(liam, refs["audit_acme"])
    assert not hub.kept_from(liam, refs["plain"]) and not hub.kept_from(liam, None)
    assert not hub.kept_from(AUTOMATION, refs["audit_acme"])
    assert hub.reach(None).keeps_from(refs["audit_acme"]) and not hub.reach(None).keeps_from(refs["audit_cove"])
    assert hub.graph_reach(liam, refs["audit_acme"], "client")  # the graph's walk keeps the name it had


def test_a_type_change_with_no_scope_hides_nothing_and_a_limited_scope_limits_at_once(hub):
    """Rule 10: a type made a scope or put under one has its records' columns given in the approval; with a
    ``restricted`` field only a scope with it true is limited, so nothing hides on upgrade; making one limited
    limits it at once; a column that disagrees with its record is a problem of ``verify`` until ``give_scopes``
    writes it again."""
    amara, liam = M(hub, "amara"), M(hub, "liam")
    plain_client = CLIENT.replace('[members]\nfield = "people"\noverride = ["workshop-assistant"]\nrestricted = "private"\n', "")
    plain_engagement = ENGAGEMENT.replace('[access]\nscope = "client"\n', "")
    for src in (plain_client, plain_engagement, AUDIT, MEMO):
        _in_force(hub, src)
    old = hub.create_record(amara, "Client", {"name": "Old", "people": ["amara"]})
    audit = hub.create_record(amara, "Audit", {"title": "Before", "client": {"reference": f"Client/{old['id']}"}})
    memo = hub.create_record(amara, "Memo", {"text": "Before", "audit": {"reference": f"Audit/{audit['id']}"}})
    audit_ref = f"Audit/{audit['id']}"
    assert hub.scoped_types() == AT_FIRST and "scope" not in _row(hub, audit_ref)
    assert hub.read_record(liam, audit_ref)["title"] == "Before"
    _in_force(hub, CLIENT)
    _in_force(hub, ENGAGEMENT)
    assert _row(hub, f"Client/{old['id']}")["scope_closed"] is False  # no private flag: open
    assert _row(hub, audit_ref)["scope"] == f"Client/{old['id']}"
    assert _row(hub, f"Memo/{memo['id']}")["scope"] == f"Client/{old['id']}"
    assert hub.read_record(liam, audit_ref)["title"] == "Before"  # nothing hid on the change
    assert hub.scope_problems() == [] and hub.records.scope_disagreements() == []
    hub.update_record(amara, f"Client/{old['id']}", {"private": True})  # limited: at once
    assert hub.reach(liam).keeps_from(audit_ref)
    with pytest.raises(Denied):
        hub.read_record(liam, audit_ref)
    hub.db.records.update({"_id": audit_ref}, {"$set": {"scope": "Client/elsewhere"}})  # a column that lies
    (problem,) = hub.scope_problems()
    assert problem.startswith("records: 1 record keep a scope that is not the one their record says (Audit/")
    assert hub.records.give_scopes() == 1 and hub.scope_problems() == []
    assert _row(hub, audit_ref)["scope"] == f"Client/{old['id']}"
    hub.db.records.update({"_id": f"Client/{old['id']}"}, {"$unset": {"scope": "", "scope_members": "", "scope_closed": ""}})
    assert hub.records.give_scopes(chunk=2) == 1 and _row(hub, f"Client/{old['id']}")["scope_members"] == ["amara"]
    assert hub.verify()["ok"]


def test_a_record_that_names_no_scope_is_open_to_its_readers(hub):
    """Rule 10: a record of a scoped type that names no scope (made before the field was required) is open to every
    reader of its scheme."""
    refs = _world(hub)
    liam = M(hub, "liam")
    rec = {"resourceType": "Audit", "id": "loose", "title": "No client"}
    assert hub.reach(liam).scope_of(rec) is None and not hub.reach(liam).keeps_from(rec)
    assert hub.redact(liam, rec) == rec
    hub.records.create("Audit", {k: v for k, v in rec.items() if k != "resourceType"})
    assert _row(hub, next(r["_id"] for r in hub.db.records.find({"data.title": "No client"})))["scope"] is None
    assert not hub.reach(liam).keeps_from(next(r["_id"] for r in hub.db.records.find({"data.title": "No client"})))
    assert refs


# -------------------------------------------------------------------------------------------------------- the checks
def test_a_type_under_a_scope_names_a_required_reference_of_one_value(hub):
    """Check: ``[access] scope`` is a field that refers to one record, is required and holds one value; the refusals say
    which."""
    assert _parse_refused(ENGAGEMENT.replace('scope = "client"', 'scope = "nope"'))[0].startswith(
        "access.scope: there is no field 'nope'")
    assert _parse_refused(ENGAGEMENT.replace('scope = "client"', 'scope = "title"')) == [
        "access.scope: title is string; it is a reference to one record"]
    assert _parse_refused(ENGAGEMENT.replace('target = "Client"\nrequired = true', 'target = "Client"')) == [
        "access.scope: client is required: a record never exists outside a scope, so it names one"]
    assert _parse_refused(ENGAGEMENT.replace('target = "Client"', 'target = "Client"\nlist = true')) == [
        "access.scope: client is a list of reference; it is a reference to one record"]
    assert _parse_refused(ENGAGEMENT.replace("[access]", "[acess]"))[0].startswith('top level: unknown key "acess"')
    assert _parse_refused(ENGAGEMENT.replace('scope = "client"', 'scope = "client"\nwho = 1')) == [
        'access: unknown key "who"']


def test_a_scope_lists_its_members_in_a_member_field_that_holds_a_list(hub):
    """Check: ``[members] field`` is a member field of several values; ``restricted`` a boolean; ``override`` a list of
    roles (the catalog says which is no role)."""
    assert _parse_refused(CLIENT.replace('field = "people"', 'field = "name"')) == [
        "members.field: name is string; a record lists its members in a field of type member that holds a list "
        '("list": true)']
    assert _parse_refused(CLIENT.replace('type = "member"\nlist = true', 'type = "member"')) == [
        "members.field: people is member; a record lists its members in a field of type member that holds a list "
        '("list": true)']
    assert _parse_refused(CLIENT.replace('field = "people"', 'field = "crowd"'))[0].startswith(
        "members.field: name the field that lists its members ('crowd' is not one of its fields")
    assert _parse_refused(CLIENT.replace('restricted = "private"', 'restricted = "name"')) == [
        "members.restricted: name is string; it is a yes or no (boolean) of one value"]
    assert _parse_refused(CLIENT.replace('override = ["workshop-assistant"]', 'override = "workshop-assistant"')) == [
        'members.override: a list of the groups that reach every record of the type, each once, e.g. ["auditor"]']
    assert _refused(hub, CLIENT.replace('["workshop-assistant"]', '["workshop-assistant", "ghost"]')) == ["members.override: there is no group 'ghost'"]


def test_a_scope_is_never_under_a_scope_and_a_part_takes_its_owners_scope(hub):
    """Check: one hop only. A type is not both a scope and under one; a scope type is not a type under a scope; a part
    says no ``[access]`` of its own."""
    both = ENGAGEMENT.replace("[access]", '[members]\nfield = "who"\n[access]').replace(
        '[[field]]\nname = "notes"', '[[field]]\nname = "who"\ntype = "member"\nlist = true\n[[field]]\nname = "notes"')
    assert _parse_refused(both) == ["access: a scope is never itself under [access]: one hop only, no chains of scopes"]
    for src in TYPES[:2]:
        _in_force(hub, src)
    chained = ENGAGEMENT.replace('id = "Engagement"', 'id = "Outer"').replace('key = "ENG"', 'key = "OUT"').replace(
        'target = "Client"', 'target = "Engagement"').replace("abstract = true\n", "")
    assert _refused(hub, chained) == [
        "access.scope: client refers to Engagement (Engagement), which is not a scope: it has no [members], so it lists "
        "nobody its records could be limited to"]
    assert _parse_refused(MEMO.replace('title = "{text}"', 'title = "{text}"\n[access]\nscope = "audit"')) == [
        "access: a part takes its owner's scope: leave [access] to the type that owns it"]
    anywhere = ENGAGEMENT.replace('target = "Client"', 'target = "*"').replace('id = "Engagement"', 'id = "Anywhere"').replace(
        'key = "ENG"', 'key = "ANY"')
    assert _refused(hub, anywhere) == ["access.scope: client may refer to any record; it names a scope: a type with [members]"]


def test_scopes_work_in_nova_s_own_store_only(hub, monkeypatch):
    """Check: an organization whose records are in a store of another kind (one with no ``give_scopes``) cannot filter in the
    query, so a type with ``[members]`` or ``[access]`` is refused there."""
    monkeypatch.delattr(LocalRecordStore, "give_scopes")
    expect = ("a scope ([members], [access]): this organization keeps its records in a store of their own, "
              "which cannot be filtered by who is in a record: a type is scoped only in Nova's own store")
    assert expect in _refused(hub, CLIENT)
    assert hub.propose("type", M(hub, "rana"), PLAIN)  # an unscoped type is fine anywhere


def test_no_portal_kind_is_about_a_record_in_a_scope(hub):
    """Check: a portal shows a person their own records, and a person on it is no member of a scope: a kind, an upload or
    a checklist about a type with ``[members]`` or ``[access]`` (or under one) is refused in the pack's own check."""
    docs = {"Engagement": ENGAGEMENT, "Audit": AUDIT, "Plain": PLAIN}
    pack = types.SimpleNamespace(all_parts=lambda: [types.SimpleNamespace(type_sources=docs)])
    ab = {"type": "Audit", "when": "true", "input": "audit"}
    out = portal.about_problems("kinds.visit", ab, pack, ["Customer"], {"audit": {"type": "reference"}}, set())
    assert out == ["kinds.visit.about.type: an Audit falls under a scope ([members] or [access]): a person on the portal is "
                   "no member of one, so a kind is never about it"]
    out = portal.checklist_problems("checklists.x", {"label": "x", "type": "Audit", "items": "i"}, pack, ["Customer"])
    assert out[-1] == ("checklists.x.type: an Audit falls under a scope ([members] or [access]): a person on the portal is "
                       "no member of one, so a checklist is never about it") or any("falls under a scope" in o for o in out)
    ab["type"] = "Plain"
    assert not any("falls under a scope" in o for o in portal.about_problems(
        "kinds.visit", ab, pack, ["Customer"], {"audit": {"type": "reference"}}, set()))


def test_without_a_restricted_field_every_scope_is_limited_and_none_may_list_nobody(hub):
    """Check: a scope type with no ``restricted`` field limits every record; making a type that way is refused while
    a record of it lists no member (it would be seen only by an override role)."""
    amara = M(hub, "amara")
    plain_client = CLIENT.replace('[members]\nfield = "people"\noverride = ["workshop-assistant"]\nrestricted = "private"\n', "")
    _in_force(hub, plain_client)
    hub.create_record(amara, "Client", {"name": "Nobody's", "people": []})
    hub.create_record(amara, "Client", {"name": "Somebody's", "people": ["amara"]})
    all_limited = CLIENT.replace('restricted = "private"\n', "")
    (problem,) = _refused(hub, all_limited)
    assert problem.startswith("members: without a field that says which are limited (restricted), every client is "
                              "limited to its members; 1 of them list none (Client/")
    assert problem.endswith(") and would be seen only by an override group: give them members first")


TICKET = """id = "Ticket"
label = "Ticket"
scheme = "workshop-service"
title = "{code}: {summary}"
unique = ["code"]
[access]
scope = "client"
[[field]]
name = "code"
required = true
[[field]]
name = "summary"
[[field]]
name = "client"
label = "Client"
type = "reference"
target = "Client"
required = true
"""


def test_a_clash_on_a_unique_value_names_the_other_record_only_to_who_reaches_it(hub):
    """A unique key that another record of a scope the writer is not in already holds says only that the value is taken:
    no title and no link (the other record is out of reach). One they reach is named as before."""
    refs = _world(hub)
    _in_force(hub, TICKET)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.create_record(amara, "Ticket", {"code": "T-1", "summary": "Hush money", "client": {"reference": refs["acme"]}})
    with pytest.raises(Invalid, match="not unique") as e:
        hub.create_record(liam, "Ticket", {"code": "t-1 ", "client": {"reference": refs["bolt"]}})
    assert e.value.problems == ["Code: t-1  is already taken"], e.value.problems
    assert "Hush" not in json.dumps(e.value.problems) and "Ticket/" not in json.dumps(e.value.problems)
    own = hub.create_record(liam, "Ticket", {"code": "T-2", "client": {"reference": refs["bolt"]}})
    with pytest.raises(Invalid) as e:  # a change to a value the other holds is told alike
        hub.update_record(liam, f"Ticket/{own['id']}", {"code": "T-1"})
    assert e.value.problems == ["Code: T-1 is already taken"], e.value.problems
    with pytest.raises(Invalid) as e:  # who reaches it is told what has it
        hub.create_record(amara, "Ticket", {"code": "T-1", "client": {"reference": refs["cove"]}})
    assert e.value.problems == ["Code: another ticket already has T-1 (T-1: Hush money)"], e.value.problems
    with pytest.raises(Invalid) as e:  # the hub's own automation is not limited
        hub.create_record(AUTOMATION, "Ticket", {"code": "T-1", "client": {"reference": refs["bolt"]}})
    assert "(T-1: Hush money)" in e.value.problems[0]


# ------------------------------------------------------------------------------ write checks name no record out of reach
SQUAD = """id = "Squad"
label = "Squad"
scheme = "workshop-service"
title = "{name}"
[members]
field = "people"
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "code"
label = "Code"
required = true
key_code = true
[[field]]
name = "people"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
"""


def _squads(hub):
    """Squad Alfa (code ALFA, private; Amara), Bravo (BETA, private; Liam), Open (OPEN, not private; Liam)."""
    _in_force(hub, SQUAD)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    return (amara, liam,
            hub.create_record(amara, "Squad", {"name": "Alfa", "code": "ALFA", "people": ["amara"], "private": True}),
            hub.create_record(liam, "Squad", {"name": "Bravo", "code": "BETA", "people": ["liam"], "private": True}),
            hub.create_record(liam, "Squad", {"name": "Open", "code": "OPEN", "people": ["liam"], "private": False}))


def test_a_key_code_held_by_a_scope_out_of_reach_is_only_said_to_be_taken(hub):
    """A code another scope holds, which the writer is not in, is refused as taken: no title of that scope, no key
    wording. A code a scope they reach (or an open one) holds is named as before, and automation is told it too."""
    amara, liam, alfa, bravo, _ = _squads(hub)
    ref = f"Squad/{alfa['id']}"
    for change in (lambda: hub.update_record(amara, ref, {"code": "BETA"}),
                   lambda: hub.create_record(amara, "Squad", {"name": "New", "code": "BETA", "people": ["amara"]})):
        with pytest.raises(Invalid) as e:
            change()
        assert e.value.problems == ["Code: BETA is already taken"], e.value.problems
        assert "Bravo" not in json.dumps(e.value.problems)
    with pytest.raises(Invalid) as e:  # an open scope is reached by every reader: named
        hub.update_record(amara, ref, {"code": "OPEN"})
    assert e.value.problems == ["Code: the squad Open already has the code OPEN"], e.value.problems
    with pytest.raises(Invalid) as e:  # the hub's own automation is not limited
        hub.update_record(AUTOMATION, ref, {"code": "BETA"})
    assert e.value.problems == ["Code: the squad Bravo already has the code BETA"], e.value.problems


def test_a_code_that_began_keys_and_is_held_by_nothing_is_not_said_to_start_keys_to_a_member(hub):
    """"already starts the keys of other records (ZED-1...)" says that records are keyed so: a person is told only that
    the code is taken; automation keeps the wording."""
    amara, _, alfa, _, _ = _squads(hub)
    ref = f"Squad/{alfa['id']}"
    hub.db.counters.find_one_and_update({"_id": "key:ZED"}, {"$setOnInsert": {"n": 3}}, upsert=True)
    with pytest.raises(Invalid) as e:
        hub.update_record(amara, ref, {"code": "ZED"})
    assert e.value.problems == ["Code: ZED is already taken; choose another"], e.value.problems
    with pytest.raises(Invalid) as e:
        hub.update_record(AUTOMATION, ref, {"code": "ZED"})
    assert e.value.problems == ["Code: ZED already starts the keys of other records (ZED-1...); choose another"]


def test_a_claim_on_a_code_a_scope_out_of_reach_holds_says_only_that_it_is_taken(hub):
    """The claim itself (the guard when two writes race, ``_claim_code``) refuses as the check does."""
    amara, _, alfa, bravo, _ = _squads(hub)
    rt = hub.record_type("Squad")
    mine = f"Squad/{alfa['id']}"
    with pytest.raises(Invalid) as e, hub.db:
        hub._claim_code(rt, rt.code_field, "BETA", mine, refuse=True, member=amara)
    assert e.value.problems == ["Code: BETA is already taken"], e.value.problems
    with pytest.raises(Invalid) as e, hub.db:
        hub._claim_code(rt, rt.code_field, "BETA", mine, refuse=True, member=AUTOMATION)
    assert e.value.problems == ["Code: the squad Bravo already has the code BETA"], e.value.problems


CRATE = """id = "Crate"
label = "Crate"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "site"
"""
PARCEL = """id = "Parcel"
label = "Parcel"
scheme = "workshop-service"
title = "{name}"
[access]
scope = "squad"
[[field]]
name = "name"
required = true
[[field]]
name = "squad"
type = "reference"
target = "Squad"
required = true
[[field]]
name = "site"
[[field]]
name = "crate"
type = "reference"
target = "Crate"
rel = "crate"
same = "site"
"""


def test_a_shared_field_held_by_records_out_of_reach_does_not_name_them(hub):
    """A crate whose site changes while parcels keep the old one is refused. Parcels in a squad the writer is not in are
    counted as records they are not a member of: no title, no key, no field label. Those they reach are named."""
    amara, liam, alfa, bravo, _ = _squads(hub)
    _in_force(hub, CRATE)
    _in_force(hub, PARCEL)
    hub.update_record(liam, f"Squad/{bravo['id']}", {"people": ["liam", "amara"]})  # amara is in both for now
    crate = hub.create_record(amara, "Crate", {"name": "C", "site": "north"})
    cref = f"Crate/{crate['id']}"
    ref = {"reference": cref}
    hub.create_record(amara, "Parcel", {"name": "Visible", "site": "north", "crate": ref,
                                        "squad": {"reference": f"Squad/{alfa['id']}"}})
    hub.create_record(amara, "Parcel", {"name": "Secret", "site": "north", "crate": ref,
                                        "squad": {"reference": f"Squad/{bravo['id']}"}})
    hub.update_record(liam, f"Squad/{bravo['id']}", {"people": ["liam"]})  # and now not
    with pytest.raises(Invalid) as e:
        hub.update_record(amara, cref, {"site": "south"})
    (said,) = e.value.problems
    assert "Visible" in said and "a record you are not a member of" in said and "Secret" not in said, said
    hub.update_record(amara, f"Parcel/{hub.records.search('Parcel', text='Visible')[0]['id']}", {"crate": None})
    with pytest.raises(Invalid) as e:  # only the one they do not reach is left: said with nothing of it
        hub.update_record(amara, cref, {"site": "south"})
    assert e.value.problems == ["Site: a record you are not a member of has this crate in its old site, so it cannot "
                                "change until that one is cleared by a member"], e.value.problems
    with pytest.raises(Invalid) as e:  # the hub's own automation is not limited
        hub.update_record(AUTOMATION, cref, {"site": "south"})
    assert "Secret has this crate as its crate" in e.value.problems[0], e.value.problems


NODE = """id = "Node"
label = "Node"
scheme = "workshop-service"
title = "{name}"
[access]
scope = "squad"
[[field]]
name = "name"
required = true
[[field]]
name = "squad"
type = "reference"
target = "Squad"
required = true
[[field]]
name = "next"
type = "reference"
target = ["Node"]
rel = "next"
graph = { down = "Leads to", up = "Led from" }
"""


def test_a_loop_through_records_out_of_reach_names_them_neutrally(hub):
    """A reference that would close a loop lists the titles on it; one on the loop the writer is not a member of is
    shown as "a record you are not a member of". A loop of records they reach is listed as before."""
    amara, liam, alfa, bravo, _ = _squads(hub)
    _in_force(hub, NODE)
    sq = lambda s: {"reference": f"Squad/{s['id']}"}  # noqa: E731
    hub.update_record(liam, f"Squad/{bravo['id']}", {"people": ["liam", "amara"]})
    a = hub.create_record(amara, "Node", {"name": "Ay", "squad": sq(alfa)})
    b = hub.create_record(amara, "Node", {"name": "Bee", "squad": sq(alfa)})
    h = hub.create_record(amara, "Node", {"name": "Hidden", "squad": sq(bravo), "next": {"reference": f"Node/{a['id']}"}})
    hub.update_record(amara, f"Node/{b['id']}", {"next": {"reference": f"Node/{h['id']}"}})
    with pytest.raises(Invalid) as e:  # the loop is Ay → Bee → Hidden → Ay while she is in both
        hub.update_record(amara, f"Node/{a['id']}", {"next": {"reference": f"Node/{b['id']}"}})
    assert "Hidden" in e.value.problems[0], e.value.problems
    hub.update_record(liam, f"Squad/{bravo['id']}", {"people": ["liam"]})
    with pytest.raises(Invalid) as e:
        hub.update_record(amara, f"Node/{a['id']}", {"next": {"reference": f"Node/{b['id']}"}})
    assert e.value.problems == ["Node: Leads to would lead back to itself: Ay → Bee → a record you are not a member "
                                "of → Ay"], e.value.problems
    with pytest.raises(Invalid) as e:  # the hub's own automation is not limited
        hub.update_record(AUTOMATION, f"Node/{a['id']}", {"next": {"reference": f"Node/{b['id']}"}})
    assert "Hidden" in e.value.problems[0]


def test_an_id_taken_by_a_record_out_of_reach_is_only_said_to_be_taken(hub):
    """An explicit id on create that a record out of the writer's reach has says the id is taken, not what has it
    (its type, in a family). A record they reach is named by its address as before. (Judged: an explicit id is rare and
    the writer typed it, so the answer "taken" tells them nothing a unique value does not; the type is what was cheap
    to leave out.)"""
    refs = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    taken = refs["audit_bolt"].split("/", 1)[1]
    mine = refs["audit_acme"].split("/", 1)[1]
    new = lambda who, rid, k: hub.create_record(who, "Audit", {"id": rid, "title": "Again",  # noqa: E731
                                                               "client": {"reference": refs[k]}})
    with pytest.raises(Invalid) as e:
        new(amara, taken, "acme")
    assert str(e.value) == f"the id {taken} is already taken", str(e.value)
    with pytest.raises(Invalid) as e:
        new(amara, mine, "acme")
    assert str(e.value).startswith(f"there is an Audit/{mine} already"), str(e.value)
    with pytest.raises(Invalid) as e:
        new(AUTOMATION, taken, "bolt")
    assert str(e.value).startswith(f"there is an Audit/{taken} already")


ROLE_CLIENT = CLIENT.replace('override = ["workshop-assistant"]\n', 'roles = "reach"\n') + """[[field]]
name = "reach"
label = "Roles that may see it"
type = "string"
list = true
people = true
"""


def test_a_role_a_scope_record_lists_reaches_that_record_alone_and_no_other(hub):
    """Rule 2, for one record (core 1.26): a scope type with no override of its own, that says ``roles``, is reached by a
    holder of a role the scope record lists, and only that record and what falls under it. A scope listing none stays
    private to its people, as the filter and the record check agree."""
    refs = _world(hub)
    _in_force(hub, ROLE_CLIENT)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    assert hub.reach(noor).keeps_from(refs["audit_acme"])  # no scope lists the role yet
    acme = hub.records.read(*refs["acme"].split("/"))
    hub.update_record(amara, refs["acme"], {**acme, "reach": ["workshop-assistant"]})
    assert _row(hub, refs["acme"])["scope_roles"] == ["workshop-assistant"] and _row(hub, refs["bolt"])["scope_roles"] == []
    assert hub.read_record(noor, refs["audit_acme"])["title"] == "Audit of acme"  # Acme lists her role
    assert hub.read_record(noor, refs["memo"])["text"] == "Seen"
    with pytest.raises(Denied, match="not a member of this client"):
        hub.read_record(noor, refs["audit_bolt"])  # Bolt lists none: private to Liam
    assert hub.reach(liam).keeps_from(refs["audit_acme"])  # a role is no one else's key
    every = {r["_id"] for r in hub.db.records.find({}, fields=["_id"])}
    for who in ("amara", "liam", "noor", "rana"):
        reach = hub.reach(M(hub, who))
        got = {r["_id"] for r in hub.db.records.find(reach.filter() or {}, fields=["_id"])}
        assert got == {ref for ref in every if not reach.keeps_from(ref)}, who
    assert not hub.reach(noor).reaches_whole("Client")
    assert "workshop-assistant" in hub.scope_override_roles(liam).get("Client", set())  # a role that reaches more than Liam does


# ------------------------------------------------------------------------------------- groups a scope record lists
CREWED = CLIENT.replace('restricted = "private"', 'restricted = "private"\nroles = "crew"') + """[[field]]
name = "crew"
label = "Crews"
type = "string"
list = true
"""
NOTE = """id = "Note"
label = "Note"
scheme = "workshop-service"
parent = "parent"
title = "{title}"
[access]
scope = "client"
[[field]]
name = "title"
required = true
[[field]]
name = "client"
label = "Client"
type = "reference"
target = "Client"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Note"]
rel = "parent"
"""


def test_a_group_a_scope_record_lists_is_one_the_organization_has_and_taking_it_off_takes_its_holders_off(hub):
    _in_force(hub, CREWED)
    amara = M(hub, "amara")
    with pytest.raises(Invalid) as e:
        hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara"], "crew": ["night-shift"], "private": True})
    assert e.value.problems == ["Crews: there is no group 'night-shift': choose from the groups the organization has"]
    acme = hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara"], "crew": ["workshop-technician"],
                                               "private": True})
    ref = f"Client/{acme['id']}"
    holders = [m["id"] for m in hub.members() if "workshop-technician" in hub.roles_of(m["id"])]
    assert holders and not hub.reach(M(hub, holders[0])).keeps_from(ref)
    seen = []
    hub._scope_members_changed = lambda actor, rec, removed: seen.append(removed)
    hub.update_record(amara, ref, {"crew": []})
    assert len(seen) == 1 and sorted(seen[0]) == sorted(holders)   # their work on it is taken back as a member's is


def test_the_way_up_from_a_record_ends_below_one_the_reader_may_not_reach(hub):
    for src in (CLIENT, NOTE):
        _in_force(hub, src)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    mine = hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara"], "private": True})
    open_ = hub.create_record(amara, "Client", {"name": "Cove", "people": ["amara"], "private": False})
    note = lambda title, client, **more: hub.create_record(amara, "Note", {"title": title, "client": {"reference": client}, **more})
    top = f"Note/{note('Top', 'Client/' + mine['id'])['id']}"
    under = f"Note/{note('Under', 'Client/' + open_['id'], parent={'reference': top})['id']}"
    assert [r["title"] for r in hub.ancestors(amara, under)] == ["Top"]
    assert hub.reach(liam).keeps_from(top) and not hub.reach(liam).keeps_from(under)
    assert hub.ancestors(liam, under) == []


def test_the_notice_of_a_failed_step_quotes_no_error_about_a_record_of_another_limited_scope(hub):
    """The notice goes to whoever is on duty, who may be out of that scope's reach, and an error quotes what it was working
    on: said only for a run about the scope's own record."""
    refs = _world(hub)
    said = lambda record, named: hub.engine._why_failed({"record": record, "ctx": {"step": {"reference": named}}, "input": {}},
                                                        ValueError("no price for Acme"))
    assert said(refs["plain"], refs["audit_acme"]) == ""
    assert said(refs["audit_acme"], refs["audit_acme"]) == ": no price for Acme"
    assert said(refs["plain"], refs["audit_cove"]) == ": no price for Acme"    # an open client keeps nobody out


def test_what_remembers_a_reach_stands_in_for_one_wherever_one_is_given():
    """``KeptMemo`` is handed to all that take a reach (``Hub.may``, ``set_apart``): it answers whatever one does, each record asked of once."""
    asked = []
    said = {n: object() for n in dir(Reach) if not n.startswith("_") and n not in ("kept_by", "keeps_from")}
    memo = KeptMemo(types.SimpleNamespace(**said, kept_by=lambda ref: asked.append(ref) or ("limit" if ref == "Memo/a" else None)))
    assert {n: getattr(memo, n) for n in said} == said and "limits_on" in said
    assert [memo.kept_by("Memo/a"), memo.keeps_from("Memo/a"), memo.kept_by("Memo/b"), memo.keeps_from("Memo/b")] == ["limit", True, None, False]
    assert asked == ["Memo/a", "Memo/b"]
