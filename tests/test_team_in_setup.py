"""Who works here, the people, the agents, the services and the groups, is found in Setup beside the definitions, and nothing that holds for a
definition holds for it: who may read, change and limit it, and what an automation may do with it, is as it was (nova/setup_space.py)."""
import json

import pytest

from conftest import M
from nova import query, remarks
from nova.groups import GROUP_TYPE, HUB
from nova.hub import Denied, Invalid
from nova.people import MEMBER_TYPE
from nova.setup_space import SETUP_REF, SETUP_TYPE
from test_core_is_neutral import yard  # noqa: F401  (una and finn manage members and own policy; bo and mel do not)
from test_definition_records import JOB, flow, refused
from yardspace import shown, view_of


@pytest.fixture
def team(yard):  # noqa: F811
    """The yard, with a service and somebody in no group at all."""
    hub, _ = yard
    una = M(hub, "una")
    hub._create_member(una, {"id": "tide-feed", "kind": "service", "name": "Tide feed", "sponsor": "una"})
    hub._create_member(una, {"id": "emily", "kind": "person", "name": "Emily Tremblay", "roles": []})
    return hub


# ------------------------------------------------------------------------------------------ and a search by place finds them
@pytest.mark.parametrize("q, found", [
    ('type = Member AND under "Setup"', "all"), ('type = Member AND in folder "Setup"', "all"), ('type = Member AND NOT under "Setup"', "none"),
    ('type = UserGroup AND under "Setup"', "all"), ('type = Member AND under "Setup" AND name = "Bo Zwicker"', "bo")])
def test_a_search_of_what_is_under_setup_finds_them(team, q, found):
    rtype = q.split()[2]
    every = {r["id"] for r in team.db.records.find({"type": rtype}, fields=["id"])}
    assert {r["id"] for r in query.run(team, M(team, "emily"), q, limit=500).rows} == {"all": every, "none": set(), "bo": {"bo"}}[found]


def test_a_search_of_everything_under_setup_has_them_and_one_that_names_no_place_does_not(team):
    emily = M(team, "emily")
    kinds = lambda q: {r["resourceType"] for r in query.run(team, emily, q, limit=500).rows}  # noqa: E731
    assert {MEMBER_TYPE, GROUP_TYPE} <= kinds('under "Setup"')
    assert MEMBER_TYPE not in kinds('text ~ "Zwicker"')   # as before: a person's name is not every search's business


def test_a_list_of_every_type_says_that_they_are_in_setup(team):
    d = shown(team, "emily", query="type in (Member, UserGroup)", columns=["title", "place"], limit=500)
    kept = {r["name"]: d["value"](r, "place") for r in d["rows"]}
    assert {"Bo Zwicker", "Tide feed"} <= set(kept) and len(set(kept.values())) == 1 and "Setup" in kept["Bo Zwicker"]
    under = shown(team, "emily", query="type = Member", where=f"record.place under '{SETUP_REF}'", limit=500)
    assert {r["id"] for r in under["rows"]} == {m["id"] for m in team.db.members.find({}, fields=["id"])}


def test_a_view_that_asks_what_they_are_kept_under_says_where_they_are(team):
    said = view_of(team, {"type": MEMBER_TYPE, "columns": ["name"], "where": "record.name under 'Setup'"})[1]
    assert [x for x in said if "are all in Setup" in x], said


# ------------------------------------------------------------------------------------------ and no rule of a definition's holds for them
def test_only_the_definitions_go_by_setups_rules(team):
    for t in (MEMBER_TYPE, GROUP_TYPE):
        assert team.found_in_setup(f"{t}/x") and not team.ruled_by_setup(f"{t}/x") and t not in team.types_not_automated()
    assert team.found_in_setup(JOB) and team.ruled_by_setup(JOB) and team.ruled_by_setup(SETUP_REF) and not team.found_in_setup(SETUP_REF)
    assert not team.found_in_setup("Job/x") and not team.ruled_by_setup("Job/x") and not team.found_in_setup(None)
    for rec in (team.records.read(MEMBER_TYPE, "bo"), team.records.read(GROUP_TYPE, "yard-lead")):
        assert team.direct_owner(rec) is None and team.found_where(rec) == SETUP_REF   # nothing is written on the record
    assert team.setup_counts(M(team, "una")) and not {MEMBER_TYPE, GROUP_TYPE} & {rt.id for rt, _ in team.setup_counts(M(team, "una"))}


