"""Standard, the permission specification every organization has (#682, ``nova/permission_lines.py``): it says what the record types and the
access lists say, so nobody may do more, or less, than before; it goes on saying it whatever changes; and a type it does not name is
closed to everybody."""
import json
from types import SimpleNamespace

import pytest

from conftest import M, tree_org
from dmstree import in_force, link, ref
from nova import approved, cli, mcp, permission_lines as lines
from nova import specifications
from nova.access_edit import ACTIONS
from nova.hub import Denied, Hub, Invalid, member_ref
from nova.web.server import App
from test_kept_in_a_place import QUOTE, places, quote  # noqa: F401 - places is a fixture
from test_module_added_pages import _at
from test_web import call, server, token  # noqa: F401 - server is a fixture

HUB = {"id": "hub", "kind": "automation", "name": "Nova"}


@pytest.fixture
def org(hub):
    """The test organization with document control: spaces, and types that are kinds of others."""
    tree_org(hub)
    return hub


def standard(h) -> list[dict]:
    return specifications.says(h, lines.STANDARD)["lines"]


def line_of(h, tid: str) -> dict | None:
    return next((x for x in standard(h) if tid in x["types"]), None)


def who_may(h) -> dict:
    """Everybody, everything they may do with a type, and whether there is anything to it: asked, not read from a list."""
    return {(m["id"], a, t): bool(h.may(m, a, t)) for m in h.members() for a in (*ACTIONS, "comment") for t in h.record_types() if t != lines.TYPE}


def from_before(h) -> None:
    """The organization as it is when it comes from a Nova that had no permission specifications."""
    for coll, which in (("type_versions", {"type_id": lines.TYPE}), ("data_classes", {"_id": lines.SCHEME}), ("records", {"type": lines.TYPE}),
                        ("record_versions", {"type": lines.TYPE}), ("links", {"from_ref": lines.STANDARD})):
        assert h.db[coll].delete(which)
    h._defs_reset()


def holds(h) -> None:
    """Standard is in step: each type goes by the scheme it names, and each line gives the groups on that scheme's lists."""
    for t, rt in h.record_types().items():
        assert h.lists_for(t) == f"scheme:{rt.data_class}", t
    for x in standard(h):
        now = h.scheme_lists(x["lists"])
        assert {a: x[a] for a in ACTIONS} == {a: now[a] for a in ACTIONS} and x["comment"] == "view", x["lists"]
        assert x["limit"] == ("edit" if set(x["types"]) & {*h.space_types(), h.view_type()} else now["limit"]), x["lists"]


# ------------------------------------------------------------------------------------------------ the update
def test_it_says_what_the_types_and_the_lists_say(org):
    holds(org)
    by_editors = {*org.space_types(), org.view_type()}   # whoever may edit one may limit it
    goes_by = lambda t: next(x for a in (t, *org.record_type_for_reading(t).ancestors) if (x := line_of(org, a)))   # noqa: E731
    assert org.space_types() and {t for t in org.record_types() if goes_by(t)["limit"]} == by_editors and all(x["limit"] in ([], "edit") for x in standard(org))
    for x in standard(org):   # a kind that goes by the type above it is not named beside it
        for t in x["types"]:
            above = [line_of(org, a) for a in org.record_type_for_reading(t).ancestors]
            assert x != next((a for a in above if a), None), t
    rec = org.records.read(*lines.STANDARD.split("/"))
    assert rec["name"] == "Standard" and rec["status"] == approved.IN_FORCE and approved.in_force(org, lines.STANDARD)


def test_an_organization_from_before_goes_on_as_it_was_and_a_second_start_changes_nothing(org):
    now = who_may(org)
    from_before(org)
    assert org.record_type(lines.TYPE) is None and org._permission_lines() is None and who_may(org) == now
    org.keep_groups()
    holds(org)
    assert org._permission_lines() and who_may(org) == now
    last = org.db.events.max("seq")
    org.keep_groups()
    assert org.db.events.max("seq") == last and org.record_version(lines.STANDARD) == 1


def test_it_is_made_whole_or_not_at_all(org, monkeypatch):
    now, real = who_may(org), approved.put
    from_before(org)
    kept = {c: org.db[c].count() for c in ("type_versions", "data_classes", "records", "record_versions", "events")}

    def stop(h, brought):   # its type is made, and Standard is not
        if brought[0][0] == lines.TYPE:
            raise OSError("the disk is full")
        return real(h, brought)
    monkeypatch.setattr(approved, "put", stop)
    with pytest.raises(OSError):
        org.keep_groups()
    assert {c: org.db[c].count() for c in kept} == kept
    assert org.record_type(lines.TYPE) is None and org._permission_lines() is None and who_may(org) == now
    monkeypatch.undo()
    org.keep_groups()
    holds(org)
    assert who_may(org) == now


def test_one_that_would_say_anything_else_is_not_made_and_stops_nothing(org, monkeypatch, caplog, capsys):
    """An organization one of whose types does not fit: it opens, everybody may do what they could, changes go on, and it is said."""
    now, real = who_may(org), lines.standard
    from_before(org)
    monkeypatch.setattr(lines, "standard", lambda h: [x for x in real(h) if "Space" not in x["types"]])
    opened = Hub(None, database=org.db)
    assert opened.pack and opened.pack_problem is None and opened.record_type(lines.TYPE) is not None
    assert not list(org.db.events.find({"action": "organization.groups_failed"}))
    assert opened.records.read(*lines.STANDARD.split("/")) is None and opened._permission_lines() is None
    assert who_may(opened) == now
    label = opened.record_type("Space").label
    monkeypatch.setattr(cli, "Hub", lambda *a, **k: opened)
    capsys.readouterr()
    cli.build_hub(SimpleNamespace(state=None))   # as ``nova serve`` opens it
    said = capsys.readouterr().err
    assert "Everybody may do what they could before" in said and label in said.partition(Hub.PERMISSIONS_NOT_SAID)[2].splitlines()[0]
    assert any(r.levelname == "ERROR" and "Space" in r.getMessage() for r in caplog.records)
    app = App(opened, dev=False)
    page = {who: app.handle("GET", "/records/NovaModule", _at(opened, who), b"")[2].decode() for who in ("rana", "sam")}
    assert "<b>Permissions</b>" in page["rana"] and label in page["rana"].partition("<b>Permissions</b>")[2][:600] and "<b>Permissions</b>" not in page["sam"]
    in_force(opened, QUOTE)   # a definition changes all the same
    assert opened.lists_for("Quote") == "scheme:workshop-billing" and opened.records.read(*lines.STANDARD.split("/")) is None
    row = opened.propose_access(M(opened, "rana"), ("scheme", "workshop-billing"), {**opened.scheme_lists("workshop-billing"), "view": ["workshop-billing"]})
    opened.approve_policy(M(opened, "amara"), "access", "scheme:workshop-billing", row["version"])   # and a list
    assert opened.scheme_lists("workshop-billing")["view"] == ["workshop-billing"]
    now = who_may(opened)
    monkeypatch.setattr(lines, "standard", real)
    opened.keep_groups()   # and once it fits it is made
    holds(opened)
    assert opened.permissions_not_said() == [] and who_may(opened) == now


# ------------------------------------------------------------------------------------------------ in step
def _type_approved(h):
    in_force(h, QUOTE)
    assert "Quote" in line_of(h, "Quote")["types"] and line_of(h, "Quote")["lists"] == "workshop-billing"


def _kind_of_a_type(h):
    in_force(h, {"id": "Memo", "extends": "Document", "label": "Memo"}, {"id": "Invoicing", "extends": "Document", "label": "Invoicing", "scheme": "workshop-billing"})
    assert line_of(h, "Memo") is None and h.lists_for("Memo") == h.lists_for("Document") and line_of(h, "Invoicing")["lists"] == "workshop-billing"


def _moved_to_other_lists(h):
    in_force(h, QUOTE)
    in_force(h, {**QUOTE, "scheme": h.record_type("Document").data_class})
    assert line_of(h, "Quote") == line_of(h, "Document")