def test_what_the_organization_automates_goes_on_reading_and_starting_on_them(team):
    for t in (MEMBER_TYPE, GROUP_TYPE):
        team.check_workflow(flow(record=t))
        team.check_workflow(flow(trigger={"event": f"record.updated:{t}"}))
        assert team.automation_refusal(team.record_type(t), HUB, None) is None and team.automation_refusal(team.record_type(t), M(team, "una"), "run-1") is None
    refused(lambda: team.check_workflow(flow(record="TypeDefinition")), "record: no workflow is about definitions")
    with pytest.raises(Invalid, match="does not run on a definition"):
        team.engine.start(M(team, "una"), "yard-job", record="TypeDefinition/Job")


def test_each_is_changed_by_whom_it_was_and_by_its_own_way(team):
    una, bo = M(team, "una"), M(team, "bo")
    team.update_record(una, "Member/bo", {"title": "Shipwright", "manager": "una"})   # at once: nobody approves it
    team.update_record(bo, "Member/bo", {"phone": "902 555 0147"})
    assert team.records.read(MEMBER_TYPE, "bo")["title"] == "Shipwright"
    for who, change in ((bo, {"title": "Manager"}), (M(team, "emily"), {"phone": "1"})):
        with pytest.raises(Denied):
            team.update_record(who, "Member/bo", change)
    acts = ("create", "edit", "move", "delete", "comment", "view")
    table = lambda ref: {a: [w for w in ("una", "bo", "emily", "yard-agent") if team.may(M(team, w), a, ref)] for a in acts}  # noqa: E731
    assert table("Member/bo")["view"] == ["una", "bo", "emily"] and table("UserGroup/yard-lead")["view"][:3] == ["una", "bo", "emily"]
    assert table("Member/bo")["delete"] == table("UserGroup/yard-lead")["delete"] == []


# ------------------------------------------------------------------------------------------ an organization that was there before
def test_one_from_before_needs_no_step_and_no_record_is_written_again(team):
    seen = {t: [(r["id"], json.dumps(r["data"], sort_keys=True, default=str)) for r in team.db.records.find({"type": t}, sort=[("id", 1)])]
            for t in (MEMBER_TYPE, GROUP_TYPE)}
    was = team.db.events.count({})
    assert team.sync_member_records() == {"made": [], "changed": []}
    team.sync_group_records()
    team.sync_definition_records()
    now = {t: [(r["id"], json.dumps(r["data"], sort_keys=True, default=str)) for r in team.db.records.find({"type": t}, sort=[("id", 1)])]
           for t in (MEMBER_TYPE, GROUP_TYPE)}
    assert now == seen and team.db.events.count({}) == was and team.verify()["ok"]


@pytest.mark.parametrize("own", [MEMBER_TYPE, GROUP_TYPE, SETUP_TYPE])
def test_one_with_a_type_of_its_own_by_that_name_goes_on_with_it(team, own):
    hub, una = team, M(team, "una")
    theirs = {"id": own, "label": "Club thing", "plural": "Club things", "extends": "Record", "scheme": "berths", "key": "CLUB", "title": "{name}",
              "field": [{"name": "name", "type": "string", "label": "Name"}]}
    for table, where in (("records", {"type": own}), ("record_versions", {"type": own}), ("type_versions", {"type_id": own})):
        hub.db[table].delete(where)
    hub._install_put(una, "", None, "type", own, remarks.dumps(theirs), own)
    hub._defs_reset()
    rest = {MEMBER_TYPE: ["Groups"], GROUP_TYPE: ["People", "Agents", "Services"], SETUP_TYPE: []}[own]
    assert not hub.found_in_setup(f"{own}/x") and [x.words for x in hub.who_works_here(una)] == rest