def _own_lists(h):
    in_force(h, QUOTE)
    row = h.propose_own_access(M(h, "rana"), "Quote")
    h.approve_policy(M(h, "amara"), "own_access", row["key"], row["version"])
    assert line_of(h, "Quote")["types"] == ["Quote"] and line_of(h, "Quote")["lists"] == row["payload"]["scheme"]


def _a_list_changed(h):
    in_force(h, QUOTE)
    row = h.propose_access(M(h, "rana"), ("scheme", "workshop-billing"), {"delete": ["workshop-manager"]})
    h.approve_policy(M(h, "amara"), "access", row["key"], row["version"])
    assert line_of(h, "Quote")["delete"] == ["workshop-manager"]


def _type_taken_out(h):
    in_force(h, QUOTE)
    home = h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "The yard"})
    h.set_roles(M(h, "rana"), "sam", ["document-author", "workshop-billing", "agent-sponsor"])
    h.approve_roles(M(h, "amara"), "sam")
    kept = ref(h.create_record(M(h, "sam"), "Quote", {"title": "Zephyr", "owned_by": link(home)}))
    h.retire(M(h, "rana"), "type", "Quote", "no longer")
    h.approve_retirement(M(h, "amara"), "type", "Quote")
    assert h.record_type("Quote") is None and "Quote" in line_of(h, "Quote")["types"]
    assert h.read_record(M(h, "sam"), kept)["title"] == "Zephyr" and not h.may(M(h, "jo"), "view", kept)   # its records stay readable, by the same people


@pytest.mark.parametrize("change", [_type_approved, _kind_of_a_type, _moved_to_other_lists, _own_lists, _a_list_changed, _type_taken_out])
def test_it_goes_on_saying_what_the_types_and_the_lists_say(org, change):
    was = org.record_version(lines.STANDARD)
    change(org)
    holds(org)
    assert org.record_version(lines.STANDARD) > was
    ev = org.db.events.find_one({"subject": lines.STANDARD}, sort=[("seq", -1)])
    assert (ev["action"], ev["actor"], ev["data"]["changed"]) == ("record.updated", "hub", ["lines"])


def test_a_change_that_is_undone_leaves_it_as_it_was(org):
    was = standard(org)
    with pytest.raises(OSError), org._definitions_change():
        in_force(org, QUOTE)
        assert org.lists_for("Quote") == "scheme:workshop-billing"   # for the change itself the type goes by the lists it names
        raise OSError("the disk is full")
    assert standard(org) == was and org.record_type("Quote") is None
    holds(org)


def test_a_change_that_waits_or_is_refused_gives_nobody_anything(org):
    in_force(org, QUOTE)
    was, now = standard(org), who_may(org)
    row = org.propose_access(M(org, "rana"), ("scheme", "workshop-billing"), {"view": ["everyone"]})
    draft = org.propose("type", M(org, "rana"), json.dumps({**QUOTE, "scheme": org.record_type("Document").data_class}))
    assert standard(org) == was and who_may(org) == now
    org.withdraw_policy(M(org, "amara"), "access", row["key"], row["version"], "not now")
    org.withdraw(M(org, "amara"), "type", "Quote", draft["version"], "nor this")
    assert standard(org) == was and who_may(org) == now
    row = org.propose_access(M(org, "rana"), ("scheme", "workshop-billing"), {"view": ["everyone"]})
    org.approve_policy(M(org, "amara"), "access", row["key"], row["version"])
    assert line_of(org, "Quote")["view"] == ["everyone"] and org.may(M(org, "jo"), "view", "Quote") and not now["jo", "view", "Quote"]


def test_an_agent_that_joins_a_group_on_its_lists_still_waits_for_a_second_policy_owner(org):
    in_force(org, QUOTE)
    agent = next(m["id"] for m in org.members("agent") if m["status"] == "active" and not org.may(m, "view", "Quote"))
    org.authz.write([("group:workshop-billing", "member", member_ref(M(org, agent)["sponsor"]))])   # (who reaches as far as it will)
    org.set_roles(M(org, "rana"), agent, [*M(org, agent)["roles"], "workshop-billing"])
    assert org.role_request(agent) and not org.may(M(org, agent), "view", "Quote")
    org.approve_roles(M(org, "amara"), agent)
    assert org.may(M(org, agent), "view", "Quote")


# ------------------------------------------------------------------------------------------------ what it does not name
def test_a_type_it_does_not_name_is_closed_to_everybody(places, server):  # noqa: F811
    """The policy owners too: no page, number, search, list, exit or tool has anything of it, and nobody makes one."""
    h, at = places[0], places[1]["space"]
    kept, key = quote(h, at)
    rana, tk = M(h, "rana"), token(h, "rana")
    open_ = [f"/records/{at}", f"/records/{kept}", "/records", "/search?q=Zephyr", "/records/Quote", f"/api/records/{kept}", "/api/records/Quote/$export",
             "/api/events?limit=500"]
    words = lambda x: ("Zephyr overhaul",) if "events" in x else ("Zephyr overhaul", kept, f">{key}<")   # (who audits the track sees that there is one)   # noqa: E731
    told = lambda: [x for x in open_ if any(w in call(server, "GET", x, tk)[1] for w in words(x))]   # noqa: E731
    assert h.may(rana, "view", kept) and set(open_) - {"/records"} <= set(told()) and h.move_groups("Quote")
    approved.put_again(h, lines.STANDARD, {"lines": [{**x, "types": [t for t in x["types"] if t != "Quote"]} for x in standard(h)]}, "without quotes")
    h._defs_reset()
    assert [(m["id"], a) for m in h.members() for a in (*ACTIONS, "comment") if h.may(m, a, kept) or h.may(m, a, "Quote")] == []
    assert told() == [] and h.move_groups("Quote") == [] and h.search_records(rana, None, text="Zephyr") == []
    with pytest.raises(Denied):
        h.search_records(rana, "Quote")
    with pytest.raises(Denied):
        h.create_record(M(h, "sam"), "Quote", {"title": "Another", "owned_by": link(at)})
    assert "Zephyr overhaul" not in json.dumps(mcp.call_tool(h, "core", rana, "find_by_key", {"key": key}))
    assert not any(t["can"][a] for g in h.group_names() for t in h.access_of_group(g)["types"] if t["id"] == "Quote" for a in ACTIONS)
    h.keep_groups()   # Nova keeps Standard in step with the types: it names every one of them
    holds(h)
    assert h.may(rana, "view", kept)


def test_what_is_not_in_force_opens_nothing(org):
    """What it says counts by its approval on the track, whatever the record says it is."""
    doc = next(t for t in org.record_types() if org.may(M(org, "jo"), "view", t))
    org.db.record_versions.update({"type": lines.TYPE}, {"$set": {"data.lines": [{**x, "view": ["everyone"]} for x in standard(org)]}}, many=True)
    org._defs_reset()
    assert specifications.says(org, lines.STANDARD) is None and not org.may(M(org, "jo"), "view", doc) and not org.may(M(org, "rana"), "view", doc)
    org.keep_groups()
    holds(org)
    assert org.may(M(org, "jo"), "view", doc)


# ------------------------------------------------------------------------------------------------ who writes one
def test_nobody_writes_standard_by_hand_and_only_policy_owners_write_another(org):
    owner = next(m for m in org.members("person") if org.is_policy_owner(m))
    was = org.record_version(lines.STANDARD)
    assert {m["id"] for m in org.members() for a in ACTIONS if a != "view" and org.may(m, a, lines.TYPE)} == {m["id"] for m in org.members("person") if org.is_policy_owner(m)}
    for who in (owner, HUB):
        for write in (lambda: org.create_record(HUB, lines.TYPE, {"name": "Mine", "lines": []}),
                      lambda: org.update_record(who, lines.STANDARD, {"name": "Mine"}),
                      lambda: org.update_record(who, lines.STANDARD, {"lines": []})):
            with pytest.raises((Denied, Invalid)):
                write()
    with pytest.raises(Invalid, match="it says who may do what here"):
        org.retire(M(org, "rana"), "type", lines.TYPE)
    assert org.record_version(lines.STANDARD) == was
    holds(org)
